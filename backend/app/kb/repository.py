"""Async PostgreSQL repository for Hybrid KB RAG and deterministic SQL rate lookup (Task 3)."""
from __future__ import annotations

import asyncio
import re
from typing import Any, Literal

from sqlalchemy import and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import OfficialRate
from app.kb.embedder import build_or_tsquery, embed_query, expand_query, extract_keywords, reciprocal_rank_fusion

INTEGRATION_MODE = "SIMULATED_MOCK_BANK"
DEFAULT_EFFECTIVE_DATE = "2026-04-23"
PROFILE_DISCLAIMER = (
    "Actual terms, interest rates, fees, and eligibility depend on your profile and applicable bank terms."
)
MIN_COSINE_SIMILARITY = 0.12
MIN_LEXICAL_RANK = 0.001

VALID_CATEGORIES = frozenset({"CASA_TD", "ASSETS", "MF_INS_3IN1", "RATES"})
VALID_PRODUCT_TYPES = frozenset({
    "SAVINGS",
    "FIXED_DEPOSIT",
    "NRO_FD",
    "NRE_FD",
    "FCNR_B",
    "RECURRING_DEPOSIT",
    "HOME_LOAN",
    "PERSONAL_LOAN",
    "VEHICLE_LOAN",
    "EDUCATION_LOAN",
    "BUSINESS_LOAN",
    "GOLD_LOAN",
    "LOCKER",
    "CREDIT_CARD",
    "CREDIT_CARD_CHARGE",
    "DEBIT_CARD_FEE",
    "REMITTANCE_FEE",
    "SERVICE_CHARGE",
})


_GENERIC_TERMS = frozenset({
    "account", "accounts", "card", "cards", "savings", "saving", "interest", "rate", "rates", "fd", "deposit", "deposits",
    "loan", "loans", "debit", "credit", "benefit", "benefits", "feature", "features", "detail", "details", "available",
    "option", "options", "product", "products", "information", "info", "au", "kaun", "kaunsa", "sa", "zero", "nil", "best",
    "good", "recommend", "kaise", "karte", "karna", "karun", "hain", "hai", "kya", "mujhe", "chahiye", "batao",
    "bataiye", "start", "open", "mein", "aur", "kitna", "kitni", "hota", "hoga", "tell", "please", "baare", "about", "kare", "karen", "suggest", "suitable", "customer", "customers", "type", "types", "money", "pay", "paying",
})
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?;])\s+(?=[A-Z0-9₹])")


def best_snippet(content: str, query: str, max_chars: int = 300) -> str:
    """Query-aware extractive snippet: the 1-3 sentences that overlap the caller's keywords most, in document order."""
    body = " ".join(str(content).split())
    if ". " in body[:160]:  # drop the leading "<Product>. " label; the title already carries it
        body = body.split(". ", 1)[1]
    sentences = [s.strip() for s in _SENT_SPLIT_RE.split(body) if s.strip()]
    if not sentences:
        return body[:max_chars]
    kws = set(extract_keywords(expand_query(query)))
    scored = []
    for i, sent in enumerate(sentences):
        toks = set(extract_keywords(sent))
        scored.append((len(kws & toks) + (0.01 if i == 0 else 0.0), i, sent))
    picked: list[tuple[int, str]] = []
    total = 0
    for score, i, sent in sorted(scored, key=lambda x: (-x[0], x[1])):
        if score <= 0 and picked:
            break
        if total + len(sent) > max_chars and picked:
            continue
        picked.append((i, sent))
        total += len(sent) + 1
        if len(picked) >= 3 or total >= max_chars:
            break
    text = " ".join(s for _, s in sorted(picked))
    return text if len(text) <= max_chars + 60 else text[:max_chars].rsplit(" ", 1)[0] + "..."


