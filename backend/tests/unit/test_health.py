import asyncio

import pytest
from fastapi.testclient import TestClient

from rootcause.api.app import create_app
from rootcause.core.health import Check, run_checks

from .test_config import make_settings


async def passing() -> None:
    return None


async def failing() -> None:
    raise ConnectionError("host=secret-host")


async def hanging() -> None:
    await asyncio.sleep(60)


def client_with(checks: dict[str, Check]) -> TestClient:
    return TestClient(create_app(make_settings(), checks))


def test_healthy() -> None:
    with client_with({"postgres": passing, "redis": passing}) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "dependencies": {"postgres": "ok", "redis": "ok"}}


def test_failed_dependency_returns_503_without_details() -> None:
    with client_with({"postgres": failing, "redis": passing}) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["dependencies"] == {"postgres": "unavailable", "redis": "ok"}
    assert "secret-host" not in response.text


async def test_hanging_dependency_times_out() -> None:
    result = await run_checks({"slow": hanging, "fast": passing}, timeout_s=0.05)
    assert result == {"slow": "unavailable", "fast": "ok"}


@pytest.mark.parametrize(("supplied", "kept"), [("abc-123", True), ("bad id!", False)])
def test_request_id_is_kept_only_when_safe(supplied: str, kept: bool) -> None:
    with client_with({"postgres": passing}) as client:
        response = client.get("/api/v1/health", headers={"X-Request-ID": supplied})
    assert (response.headers["X-Request-ID"] == supplied) is kept
    assert response.headers["X-Request-ID"]
