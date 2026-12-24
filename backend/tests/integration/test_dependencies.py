"""These tests need `docker compose up -d --wait` and a .env file."""

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from rootcause.core.config import get_settings
from rootcause.core.health import check_postgres, check_redis

pytestmark = pytest.mark.integration


async def test_postgres_calculates_vector_distance() -> None:
    engine = create_async_engine(get_settings().database_url)
    try:
        await check_postgres(engine)
        async with engine.connect() as connection:
            distance = await connection.scalar(text("SELECT '[0,0]'::vector <-> '[3,4]'::vector"))
        assert distance == 5.0
    finally:
        await engine.dispose()


async def test_redis_requires_the_configured_password() -> None:
    settings = get_settings()
    client = Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=settings.redis_password.get_secret_value(),
    )
    try:
        await check_redis(client)
    finally:
        await client.aclose()