def _rerank_by_title(rows: list[dict[str, Any]], query: str, product_names: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    q_low = query.lower()
    named = {t for t in extract_keywords(query) if t in product_names}
    q_stems = {w[:5] for w in extract_keywords(query)}

    def bonus(row: dict[str, Any]) -> int:
        title = str(row.get("section_title") or "").lower()
        t_stems = {w[:5] for w in extract_keywords(title)}
        score = len(q_stems & t_stems) + (2 if "savin" in q_stems and "savin" in t_stems else 0)
        if named:  # the caller named a specific product: its chunks win, other products' chunks lose
            score += 8 if any(n in title for n in named) else -3
        for other in ("current", "business", "loan", "insurance"):
            if other in title and other not in q_low and ("savings" in q_low or "deposit" in q_low or "fd" in q_low):
                score -= 2
        return score

    # stable sort: title-match bonus first, original hybrid (RRF) order preserved among equals
    return sorted(rows, key=lambda r: -bonus(r))


class KBRepository:
    """Read-only hybrid knowledge base and exact rate-table lookup."""

    def __init__(
        self,
        db: AsyncSession,
        *,
        embed_mode: Literal["mock", "bedrock"] = "mock",
        aws_region: str = "ap-south-1",
    ) -> None:
        self.db = db
        self.embed_mode = embed_mode
        self.aws_region = aws_region

    async def _product_names(self) -> frozenset[str]:
        """Distinct AU product-name words ('royale', 'kids', 'bsbda', ...) derived from the ingested KB titles (cached)."""
        cached = getattr(self, "_names_cache", None)
        if cached is not None:
            return cached
        rows = (await self.db.execute(text("SELECT DISTINCT section_title FROM kb_chunks"))).fetchall()
        names: set[str] = set()
        for (title,) in rows:
            m = re.match(r"AU\s+(?:RuPay\s+)?([A-Za-z0-9]+)", str(title).split(" > ")[0])
            if m and m.group(1).lower() not in {"small", "bank", "personal", "home", "mutual", "life", "health", "current", "business", "gold", "vehicle"}:
                names.add(m.group(1).lower())
        names |= {"platinum"}
        self._names_cache = frozenset(names)
        return self._names_cache

    async def search_product_kb(
        self,
        query: str,
        category: str | None = None,
        top_k: int = 3,
    ) -> dict[str, Any]:
        """Hybrid pgvector cosine + PostgreSQL tsvector search fused with RRF."""
        clean_query = (query or "").strip()
        if not clean_query:
            return {"integration_mode": INTEGRATION_MODE, "status": "INSUFFICIENT_GROUNDING", "results": [], "citations": []}

        cat = category.strip().upper() if category else None
        if cat and cat not in VALID_CATEGORIES:
            cat = None

        # boto3 is synchronous: run Bedrock embedding off the event loop so one slow call cannot stall every call in progress.
        expanded_query = expand_query(clean_query)
        vec = await asyncio.to_thread(embed_query, expanded_query, mode=self.embed_mode, region=self.aws_region)
        vec_lit = "[" + ",".join(str(x) for x in vec) + "]"
        or_tsq = build_or_tsquery(expanded_query)
        candidate_k = max(top_k * 6, 20)
        min_sim = 0.16 if self.embed_mode == "mock" else MIN_COSINE_SIMILARITY

        product_names = await self._product_names()

        async def _run_hybrid(filter_cat: str | None) -> list[dict[str, Any]]:
            cat_clause = "AND product_category = :cat" if filter_cat else ""
            params: dict[str, Any] = {"vec": vec_lit, "tsq": or_tsq, "k": candidate_k}
            if filter_cat:
                params["cat"] = filter_cat

            dense_sql = text(
                f"""
                SELECT chunk_id::text, doc_name, product_category, section_title,
                       page_number, content, requires_profile_disclaimer,
                       (1 - (embedding <=> CAST(:vec AS vector))) AS cosine_sim
                FROM kb_chunks
                WHERE embedding IS NOT NULL {cat_clause}
                ORDER BY embedding <=> CAST(:vec AS vector)
                LIMIT :k
                """
            )
            dense_rows = [
                dict(r._mapping)
                for r in (await self.db.execute(dense_sql, params)).fetchall()
                if float(r._mapping.get("cosine_sim") or 0.0) >= min_sim
            ]
            lex_rows: list[dict[str, Any]] = []
            if or_tsq:
                lex_sql = text(
                    f"""
                    SELECT chunk_id::text, doc_name, product_category, section_title,
                           page_number, content, requires_profile_disclaimer,
                           ts_rank_cd(content_tsv, to_tsquery('english', :tsq), 32) AS lex_rank
                    FROM kb_chunks
                    WHERE content_tsv @@ to_tsquery('english', :tsq) {cat_clause}
                    ORDER BY lex_rank DESC
                    LIMIT :k
                    """
                )
                lex_rows = [
                    dict(r._mapping)
                    for r in (await self.db.execute(lex_sql, params)).fetchall()
                    if float(r._mapping.get("lex_rank") or 0.0) >= MIN_LEXICAL_RANK
                ]
            # Product-name leg: a caller who says "Royale"/"Kids"/"Platinum" must reach that product's chunks even when
            # dense/lexical scores favour generic text. Rare, non-generic words are matched against section titles.
            name_tokens = [t for t in extract_keywords(expanded_query) if t in product_names]
            title_rows: list[dict[str, Any]] = []
            if name_tokens:
                title_sql = text(
                    f"""
                    SELECT chunk_id::text, doc_name, product_category, section_title,
                           page_number, content, requires_profile_disclaimer
                    FROM kb_chunks
                    WHERE section_title ILIKE ANY(:pats) {cat_clause}
                    LIMIT 30
                    """
                )
                pats = [f"%{t}%" for t in name_tokens[:6]]
                rows = [dict(r._mapping) for r in (await self.db.execute(title_sql, {"pats": pats, **({"cat": filter_cat} if filter_cat else {})})).fetchall()]
                rows.sort(key=lambda r: -sum(1 for t in name_tokens if t in str(r["section_title"]).lower()))
                title_rows = rows
            # wide candidate pool here; the title rerank below picks the final top_k
            return reciprocal_rank_fusion(dense_rows, title_rows + lex_rows, top_k=40)

        fused = await _run_hybrid(cat)
        if not fused and cat is not None:
            fused = await _run_hybrid(None)
        if not fused:
            return {
                "integration_mode": INTEGRATION_MODE,
                "status": "INSUFFICIENT_GROUNDING",
                "results": [],
                "citations": [],
                "message": "This topic was not found in the approved knowledge base.",
            }

        # Title rerank: prefer the product the caller actually named (e.g. "savings" must not surface "Current Account" text).
        fused = _rerank_by_title(fused, expanded_query, product_names)[: max(1, min(top_k, 5))]

        # Entity gate: never answer a credit-card question from debit-card / savings text (the approved KB has no credit-card product sheet).
        q_low = clean_query.lower()
        if ("credit card" in q_low or "क्रेडिट कार्ड" in clean_query) and not any(
            "credit card" in str(r["content"]).lower() for r in fused
        ):
            return {
                "integration_mode": INTEGRATION_MODE,
                "status": "INSUFFICIENT_GROUNDING",
                "results": [],
                "citations": [],
                "message": "Credit card product details are not in the approved knowledge base (only annual fees in Rates at a Glance).",
            }

        # Coverage gate: if the best chunk contains too few of the caller's distinctive words it is a false friend -> say "not found".
        distinctive = [t for t in extract_keywords(clean_query) if t not in _GENERIC_TERMS and not t.isdigit()]
        if distinctive:
            top_stems = {w[:5] for w in extract_keywords(str(fused[0]["content"]))}
            hit = sum(1 for t in distinctive if t[:5] in top_stems)
            need = 1 if len(distinctive) == 1 else (len(distinctive) + 1) // 2
            if hit < need:
                return {
                    "integration_mode": INTEGRATION_MODE,
                    "status": "INSUFFICIENT_GROUNDING",
                    "results": [],
                    "citations": [],
                    "message": "This topic was not found in the approved knowledge base.",
                }

        results = []
        citations = []
        needs_disclaimer = False
        for row in fused:
            needs_disclaimer = needs_disclaimer or bool(row.get("requires_profile_disclaimer"))
            results.append({
                "doc_name": row["doc_name"],
                "product_category": row["product_category"],
                "section_title": row.get("section_title") or "Overview",
                "page_number": row.get("page_number") or 1,
                "snippet": best_snippet(row["content"], clean_query),
                "rrf_score": row["rrf_score"],
            })
            citations.append({
                "source_doc": row["doc_name"],
                "section": row.get("section_title") or "Overview",
                "page": row.get("page_number") or 1,
            })

        return {
            "integration_mode": INTEGRATION_MODE,
            "status": "OK",
            "results": results,
            "citations": citations,
            "requires_profile_disclaimer": needs_disclaimer,
            "disclaimer": PROFILE_DISCLAIMER if needs_disclaimer else None,
        }

    async def get_official_rate(
        self,
        product_type: str,
        customer_segment: str = "GENERAL",
        tenure_days: int | None = None,
        amount_inr: float | None = None,
    ) -> dict[str, Any]:
        """Deterministic SQL lookup over `official_rates` (Rates at a Glance, 23 Apr 2026)."""
        ptype = (product_type or "").strip().upper()
        if ptype not in VALID_PRODUCT_TYPES:
            return {
                "integration_mode": INTEGRATION_MODE,
                "status": "INSUFFICIENT_GROUNDING",
                "rates": [],
                "citations": [],
                "message": f"Unsupported product_type '{product_type}'.",
            }

        seg = "SENIOR_CITIZEN" if "SENIOR" in (customer_segment or "").upper() else "GENERAL"
        filters = [
            OfficialRate.product_type == ptype,
            OfficialRate.customer_segment == seg,
        ]
        if tenure_days is not None:
            td = int(tenure_days)
            filters.append(
                and_(
                    or_(OfficialRate.tenure_min_days.is_(None), OfficialRate.tenure_min_days <= td),
                    or_(OfficialRate.tenure_max_days.is_(None), OfficialRate.tenure_max_days >= td),
                )
            )
        if amount_inr is not None:
            amt = float(amount_inr)
            filters.append(
                and_(
                    or_(OfficialRate.slab_min_inr.is_(None), OfficialRate.slab_min_inr <= amt),
                    or_(OfficialRate.slab_max_inr.is_(None), OfficialRate.slab_max_inr >= amt),
                )
            )

        stmt = select(OfficialRate).where(*filters).order_by(OfficialRate.slab_min_inr.asc().nullsfirst(), OfficialRate.tenure_min_days.asc().nullsfirst())
        rows = (await self.db.execute(stmt)).scalars().all()
        if not rows:
            return {
                "integration_mode": INTEGRATION_MODE,
                "status": "INSUFFICIENT_GROUNDING",
                "product_type": ptype,
                "customer_segment": seg,
                "rates": [],
                "citations": [],
                "message": "No matching rate slab was found in the approved Rates at a Glance sheet.",
            }

        rates_out = []
        citations = []
        seen_cites: set[tuple[str, int]] = set()
        for r in rows:
            eff = r.effective_date.isoformat() if r.effective_date else DEFAULT_EFFECTIVE_DATE
            rates_out.append({
                "product_type": r.product_type,
                "product_subtype": r.product_subtype,
                "customer_segment": r.customer_segment,
                "slab_min_inr": f"{r.slab_min_inr:.2f}" if r.slab_min_inr is not None else None,
                "slab_max_inr": f"{r.slab_max_inr:.2f}" if r.slab_max_inr is not None else None,
                "tenure_min_days": r.tenure_min_days,
                "tenure_max_days": r.tenure_max_days,
                "rate_pct": f"{r.rate_pct:.2f}" if r.rate_pct is not None else None,
                "fee_inr": f"{r.fee_inr:.2f}" if r.fee_inr is not None else None,
                "notes": r.notes,
                "effective_date": eff,
                "source_doc": r.source_doc,
                "source_page": r.source_page,
            })
            ck = (r.source_doc, r.source_page)
            if ck not in seen_cites:
                seen_cites.add(ck)
                citations.append({"source_doc": r.source_doc, "page": r.source_page, "effective_date": eff})

        return {
            "integration_mode": INTEGRATION_MODE,
            "status": "OK",
            "product_type": ptype,
            "customer_segment": seg,
            "effective_date": rates_out[0]["effective_date"],
            "rates": rates_out,
            "citations": citations,
            "requires_profile_disclaimer": True,
            "disclaimer": PROFILE_DISCLAIMER,
        }

    async def recommend_product(self, need: str, category: str | None = None) -> dict[str, Any]:
        """Recommend approved product(s) grounded strictly in KB with mandatory disclaimer (FR-16)."""
        res = await self.search_product_kb(need, category=category, top_k=2)
        if res["status"] != "OK":
            return res
        res["recommendation_basis"] = (need or "").strip()[:160]
        res["requires_profile_disclaimer"] = True
        res["disclaimer"] = PROFILE_DISCLAIMER
        return res
