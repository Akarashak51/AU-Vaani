"""Adapter bridging PolicyGateway `PUBLIC_READ` tool calls to KBRepository."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

INTEGRATION_MODE = "SIMULATED_MOCK_BANK"


def make_kb_handler(kb_repo: Any) -> Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]:
    async def _handle(tool_name: str, params: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "search_product_kb":
            return await kb_repo.search_product_kb(
                query=str(params.get("query") or ""),
                category=params.get("category"),
                top_k=int(params.get("top_k") or 3),
            )
        if tool_name == "get_official_rate":
            return await kb_repo.get_official_rate(
                product_type=str(params.get("product_type") or ""),
                customer_segment=str(params.get("customer_segment") or "GENERAL"),
                tenure_days=params.get("tenure_days"),
                amount_inr=params.get("amount_inr"),
            )
        if tool_name == "recommend_product":
            return await kb_repo.recommend_product(
                need=str(params.get("need") or params.get("query") or ""),
                category=params.get("category"),
            )
        return {"integration_mode": INTEGRATION_MODE, "status": "INSUFFICIENT_GROUNDING", "tool": tool_name}

    return _handle
