"""What route handlers receive from the application."""

import time
from collections.abc import Awaitable, Callable
from typing import Annotated

import structlog
from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from redis.asyncio import Redis
from redis.exceptions import RedisError

from rootcause.core.config import Settings
from rootcause.core.database import Sessions
from rootcause.core.errors import ForbiddenError, RateLimitedError, UnauthenticatedError
from rootcause.identity.models import Role, User
from rootcause.identity.service import user_from_token

log = structlog.get_logger()
_bearer = OAuth2PasswordBearer("/api/v1/auth/token", auto_error=False)


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _sessions(request: Request) -> Sessions:
    sessions: Sessions = request.app.state.sessions
    return sessions


AppSettings = Annotated[Settings, Depends(_settings)]
# Handlers open their own transactions, so a commit always happens before the reply.
Database = Annotated[Sessions, Depends(_sessions)]


async def _current_user(
    token: Annotated[str | None, Depends(_bearer)], settings: AppSettings, database: Database
) -> User:
    if token is None:
        raise UnauthenticatedError("sign in first")
    async with database() as session:
        return await user_from_token(session, token, settings.auth_secret.get_secret_value())


def _require(role: Role) -> Callable[[User], Awaitable[User]]:
    async def check(user: Annotated[User, Depends(_current_user)]) -> User:
        if not Role(user.role).includes(role):
            raise ForbiddenError(f"this needs the {role} role")
        return user

    return check


Viewer = Annotated[User, Depends(_require(Role.VIEWER))]
Engineer = Annotated[User, Depends(_require(Role.ENGINEER))]
Admin = Annotated[User, Depends(_require(Role.ADMIN))]


async def limit_rate(redis: Redis, name: str, who: str, limit: int, window_s: int = 60) -> None:
    """Allow `limit` calls per window. If Redis is down, allow the call and log it."""
    now = int(time.time())
    key = f"rate:{name}:{who}:{now // window_s}"
    try:
        async with redis.pipeline() as pipe:
            pipe.incr(key)
            pipe.expire(key, window_s)
            count, _ = await pipe.execute()
    except RedisError as error:
        log.warning("rate_limit_skipped", limit_name=name, error_type=type(error).__name__)
        return
    if count > limit:
        raise RateLimitedError("too many requests", window_s - now % window_s)
