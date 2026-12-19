"""Query embedding, stopword filtering & Reciprocal Rank Fusion (RRF) helpers (ADR-002)."""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Literal

EMBED_DIM = 1024
_TOKEN_RE = re.compile(r"[a-z0-9]+")

STOPWORDS = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "am", "i", "me", "my", "mine", "we", "our", "you", "your", "he", "she",
    "it", "its", "they", "them", "their", "this", "that", "these", "those",
    "to", "of", "in", "on", "at", "for", "from", "with", "by", "about", "as",
    "into", "through", "during", "before", "after", "and", "or", "but", "if",
    "so", "than", "too", "very", "can", "could", "will", "would", "shall",
    "should", "may", "might", "must", "do", "does", "did", "have", "has", "had",
    "what", "which", "who", "whom", "when", "where", "why", "how", "any", "all",
    "some", "no", "not", "only", "own", "same", "just", "now", "please", "tell",
    "give", "show", "know", "want", "need", "get", "make", "take", "use", "bank",
    "kya", "hai", "hain", "mera", "meri", "mere", "mujhe", "aap", "aapka", "aapke",
    "ka", "ki", "ke", "ko", "se", "mein", "par", "pe", "batao", "bataiye", "karo",
    "kijiye", "chahiye", "kaunsa", "kaunsi", "kitna", "kitni", "kitne", "liye",
    "hota", "hoti", "milega", "milta", "milte", "aur", "ya", "toh", "bhi", "jo",
})


# Caller wording -> terms actually used in the approved KB documents (improves lexical recall; harmless for dense search).
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "zero balance": ("zero", "nil", "bsbda", "digital"),
    "zero-balance": ("zero", "nil", "bsbda", "digital"),
    "no minimum": ("nil", "zero"),
    "minimum balance": ("amb", "aqb", "average", "balance"),
    "lounge": ("lounge", "airport", "complimentary"),
    "premature": ("premature", "withdrawal", "penalty"),
    "tax saver": ("tax", "saver", "80c"),
    "senior citizen": ("senior", "citizen"),
    "withdrawal limit": ("limit", "withdrawal", "atm"),
    "3-in-1": ("3-in-1", "demat", "trading"),
    "sip": ("sip", "systematic", "investment"),
    "kids": ("kids", "child", "children"),
}


def expand_query(text: str) -> str:
    """Append KB-vocabulary synonyms for recognised caller phrases (original wording is kept)."""
    low = (text or "").lower()
    extra: list[str] = []
    for phrase, terms in _SYNONYMS.items():
        if phrase in low:
            extra.extend(terms)
    return f"{text} {' '.join(extra)}" if extra else text


def extract_keywords(text: str) -> list[str]:
    """Return meaningful lowercase alphanumeric tokens with conversational stopwords removed."""
    raw = _TOKEN_RE.findall((text or "").lower())
    filtered = [t for t in raw if len(t) > 1 and t not in STOPWORDS]
    return filtered if filtered else raw


def build_or_tsquery(text: str, max_terms: int = 12) -> str:
    """Build a safe PostgreSQL OR tsquery string (`term1 | term2`) from meaningful keywords."""
    seen: list[str] = []
    for tok in extract_keywords(text):
        if tok.isalnum() and tok not in seen:
            seen.append(tok)
        if len(seen) >= max_terms:
            break
    return " | ".join(seen)


def embed_query(
    text: str,
    mode: Literal["mock", "bedrock"] = "mock",
    region: str = "ap-south-1",
) -> list[float]:
    if mode == "mock":
        vec = [0.0] * EMBED_DIM
        toks = extract_keywords(text)
        for tok in toks:
            h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest()[:8], 16)
            vec[h % EMBED_DIM] += 1.0
        for i in range(len(toks) - 1):
            bg = f"{toks[i]}_{toks[i + 1]}"
            h = int(hashlib.sha256(bg.encode("utf-8")).hexdigest()[:8], 16)
            vec[h % EMBED_DIM] += 1.35
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [round(v / norm, 6) for v in vec]

    import boto3

    client = boto3.client("bedrock-runtime", region_name=region)
    resp = client.invoke_model(
        modelId="amazon.titan-embed-text-v2:0",
        body=json.dumps({"inputText": text, "dimensions": EMBED_DIM, "normalize": True}),
    )
    return list(json.loads(resp["body"].read())["embedding"])


def reciprocal_rank_fusion(
    dense_hits: list[dict[str, Any]],
    lexical_hits: list[dict[str, Any]],
    *,
    id_key: str = "chunk_id",
    k: int = 60,
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """Combine dense (pgvector cosine) and lexical (tsvector) hit lists via RRF."""
    scores: dict[str, float] = {}
    records: dict[str, dict[str, Any]] = {}

    for rank, item in enumerate(dense_hits, start=1):
        cid = str(item[id_key])
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
        records[cid] = dict(item)

    for rank, item in enumerate(lexical_hits, start=1):
        cid = str(item[id_key])
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
        if cid not in records:
            records[cid] = dict(item)

    ranked_ids = sorted(scores, key=lambda cid: scores[cid], reverse=True)[:top_k]
    fused: list[dict[str, Any]] = []
    for cid in ranked_ids:
        rec = records[cid]
        rec["rrf_score"] = round(scores[cid], 6)
        fused.append(rec)
    return fused
