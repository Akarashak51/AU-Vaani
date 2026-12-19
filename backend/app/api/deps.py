"""FastAPI dependency providers for Redis, FSM, OTP service, and auth headers."""
from __future__ import annotations

from collections.abc import AsyncGenerator

from fastapi import Depends, Header, Request
from redis.asyncio import Redis

from app.config import Settings, get_settings
from app.control_plane.errors import AuthRequiredError, ResourceNotFoundError
from app.control_plane.fsm import RedisFSM
from app.control_plane.otp_service import IsolatedOTPService
from app.security.rate_limiter import RedisRateLimiter
from app.security.session_token import make_session_token, tokens_match


async def get_redis(settings: Settings = Depends(get_settings)) -> AsyncGenerator[Redis, None]:
    client = Redis.from_url(settings.redis_url, socket_connect_timeout=0.3, socket_timeout=0.5)
    try:
        yield client
    finally:
        await client.aclose()


def get_fsm(redis_client: Redis = Depends(get_redis)) -> RedisFSM:
    return RedisFSM(redis_client)


def get_otp_service(
    fsm: RedisFSM = Depends(get_fsm),
    settings: Settings = Depends(get_settings),
) -> IsolatedOTPService:
    return IsolatedOTPService(fsm, settings.server_pepper_hex)


def get_rate_limiter(redis_client: Redis = Depends(get_redis)) -> RedisRateLimiter:
    return RedisRateLimiter(redis_client)


def require_admin_token(
    authorization: str = Header(default=""),
    settings: Settings = Depends(get_settings),
) -> None:
    expected = f"Bearer {settings.demo_admin_token}"
    if not tokens_match(expected, authorization):
        raise AuthRequiredError("Valid admin bearer token is required.")


async def require_session_token(
    session_id: str,
    authorization: str = Header(default=""),
    x_session_token: str = Header(default=""),
    fsm: RedisFSM = Depends(get_fsm),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Bind every session-scoped REST call to the ws_token issued at session creation.

    Missing session and wrong token are indistinguishable to the caller (no session-id probing).
    """
    provided = x_session_token or (authorization[7:] if authorization.lower().startswith("bearer ") else "")
    try:
        sess = await fsm.get_session(session_id)
    except ResourceNotFoundError:
        raise AuthRequiredError("Valid session token is required.") from None
    expected = make_session_token(settings.ws_jwt_secret, session_id, sess["interaction_id"])
    if not provided or not tokens_match(expected, provided):
        raise AuthRequiredError("Valid session token is required.")
    return sess


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def require_supervisor_token(
    authorization: str = Header(default=""),
    settings: Settings = Depends(get_settings),
) -> None:
    expected = f"Bearer {settings.demo_supervisor_token}"
    admin_expected = f"Bearer {settings.demo_admin_token}"
    if not (tokens_match(expected, authorization) or tokens_match(admin_expected, authorization)):
        raise AuthRequiredError("Valid supervisor bearer token is required.")
