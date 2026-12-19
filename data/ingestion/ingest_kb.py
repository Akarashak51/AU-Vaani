"""Heading-aware semantic chunker & pgvector loader for approved KB documents."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import psycopg

EMBED_DIM = 1024
DISCLAIMER_KEYWORDS = ("loan", "interest", "eligibility", "credit", "mutual fund", "insurance", "market risk")



def extract_docx_text(path: Path) -> str:
    """Zero-dependency .docx paragraph & table text extractor using stdlib zipfile + ElementTree."""
    import xml.etree.ElementTree as ET
    import zipfile as _zf

    with _zf.ZipFile(path, "r") as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    lines: list[str] = []
    for para in root.findall(".//w:p", ns):
        texts = [t.text for t in para.findall(".//w:t", ns) if t.text]
        joined = "".join(texts).strip()
        if joined:
            lines.append(joined)
    return "\n".join(lines)


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_PRODUCT_NOUN_RE = re.compile(
    r"^(?:AU\b.*|[A-Z][\w&+\-/ ]{2,60}\s(?:Account|Accounts|Loan|Loans|Fund|Funds|Insurance|Plan|Plans|Deposit|Deposits|Card|Program|Programme|Variant))$"
)
_MAX_CHUNK_CHARS = 950


def _para_text(p) -> str:
    return "".join(t.text or "" for t in p.iter(_W + "t")).strip()


def _para_is_bold(p) -> bool:
    runs = [r for r in p.iter(_W + "r") if "".join(t.text or "" for t in r.iter(_W + "t")).strip()]
    if not runs:
        return False
    for r in runs:
        b = r.find(f"{_W}rPr/{_W}b")
        if b is None or b.get(_W + "val") in ("0", "false"):
            return False
    return True


def extract_docx_blocks(path: Path) -> list[tuple[str, str]]:
    """Ordered structural blocks from a .docx using only the stdlib.

    Returns tuples of (kind, text) where kind is 'h' (bold heading), 'p' (paragraph / bullet) or
    't' (one table row rendered as 'row label - col: value; col: value').
    """
    import xml.etree.ElementTree as ET
    import zipfile as _zf

    with _zf.ZipFile(path, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    body = root.find(_W + "body")
    blocks: list[tuple[str, str]] = []
    if body is None:
        return blocks
    for el in body:
        if el.tag == _W + "p":
            txt = _para_text(el)
            if not txt:
                continue
            is_list = el.find(f".//{_W}numPr") is not None
            if _para_is_bold(el) and not is_list and len(txt) <= 90:
                blocks.append(("h", txt.rstrip(":").strip()))
            else:
                blocks.append(("p", txt))
        elif el.tag == _W + "tbl":
            rows = []
            for tr in el.iter(_W + "tr"):
                cells = [" ".join(_para_text(p) for p in tc.iter(_W + "p")).strip() for tc in tr.findall(_W + "tc")]
                if any(cells):
                    rows.append(cells)
            if len(rows) >= 2:
                header = rows[0]
                for r in rows[1:]:
                    label = r[0] if r else ""
                    pairs = [f"{(header[i] if i < len(header) else '')}: {v}".strip(": ") for i, v in enumerate(r[1:], start=1) if v]
                    blocks.append(("t", f"{label} - " + "; ".join(pairs) if pairs else label))
            else:
                for r in rows:
                    blocks.append(("t", " | ".join(c for c in r if c)))
    return blocks


def _merge_short_bullets(items: list[str]) -> list[str]:
    """'Combines:' + 'Savings Account' + 'Demat Account' -> 'Combines: Savings Account, Demat Account.' (reads naturally aloud)."""
    out: list[str] = []
    i = 0
    while i < len(items):
        cur = items[i]
        if cur.endswith(":"):
            j = i + 1
            group: list[str] = []
            while j < len(items) and len(items[j]) < 70 and not items[j].endswith((".", ":", "!", "?")):
                group.append(items[j])
                j += 1
            if len(group) >= 2:
                out.append(f"{cur} " + ", ".join(group) + ".")
                i = j
                continue
        out.append(cur)
        i += 1
    return out


def chunk_docx_blocks(blocks: list[tuple[str, str]], doc_label: str = "General") -> list[tuple[str, str]]:
    """Chunk by product and section so each chunk answers one question about one product."""
    chunks: list[tuple[str, str]] = []
    product = doc_label
    sections: list[tuple[str, list[str]]] = []  # (heading, sentences) for the current product

    def flush(prod: str) -> None:
        nonlocal sections
        buf_title: str | None = None
        buf: list[str] = []
        buf_heads: list[str] = []
        size = 0

        def emit() -> None:
            nonlocal buf_title, buf, size, buf_heads
            if buf:
                heads = ", ".join(dict.fromkeys(h.split(" (cont.)")[0] for h in buf_heads if h))
                title = f"{prod} > {heads}" if heads else prod
                chunks.append((title[:150], f"{prod}. " + " ".join(buf)))
            buf_title, buf, size, buf_heads = None, [], 0, []

        for head, items in sections:
            if not items:
                continue
            items = _merge_short_bullets(items)
            text = (f"{head}: " if head else "") + " ".join(i if i.endswith((".", "!", "?", ";", ":")) else i + "." for i in items)
            while len(text) > _MAX_CHUNK_CHARS:  # split oversize section on sentence boundary
                cut = text.rfind(". ", 0, _MAX_CHUNK_CHARS)
                cut = cut + 1 if cut > 200 else _MAX_CHUNK_CHARS
                if buf:
                    emit()
                buf_title, buf, size, buf_heads = head, [text[:cut].strip()], cut, [head]
                emit()
                text = (f"{head} (cont.): " if head else "") + text[cut:].strip()
            if buf and size + len(text) > _MAX_CHUNK_CHARS:
                emit()
            if buf_title is None:
                buf_title = head
            buf.append(text)
            buf_heads.append(head)
            size += len(text)
        emit()
        sections = []

    cur_head = ""
    cur_items: list[str] = []

    def close_section() -> None:
        nonlocal cur_items
        if cur_items or cur_head:
            sections.append((cur_head, cur_items))
        cur_items = []

    seen_heading_only = False
    for kind, txt in blocks:
        if kind == "h":
            if _PRODUCT_NOUN_RE.match(txt) or re.search(r"\bComparison\b", txt):
                close_section()
                flush(product)
                product, cur_head, seen_heading_only = txt, "", True
                continue
            if seen_heading_only and not cur_items and cur_head:
                cur_head = f"{cur_head} / {txt}"  # nested sub-heading directly after a heading
            else:
                close_section()
                cur_head = txt
            seen_heading_only = True
        else:
            cur_items.append(txt)
            seen_heading_only = False
    close_section()
    flush(product)

    seen: set[str] = set()
    uniq: list[tuple[str, str]] = []
    for title, content in chunks:  # source documents repeat some product blocks verbatim
        key = re.sub(r"\W+", " ", content.lower()).strip()
        if key and key not in seen:
            seen.add(key)
            uniq.append((title, content))
    return uniq


def detect_category(filename: str) -> str:
    u = filename.upper()
    if "RATE" in u:
        return "RATES"
    if "ASSET" in u or "LOAN" in u:
        return "ASSETS"
    if "MF" in u or "INS" in u or "3IN1" in u or "3-IN-1" in u:
        return "MF_INS_3IN1"
    return "CASA_TD"


def chunk_markdown_text(text: str, max_words: int = 450, overlap_words: int = 60) -> list[tuple[str, str]]:
    sections: list[tuple[str, list[str]]] = []
    cur_title = "Overview"
    cur_lines: list[str] = []
    for ln in text.splitlines():
        if re.match(r"^#{1,3}\s+", ln):
            if cur_lines:
                sections.append((cur_title, cur_lines))
            cur_title = re.sub(r"^#{1,3}\s+", "", ln).strip()
            cur_lines = []
        else:
            if ln.strip():
                cur_lines.append(ln.strip())
    if cur_lines:
        sections.append((cur_title, cur_lines))

    chunks: list[tuple[str, str]] = []
    for title, lines in sections:
        words = " ".join(lines).split()
        if not words:
            continue
        start = 0
        while start < len(words):
            end = min(len(words), start + max_words)
            chunks.append((title, " ".join(words[start:end])))
            if end == len(words):
                break
            start = max(0, end - overlap_words)
    return chunks


def embed_text(text: str, mode: Literal["mock", "bedrock"] = "mock", region: str = "ap-south-1") -> list[float]:
    from app.kb.embedder import embed_query

    return embed_query(text, mode=mode, region=region)


def ingest_kb_dir(
    kb_dir: Path,
    sync_db_url: str,
    embed_mode: Literal["mock", "bedrock"] = "mock",
    region: str = "ap-south-1",
    reset: bool = False,
) -> int:
    dsn = sync_db_url.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")
    total = 0
    files = sorted(p for p in kb_dir.iterdir() if p.suffix.lower() in {".md", ".txt", ".pdf", ".docx"})
    if not files:
        raise FileNotFoundError(f"No KB files (.md, .txt, .pdf) found in {kb_dir}")

    with psycopg.connect(dsn, autocommit=False) as conn:
        with conn.cursor() as cur:
            if reset:
                cur.execute("TRUNCATE TABLE kb_chunks;")
            for fpath in files:
                cat = detect_category(fpath.name)
                cur.execute("DELETE FROM kb_chunks WHERE doc_name = %s;", (fpath.name,))
                if fpath.suffix.lower() == ".pdf":
                    import pdfplumber

                    with pdfplumber.open(fpath) as pdf:
                        pages = [(i + 1, pg.extract_text() or "") for i, pg in enumerate(pdf.pages)]
                elif fpath.suffix.lower() == ".docx":
                    pages = [(1, "")]  # structural chunking below
                else:
                    pages = [(1, fpath.read_text(encoding="utf-8"))]

                c_idx = 0
                for page_no, pg_text in pages:
                    if fpath.suffix.lower() == ".docx":
                        blocks = extract_docx_blocks(fpath)
                        piece_iter = chunk_docx_blocks(blocks, doc_label=fpath.stem)
                        if not piece_iter:  # no structure found: fall back to plain paragraph chunker
                            piece_iter = chunk_markdown_text(extract_docx_text(fpath))
                    else:
                        piece_iter = chunk_markdown_text(pg_text)
                    for sec_title, content in piece_iter:
                        needs_disc = any(k in content.lower() for k in DISCLAIMER_KEYWORDS)
                        vec = embed_text(content, mode=embed_mode, region=region)
                        vec_lit = "[" + ",".join(str(x) for x in vec) + "]"
                        cur.execute(
                            """
                            INSERT INTO kb_chunks (
                                doc_name, product_category, section_title, page_number,
                                chunk_index, content, requires_profile_disclaimer, embedding
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector);
                            """,
                            (fpath.name, cat, sec_title[:256], page_no, c_idx, content, needs_disc, vec_lit),
                        )
                        c_idx += 1
                        total += 1
        conn.commit()
    return total
