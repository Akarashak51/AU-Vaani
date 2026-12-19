"""Security utilities: 3-point PII masking, strict confirmation classifier, rate limiter."""
from app.security.confirmation import ConfirmationResult, evaluate_confirmation
from app.security.redactor import (
    RedactionResult,
    mask_account,
    mask_card,
    mask_cif,
    mask_mobile,
    mask_name_for_audit,
    redact_dict,
    redact_text,
)

__all__ = [
    "ConfirmationResult",
    "RedactionResult",
    "evaluate_confirmation",
    "mask_account",
    "mask_card",
    "mask_cif",
    "mask_mobile",
    "mask_name_for_audit",
    "redact_dict",
    "redact_text",
]
