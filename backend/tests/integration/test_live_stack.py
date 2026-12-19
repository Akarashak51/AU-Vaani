"""Live-stack integration tests: REAL Redis (Lua) + REAL PostgreSQL mock bank.

Auto-skipped when Redis/Postgres or the seeded data are unavailable. Run after `make migrate seed-dev`.
"""
import asyncio
import os
import re
import uuid
from collections import Counter

import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.control_plane import errors as E
from app.control_plane.fsm import RedisFSM, SessionState
from app.control_plane.gateway import PolicyGateway
from app.control_plane.otp_service import MAX_OTP_ATTEMPTS, IsolatedOTPService
from app.mock_bank.repository import MockBankRepository

DB_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://auv:auv_local_pass@localhost:5432/au_vaani")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")


@pytest_asyncio.fixture
async def stack():
    redis = Redis.from_url(REDIS_URL, socket_connect_timeout=0.5)
    engine = create_async_engine(DB_URL)
    try:
        await redis.ping()
        async with engine.connect() as c:
            n = (await c.execute(text("select count(*) from customers"))).scalar_one()
            if n < 2:
                pytest.skip("mock bank not seeded")
    except Exception:  # noqa: BLE001
        await redis.aclose()
        await engine.dispose()
        pytest.skip("live Redis/PostgreSQL stack unavailable")
    maker = async_sessionmaker(engine, expire_on_commit=False)
    fsm = RedisFSM(redis, prefix=f"auv:test:{uuid.uuid4().hex[:8]}")
    otp = IsolatedOTPService(fsm, "a" * 64)
    sms: list[dict] = []

    async def cap(ev):
        sms.append(ev)

    async with maker() as db:
        repo = MockBankRepository(db)
        gw = PolicyGateway(fsm, otp, repo, emit_isolated_sms=cap)
        rows = (await db.execute(text(
            "select c.cif_id, c.mobile_normalized from customers c join debit_cards d on d.cif_id=c.cif_id "
            "where d.block_status='ACTIVE' order by c.cif_id limit 2"))).all()
        yield {"fsm": fsm, "otp": otp, "gw": gw, "db": db, "sms": sms, "a": rows[0], "b": rows[1], "maker": maker}
    keys = [k async for k in redis.scan_iter(match=f"{fsm.prefix}:*")]
    if keys:
        await redis.delete(*keys)
    await redis.aclose()
    await engine.dispose()


async def _login(s, mobile):
    sid = (await s["fsm"].create_session())["session_id"]
    await s["gw"].execute(sid, "initiate_simulated_auth", {"identifier": mobile})
    await s["otp"].verify_otp(sid, s["sms"][-1]["otp"])
    return sid


@pytest.mark.asyncio
async def test_full_card_journey_and_exactly_once_commit(stack):
    s = stack
    (cif, mobile) = s["a"]
    sid = await _login(s, mobile)
    await s["fsm"].advance_turn(sid)
    staged = await s["gw"].execute(sid, "stage_debit_card_channel_toggle", {"channel": "POS", "enabled": False})
    with pytest.raises(E.ConfirmationRequiredError):  # no read-back yet
        await s["gw"].execute(sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="yes confirm")
    await s["fsm"].mark_readback_sent(sid)
    with pytest.raises(E.ConfirmationRequiresNewTurnError):  # same turn
        await s["gw"].execute(sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="yes confirm")
    await s["fsm"].advance_turn(sid)
    with pytest.raises(E.ConfirmationRequiredError):  # negated confirmation
        await s["gw"].execute(sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="don't do it")
    res = await asyncio.gather(
        *[s["gw"].execute(sid, "commit_staged_action", {"confirm_token": staged["confirm_token"]}, caller_utterance="yes confirm") for _ in range(2)],
        return_exceptions=True,
    )
    ok = [r for r in res if isinstance(r, dict) and r.get("verified")]
    assert len(ok) == 1, res
    assert re.fullmatch(r"AUV-TXN-\d{6}", ok[0]["receipt_id"])
    n = (await s["db"].execute(text("select count(*) from action_receipts where cif_id=:c"), {"c": cif})).scalar_one()
    pos = (await s["db"].execute(text("select pos_enabled from debit_cards where cif_id=:c"), {"c": cif})).scalar_one()
    assert n >= 1 and pos is False
    # restore for re-runs
    await s["db"].execute(text("update debit_cards set pos_enabled=true where cif_id=:c"), {"c": cif})
    await s["db"].execute(text("delete from action_receipts where cif_id=:c"), {"c": cif})
    await s["db"].commit()


@pytest.mark.asyncio
async def test_idor_cross_customer_card_denied_on_real_db(stack):
    s = stack
    sid = await _login(s, s["a"][1])
    b_last4 = (await s["db"].execute(text("select card_last4 from debit_cards where cif_id=:c"), {"c": s["b"][0]})).scalar_one()
    a_last4 = (await s["db"].execute(text("select card_last4 from debit_cards where cif_id=:c"), {"c": s["a"][0]})).scalar_one()
    if b_last4 == a_last4:
        pytest.skip("card last4 collision in seed")
    with pytest.raises(E.ForbiddenResourceError):
        await s["gw"].execute(sid, "stage_debit_card_block", {"card_last4_hint": b_last4, "block_mode": "TEMPORARY"})


@pytest.mark.asyncio
async def test_otp_burst_on_real_redis_cannot_exceed_max_attempts(stack):
    s = stack
    sid = (await s["fsm"].create_session())["session_id"]
    await s["gw"].execute(sid, "initiate_simulated_auth", {"identifier": s["a"][1]})
    real = s["sms"][-1]["otp"]
    window = [f"{(int(real) + k) % 1_000_000:06d}" for k in range(-200, 200)]

    async def g(c):
        try:
            await s["otp"].verify_otp(sid, c)
            return "OK"
        except E.InvalidOTPError:
            return "invalid"
        except E.AuthLockedError:
            return "locked"

    out = Counter(await asyncio.gather(*[g(c) for c in window]))
    state = (await s["fsm"].get_session(sid))["state"]
    assert out["OK"] + out["invalid"] <= MAX_OTP_ATTEMPTS
    assert state in (SessionState.AUTH_LOCKED.value, SessionState.AUTH_VERIFIED.value)
    assert (state == SessionState.AUTH_VERIFIED.value) == (out["OK"] == 1)
