from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from rootcause.api.deps import AppSettings, Database, Viewer, limit_rate
from rootcause.identity.models import Role
from rootcause.identity.service import authenticate, create_token

router = APIRouter(prefix="/auth", tags=["auth"])


class Token(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - a scheme, not a secret
    expires_in: int


class CurrentUser(BaseModel):
    email: str
    role: Role


@router.get("/me")
async def who_am_i(user: Viewer) -> CurrentUser:
    return CurrentUser(email=user.email, role=Role(user.role))


@router.post("/token")
async def sign_in(
    request: Request,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    settings: AppSettings,
    database: Database,
) -> Token:
    """Exchange an email (in the `username` field) and password for a token."""
    client = request.client.host if request.client else "unknown"
    await limit_rate(request.app.state.redis, "sign_in", client, limit=10)
    async with database() as session:
        user = await authenticate(session, form.username, form.password)
    lifetime = timedelta(minutes=settings.access_token_minutes)
    token = create_token(user.id, settings.auth_secret.get_secret_value(), lifetime)
    return Token(access_token=token, expires_in=int(lifetime.total_seconds()))
