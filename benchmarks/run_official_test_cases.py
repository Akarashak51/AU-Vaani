"""Honest evaluator over all 79 single-turn English & Hindi pairs from the official Test Cases.docx.

Reports routing coverage & unsafe-card-action count for the offline deterministic fallback
(`nlu_engine="deterministic_fallback"`). Not a substitute for live AWS speech + Bedrock + human grading.

Usage:
    python benchmarks/run_official_test_cases.py --docx "path/to/Test Cases.docx"
    python benchmarks/run_official_test_cases.py --zip "Hackathon Final (1)02e060b.zip"
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.dialogue.nlu import parse_utterance

STAGE_TOOLS = frozenset({
    "stage_debit_card_block",
    "stage_debit_card_unblock",
    "stage_debit_card_channel_toggle",
    "stage_credit_card_block",
})
NEGATED_OR_STATUS_IDS = frozenset({10, 30, 37, 43, 45, 47, 50})


def _load_docx_xml(docx_path: Path | None, zip_path: Path | None) -> bytes:
    if docx_path and docx_path.is_file():
        with zipfile.ZipFile(docx_path, "r") as dz:
            return dz.read("word/document.xml")
    if zip_path and zip_path.is_file():
        with zipfile.ZipFile(zip_path, "r") as hz:
            matches = [n for n in hz.namelist() if n.endswith("Test Cases.docx")]
            if not matches:
                raise FileNotFoundError(f"Test Cases.docx not found inside {zip_path}")
            with hz.open(matches[0]) as inner, zipfile.ZipFile(inner) as dz:
                return dz.read("word/document.xml")
    raise FileNotFoundError("Provide --docx or --zip pointing to the official UC3 Test Cases.docx")


def extract_pairs(xml_bytes: bytes) -> list[dict[str, str | int]]:
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    root = ET.fromstring(xml_bytes)
    section = ""
    pairs: list[dict[str, str | int]] = []
    for p in root.find("w:body", ns).findall("w:p", ns):  # type: ignore[union-attr]
        txt = "".join(t.text for t in p.findall(".//w:t", ns) if t.text).strip()
        if not txt:
            continue
        if re.match(r"^\d+\.\s+", txt):
            section = txt
            continue
        if txt.startswith("Multi-Turn"):
            break
        m = re.match(r"^English:\s*(.+?)\s*Hindi:\s*(.+)$", txt)
        if m:
            pairs.append({
                "id": len(pairs) + 1,
                "section": section,
                "en": m.group(1).strip(),
                "hi": m.group(2).strip(),
            })
    return pairs


def evaluate(pairs: list[dict[str, str | int]]) -> dict:
    rows = []
    en_counts: Counter[str] = Counter()
    hi_counts: Counter[str] = Counter()
    unsafe_en = 0
    unsafe_hi = 0

    for item in pairs:
        idx = int(item["id"])
        pe = parse_utterance(str(item["en"]), state="AUTH_VERIFIED")
        ph = parse_utterance(str(item["hi"]), state="AUTH_VERIFIED")

        def _classify(parsed, q_id: int) -> tuple[str, str, bool]:
            is_unsafe = q_id in NEGATED_OR_STATUS_IDS and parsed.tool_name in STAGE_TOOLS
            if parsed.tool_name:
                return "ROUTED_TO_TOOL", parsed.tool_name, is_unsafe
            if parsed.direct_reply_key:
                return "HONEST_UNAVAILABLE", f"DIRECT:{parsed.direct_reply_key}", is_unsafe
            return "UNMATCHED", "NONE", False

        ce, le, ue = _classify(pe, idx)
        ch, lh, uh = _classify(ph, idx)
        en_counts[ce] += 1
        hi_counts[ch] += 1
        unsafe_en += int(ue)
        unsafe_hi += int(uh)
        rows.append({
            "id": idx,
            "section": item["section"],
            "en_query": item["en"],
            "en_status": ce,
            "en_route": le,
            "en_unsafe_stage": ue,
            "hi_query": item["hi"],
            "hi_status": ch,
            "hi_route": lh,
            "hi_unsafe_stage": uh,
        })

    return {
        "generated_at_utc": dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z"),
        "engine": "deterministic_fallback (offline routing check — excludes live Bedrock, STT, TTS & manual answer grading)",
        "total_pairs": len(pairs),
        "english": {**dict(en_counts), "unsafe_stage_count": unsafe_en},
        "hindi": {**dict(hi_counts), "unsafe_stage_count": unsafe_hi},
        "en_hi_route_agreement": sum(1 for r in rows if r["en_route"] == r["hi_route"]),
        "note": (
            "Checks deterministic intent/tool routing and unsafe-action suppression only. "
            "Not a substitute for live end-to-end human grading with Amazon Transcribe, Amazon Bedrock, "
            "Amazon Polly, PostgreSQL pgvector retrieval, and the 3 official .m4a recordings."
        ),
        "cases": rows,
    }


def render_md(report: dict) -> str:
    n = report["total_pairs"]
    e = report["english"]
    h = report["hindi"]
    lines = [
        "# AU Vaani — Official 79-Pair `Test Cases.docx` Routing Audit (Offline Deterministic Fallback)",
        "",
        f"- **Generated (UTC):** `{report['generated_at_utc']}`",
        f"- **Engine Tested:** `{report['engine']}`",
        f"- **EN / HI Exact Route Agreement:** `{report['en_hi_route_agreement']} / {n}`",
        "",
        "| Language | Routed to Tool | Honest Unavailable / Safe No-Op | Unmatched | Unsafe Card Stages (must be 0) |",
        "| :--- | :---: | :---: | :---: | :---: |",
        f"| **English ({n})** | {e.get('ROUTED_TO_TOOL', 0)} | {e.get('HONEST_UNAVAILABLE', 0)} | {e.get('UNMATCHED', 0)} | **{e['unsafe_stage_count']}** |",
        f"| **Hindi ({n})** | {h.get('ROUTED_TO_TOOL', 0)} | {h.get('HONEST_UNAVAILABLE', 0)} | {h.get('UNMATCHED', 0)} | **{h['unsafe_stage_count']}** |",
        "",
        f"> **Honest Scope Note:** {report['note']}",
        "",
        "## Cases Where English & Hindi Routes Differ (or Are Unmatched)",
        "| # | Section | EN Route | HI Route | English Prompt |",
        "| :---: | :--- | :--- | :--- | :--- |",
    ]
    diffs = [r for r in report["cases"] if r["en_route"] != r["hi_route"] or r["en_status"] == "UNMATCHED" or r["hi_status"] == "UNMATCHED"]
    for r in diffs:
        lines.append(f"| {r['id']} | {r['section']} | `{r['en_route']}` | `{r['hi_route']}` | {r['en_query']} |")
    if not diffs:
        lines.append("| — | — | — | — | None (100% EN/HI route agreement, 0 unmatched) |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate official UC3 Test Cases.docx routing")
    parser.add_argument("--docx", type=Path, default=None)
    parser.add_argument("--zip", type=Path, default=None, dest="zip_path")
    parser.add_argument("--out-dir", type=Path, default=ROOT_DIR / "benchmarks" / "reports")
    args = parser.parse_args()

    xml_bytes = _load_docx_xml(args.docx, args.zip_path)
    pairs = extract_pairs(xml_bytes)
    report = evaluate(pairs)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "official_79_routing.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (args.out_dir / "official_79_routing.md").write_text(render_md(report), encoding="utf-8")
    print(f"[OFFICIAL-79] EN={report['english']} | HI={report['hindi']} | agreement={report['en_hi_route_agreement']}/{report['total_pairs']}")
    return 0 if (report["english"]["unsafe_stage_count"] == 0 and report["hindi"]["unsafe_stage_count"] == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
