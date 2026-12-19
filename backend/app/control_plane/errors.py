"""Standardized error catalog matching docs/04_API_AND_WS_CONTRACT.md §1."""
from __future__ import annotations

import datetime as dt
from typing import Any


class ControlPlaneError(Exception):
    http_status: int = 400
    code: str = "INVALID_PAYLOAD"
    retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        interaction_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.interaction_id = interaction_id

    def to_envelope(self, integration_mode: str = "SIMULATED_MOCK_BANK") -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "interaction_id": self.interaction_id,
                "retryable": self.retryable,
                "details": self.details,
            },
            "integration_mode": integration_mode,
            "timestamp": dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z"),
        }


class InvalidPayloadError(ControlPlaneError):
    http_status = 400
    code = "INVALID_PAYLOAD"


class InvalidOTPError(ControlPlaneError):
    http_status = 401
    code = "INVALID_OTP"
    retryable = True


class AuthRequiredError(ControlPlaneError):
    http_status = 403
    code = "AUTH_REQUIRED"


class ForbiddenResourceError(ControlPlaneError):
    http_status = 403
    code = "FORBIDDEN_RESOURCE"


class ResourceNotFoundError(ControlPlaneError):
    http_status = 404
    code = "RESOURCE_NOT_FOUND"


class ConfirmationRequiresNewTurnError(ControlPlaneError):
    http_status = 409
    code = "CONFIRMATION_REQUIRES_NEW_TURN"
    retryable = True


class ConfirmationRequiredError(ControlPlaneError):
    http_status = 409
    code = "CONFIRMATION_REQUIRED"
    retryable = True


class CardPermanentlyBlockedError(ControlPlaneError):
    http_status = 409
    code = "CARD_PERMANENTLY_BLOCKED"


class ValidationFailedError(ControlPlaneError):
    http_status = 422
    code = "VALIDATION_ERROR"


class AuthLockedError(ControlPlaneError):
    http_status = 423
    code = "AUTH_LOCKED"


class RateLimitedError(ControlPlaneError):
    http_status = 429
    code = "RATE_LIMITED"
    retryable = True


class ControlPlaneUnavailableError(ControlPlaneError):
    http_status = 503
    code = "CONTROL_PLANE_UNAVAILABLE"
    retryable = True
