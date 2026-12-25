"""Authentication and the audit log."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import structlog
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rootcause.core.errors import UnauthenticatedError
from rootcause.identity.models import AuditLog, Role, User

_ALGORITHM = "HS256"
_ISSUER = "rootcause"
_hasher = PasswordHasher()
# Checked when the email is unknown, so that both cases take the same time.
_DUMMY_HASH = _hasher.hash("no user has this password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def _matches(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


async def authenticate(session: AsyncSession, email: str, password: str) -> User:
    user = await session.scalar(select(User).where(User.email == email.lower()))
    known_hash = user.password_hash if user else _DUMMY_HASH
    # Hashing is slow on purpose, so it must not block the event loop.
    correct = await asyncio.to_thread(_matches, known_hash, password)
    if user is None or not user.is_active or not correct:
        raise UnauthenticatedError("wrong email or password")
    return user


def create_token(user_id: uuid.UUID, secret: str, lifetime: timedelta) -> str:
    now = datetime.now(UTC)
    claims = {"iss": _ISSUER, "sub": str(user_id), "iat": now, "exp": now + lifetime}
    return jwt.encode(claims, secret, algorithm=_ALGORITHM)


async def user_from_token(session: AsyncSession, token: str, secret: str) -> User:
    """Load the user each time, so that a role change or lockout applies at once."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[_ALGORITHM],
            issuer=_ISSUER,
            options={"require": ["exp", "iss", "sub"]},
        )
        user = await session.get(User, uuid.UUID(claims["sub"]))
    except (jwt.InvalidTokenError, ValueError) as error:
        raise UnauthenticatedError("invalid or expired token") from error
    if user is None or not user.is_active:
        raise UnauthenticatedError("invalid or expired token")
    return user


def new_user(email: str, password: str, role: Role) -> User:
    return User(email=email.lower(), password_hash=hash_password(password), role=role)


def record_audit(
    session: AsyncSession, user: User, action: str, target_type: str, target_id: object
) -> None:
    """Add to the caller's transaction, so the change and its record succeed together."""
    session.add(
        AuditLog(
            user_id=user.id,
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            request_id=structlog.contextvars.get_contextvars().get("request_id"),
        )
    )
