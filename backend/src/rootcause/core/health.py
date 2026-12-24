"""Dependency checks used by the health endpoint."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

import structlog
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

Check = Callable[[], Awaitable[None]]
Status = Literal["ok", "unavailable"]

log = structlog.get_logger()


async def check_postgres(engine: AsyncEngine) -> None:
    """Fail unless PostgreSQL answers and the vector extension is installed."""
    async with engine.connect() as connection:
        result = await connection.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        )
        if result.scalar() is None:
            raise RuntimeError("PostgreSQL is reachable but the vector extension is missing")


async def check_redis(client: Redis) -> None:
    await client.ping()


async def run_checks(checks: dict[str, Check], timeout_s: float = 2.0) -> dict[str, Status]:
    """Run all checks at once. One slow or failed dependency never hides the others."""

    async def run(name: str, check: Check) -> tuple[str, Status]:
        try:
            async with asyncio.timeout(timeout_s):
                await check()
        except Exception as error:
            # The type is enough to diagnose; messages can contain connection details.
            log.warning("health_check_failed", dependency=name, error_type=type(error).__name__)
            return name, "unavailable"
        return name, "ok"

    return dict(await asyncio.gather(*(run(name, check) for name, check in checks.items())))
