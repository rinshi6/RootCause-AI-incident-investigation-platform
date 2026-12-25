import uuid
from datetime import timedelta
from typing import cast

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from rootcause.api.app import create_app
from rootcause.api.deps import limit_rate
from rootcause.core.errors import UnauthenticatedError
from rootcause.identity.models import Role
from rootcause.identity.service import create_token, user_from_token
from rootcause.incidents.telemetry import downsample

from .test_config import make_settings


def test_roles_build_on_each_other() -> None:
    assert Role.ADMIN.includes(Role.VIEWER)
    assert Role.ENGINEER.includes(Role.ENGINEER)
    assert not Role.VIEWER.includes(Role.ENGINEER)


@pytest.mark.parametrize(
    ("secret", "minutes"), [("a" * 32, -1), ("b" * 32, 5)], ids=["expired", "wrong key"]
)
async def test_bad_tokens_are_rejected(secret: str, minutes: int) -> None:
    token = create_token(uuid.uuid4(), secret, timedelta(minutes=minutes))
    with pytest.raises(UnauthenticatedError):
        await user_from_token(cast(AsyncSession, None), token, "a" * 32)


async def test_rate_limit_allows_calls_while_redis_is_down() -> None:
    client = Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.2)
    await limit_rate(client, "test", "someone", limit=0)


def test_downsampling_averages_blocks_and_ignores_gaps() -> None:
    frame = pd.DataFrame({"a": [1.0, 3.0, np.nan, 5.0, 7.0]}, index=range(100, 105))
    reduced = downsample(frame, 3)
    assert reduced.index.to_list() == [100, 102, 104]
    assert reduced["a"].to_list() == [2.0, 5.0, 7.0]


def test_errors_are_problem_details_and_hide_internals() -> None:
    app = create_app(make_settings(), {})

    @app.get("/broken")
    async def broken() -> None:
        raise RuntimeError("password=hunter2")

    with TestClient(app) as client:
        crashed = client.get("/broken", headers={"X-Request-ID": "abc"})
        missing = client.get("/nowhere")
        anonymous = client.get("/api/v1/incidents")
    assert (crashed.status_code, crashed.json()["code"]) == (500, "internal_error")
    assert crashed.json()["request_id"] == crashed.headers["X-Request-ID"] == "abc"
    assert "hunter2" not in crashed.text
    assert missing.headers["Content-Type"] == "application/problem+json"
    assert (anonymous.status_code, anonymous.headers["WWW-Authenticate"]) == (401, "Bearer")
