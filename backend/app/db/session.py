from collections.abc import AsyncGenerator

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings

settings = get_settings()
engine = create_async_engine(settings.database_url, pool_pre_ping=True, pool_size=10, max_overflow=10)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def check_postgres() -> str:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return "up"
    except Exception:  # noqa: BLE001
        return "down"


async def check_redis() -> str:
    client = Redis.from_url(settings.redis_url, socket_connect_timeout=0.5, socket_timeout=0.5)
    try:
        await client.ping()
        return "up"
    except Exception:  # noqa: BLE001
        return "down"
    finally:
        await client.aclose()


async def check_data_mode() -> str:
    """`OFFICIAL` only when rate + KB data come from the approved documents; `DEV_SEED` means placeholder content.

    Surfaced on /ready so a demo can never silently run on placeholder rates.
    """
    try:
        async with engine.connect() as conn:
            dev = (
                await conn.execute(
                    text(
                        "SELECT (SELECT count(*) FROM official_rates WHERE source_doc ILIKE 'DEV%') + "
                        "(SELECT count(*) FROM kb_chunks WHERE doc_name ILIKE '%\\_DEV%')"
                    )
                )
            ).scalar_one()
            total = (await conn.execute(text("SELECT count(*) FROM official_rates"))).scalar_one()
        if total == 0:
            return "EMPTY"
        return "DEV_SEED" if dev else "OFFICIAL"
    except Exception:  # noqa: BLE001
        return "UNKNOWN"
