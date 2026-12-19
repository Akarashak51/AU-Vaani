"""Per-session bearer token (HMAC) binding REST/WS calls to the session that created them."""
from __future__ import annotations

import hashlib
import hmac


def make_session_token(secret: str, session_id: str, interaction_id: str) -> str:
    return hmac.new(
        secret.encode("utf-8"), f"{session_id}:{interaction_id}".encode(), hashlib.sha256
    ).hexdigest()


def tokens_match(expected: str, provided: str) -> bool:
    """Constant-time compare on bytes (str compare_digest raises on non-ASCII input)."""
    return hmac.compare_digest(expected.encode("utf-8"), (provided or "").encode("utf-8", "ignore"))
