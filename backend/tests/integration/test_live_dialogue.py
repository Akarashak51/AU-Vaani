"""Live end-to-end dialogue journeys: DialogueManager -> PolicyGateway -> REAL Redis + REAL PostgreSQL (+KB).

Auto-skipped when the live stack is unavailable.
"""
import os
import uuid

import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.control_plane.fsm import RedisFSM
from app.control_plane.gateway import PolicyGateway
from app.control_plane.otp_service import IsolatedOTPService
from app.dialogue.manager import DialogueManager
from app.kb.handler import make_kb_handler
from app.kb.repository import KBRepository
from app.mock_bank.repository import MockBankRepository

DB_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://auv:auv_local_pass@localhost:5432/au_vaani")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")


@pytest_asyncio.fixture
async def live():
    redis = Redis.from_url(REDIS_URL, socket_connect_timeout=0.5)
    engine = create_async_engine(DB_URL)
    try:
        await redis.ping()
        async with engine.connect() as c:
            if (await c.execute(text("select count(*) from customers"))).scalar_one() < 1:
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
        gw = PolicyGateway(
            fsm, otp, MockBankRepository(db),
            kb_handler=make_kb_handler(KBRepository(db, embed_mode="mock")), emit_isolated_sms=cap,
        )
        row = (await db.execute(text(
            "select c.cif_id, c.mobile_normalized from customers c join debit_cards d on d.cif_id=c.cif_id "
            "where d.block_status='ACTIVE' order by c.cif_id limit 1"))).one()
        yield {"dm": DialogueManager(fsm, gw), "fsm": fsm, "otp": otp, "sms": sms, "db": db, "cif": row[0], "mobile": row[1]}
    keys = [k async for k in redis.scan_iter(match=f"{fsm.prefix}:*")]
    if keys:
        await redis.delete(*keys)
    await redis.aclose()
    await engine.dispose()


@pytest.mark.asyncio
async def test_public_kb_answer_needs_no_auth_and_never_invents(live):
    sid = (await live["fsm"].create_session())["session_id"]
    r = await live["dm"].handle_turn(sid, "What is the interest rate on FD for 2 years?")
    assert r.tool_used == "get_official_rate" and r.state == "UNVERIFIED"
    r = await live["dm"].handle_turn(sid, "What is the bitcoin trading fee?")
    assert r.warning == "INTENT_UNMATCHED"


@pytest.mark.asyncio
async def test_spoken_mobile_number_starts_authentication(live):
    sid = (await live["fsm"].create_session())["session_id"]
    r = await live["dm"].handle_turn(sid, f"my mobile number is {live['mobile']}")
    assert r.tool_used == "initiate_simulated_auth" and r.state == "OTP_PENDING"
    assert len(live["sms"]) == 1
    assert live["mobile"] not in r.reply_text


@pytest.mark.asyncio
async def test_spoken_otp_is_refused_and_masked(live):
    sid = (await live["fsm"].create_session())["session_id"]
    await live["dm"].handle_turn(sid, f"{live['mobile']}")
    r = await live["dm"].handle_turn(sid, f"my otp is {live['sms'][-1]['otp']}")
    assert r.warning == "SPOKEN_OTP_REDACTED"
    assert (await live["fsm"].get_session(sid))["state"] == "OTP_PENDING"


@pytest.mark.asyncio
async def test_full_card_journey_with_negation_then_real_confirmation(live):
    dm, fsm = live["dm"], live["fsm"]
    sid = (await fsm.create_session())["session_id"]
    assert (await dm.handle_turn(sid, f"{live['mobile']}")).state == "OTP_PENDING"
    await live["otp"].verify_otp(sid, live["sms"][-1]["otp"])
    r = await dm.handle_turn(sid, "mera POS band karo — nahi, sirf ECOM band karo")
    assert r.state == "ACTION_STAGED" and "ECOM" in r.reply_text.upper()
    r = await dm.handle_turn(sid, "don't do it")  # negated: must NOT commit
    assert (await fsm.get_session(sid))["state"] in ("ACTION_STAGED", "AUTH_VERIFIED")
    cnt = (await live["db"].execute(text("select count(*) from action_receipts where cif_id=:c"), {"c": live["cif"]})).scalar_one()
    assert cnt == 0
    r = await dm.handle_turn(sid, "mera POS band karo — nahi, sirf ECOM band karo")
    r = await dm.handle_turn(sid, "yes, confirm")
    assert r.tool_used == "commit_staged_action"
    ecom = (await live["db"].execute(text("select ecom_enabled from debit_cards where cif_id=:c"), {"c": live["cif"]})).scalar_one()
    assert ecom is False
    await live["db"].execute(text("update debit_cards set ecom_enabled=true where cif_id=:c"), {"c": live["cif"]})
    await live["db"].execute(text("delete from action_receipts where cif_id=:c"), {"c": live["cif"]})
    await live["db"].commit()


@pytest.mark.asyncio
async def test_fraud_goes_to_cards_and_fraud_with_context(live):
    sid = (await live["fsm"].create_session())["session_id"]
    r = await live["dm"].handle_turn(sid, "there is an unauthorized transaction on my card")
    assert r.escalated and r.department == "CARDS_AND_FRAUD"
