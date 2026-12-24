"""FastAPI application factory."""

import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import partial
from typing import Literal

import structlog
from fastapi import FastAPI, Request, Response, status
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import create_async_engine

from rootcause.core.config import Settings, get_settings
from rootcause.core.health import Check, Status, check_postgres, check_redis, run_checks
from rootcause.core.logging import configure_logging

_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    dependencies: dict[str, Status]


def create_app(settings: Settings | None = None, checks: dict[str, Check] | None = None) -> FastAPI:
    """Build the app. Tests pass `checks` to replace the real dependencies."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_async_engine(settings.database_url, pool_size=5, pool_pre_ping=True)
        redis = Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            password=settings.redis_password.get_secret_value(),
        )
        app.state.checks = checks or {
            "postgres": partial(check_postgres, engine),
            "redis": partial(check_redis, redis),
        }
        try:
            yield
        finally:
            await redis.aclose()
            await engine.dispose()

    app = FastAPI(title="RootCause AI", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def add_request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Accept a caller's ID only if it is safe to write into logs and headers.
        supplied = request.headers.get("X-Request-ID", "")
        request_id = supplied if _REQUEST_ID.fullmatch(supplied) else uuid.uuid4().hex
        with structlog.contextvars.bound_contextvars(request_id=request_id):
            response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @app.get(
        "/api/v1/health",
        responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
    )
    async def health(request: Request, response: Response) -> HealthResponse:
        dependencies = await run_checks(request.app.state.checks)
        healthy = all(state == "ok" for state in dependencies.values())
        if not healthy:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="ok" if healthy else "degraded", dependencies=dependencies)

    return app
