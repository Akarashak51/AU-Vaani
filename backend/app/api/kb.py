"""Public read-only Knowledge Base & deterministic rate-sheet preview route (API Contract §2)."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.session import get_db
from app.kb.repository import KBRepository

router = APIRouter(prefix="/api/v1/kb", tags=["knowledge-base"])

ProductType = Literal[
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
]


@router.get("/rates")
async def get_rates_preview(
    product_type: ProductType = Query(..., description="Approved banking product category"),
    customer_segment: Literal["GENERAL", "SENIOR_CITIZEN"] = Query("GENERAL"),
    tenure_days: int | None = Query(None, ge=1, le=3650),
    amount_inr: float | None = Query(None, ge=0),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Deterministic SQL lookup over Rates at a Glance (effective 23 April 2026)."""
    repo = KBRepository(db, embed_mode=settings.kb_embed_mode, aws_region=settings.aws_region)
    return await repo.get_official_rate(
        product_type=product_type,
        customer_segment=customer_segment,
        tenure_days=tenure_days,
        amount_inr=amount_inr,
    )
