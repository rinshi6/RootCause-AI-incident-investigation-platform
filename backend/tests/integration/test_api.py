from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import create_engine, text

from rootcause.core.config import AdminSettings, Settings
from rootcause.identity.models import Role

from .conftest import PASSWORD

pytestmark = pytest.mark.integration
Tokens = dict[Role, dict[str, str]]


@pytest.fixture
def incidents(client: TestClient, tokens: Tokens) -> list[str]:
    client.post("/api/v1/datasets/import", json={"dataset": "demo"}, headers=tokens[Role.ADMIN])
    page = client.get("/api/v1/incidents", headers=tokens[Role.VIEWER]).json()
    return [item["id"] for item in page["items"]]


def test_health_uses_the_real_dependencies(client: TestClient) -> None:
    assert client.get("/api/v1/health").json()["status"] == "ok"


def test_sign_in_and_rate_limit(client: TestClient, tokens: Tokens, settings: Settings) -> None:
    redis = Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=settings.redis_password.get_secret_value(),
    )
    for key in redis.scan_iter("rate:sign_in:testclient:*"):
        redis.delete(key)

    def sign_in(email: str, password: str) -> tuple[int, dict[str, str]]:
        form = {"username": email, "password": password}
        response = client.post("/api/v1/auth/token", data=form)
        return response.status_code, response.json()

    status, token = sign_in("Viewer@example.com", PASSWORD)
    assert status == 200
    headers = {"Authorization": f"Bearer {token['access_token']}"}
    assert client.get("/api/v1/incidents", headers=headers).status_code == 200

    wrong_password = sign_in("viewer@example.com", "wrong")
    unknown_user = sign_in("nobody@example.com", "wrong")
    assert wrong_password[0] == unknown_user[0] == 401
    assert wrong_password[1]["detail"] == unknown_user[1]["detail"]

    # At least 11 calls fall into one of the two minutes that this loop can touch.
    assert 429 in {sign_in("nobody@example.com", "wrong")[0] for _ in range(22)}


@pytest.mark.parametrize(
    ("method", "path", "allowed_from"),
    [
        ("GET", "/api/v1/incidents/{id}/report", Role.VIEWER),
        ("GET", "/api/v1/incidents/{id}/recommendations", Role.VIEWER),
        ("POST", "/api/v1/incidents/{id}/feedback", Role.ENGINEER),
        ("POST", "/api/v1/incidents/{id}/recommendations/{id}/decision", Role.ENGINEER),
        ("GET", "/api/v1/investigations/{id}/events", Role.VIEWER),
        ("GET", "/api/v1/datasets", Role.VIEWER),
        ("GET", "/api/v1/incidents", Role.VIEWER),
        ("POST", "/api/v1/incidents", Role.ENGINEER),
        ("POST", "/api/v1/datasets/import", Role.ADMIN),
    ],
)
def test_roles_are_enforced(
    client: TestClient, tokens: Tokens, method: str, path: str, allowed_from: Role
) -> None:
    assert client.request(method, path).status_code == 401
    for role in Role:
        # An empty body is invalid, so an allowed POST gives 422 and changes nothing.
        status = client.request(method, path, headers=tokens[role]).status_code
        assert (status == 403) is not role.includes(allowed_from), (role, status)


def test_locked_out_user_loses_access_at_once(
    client: TestClient, tokens: Tokens, admin: AdminSettings
) -> None:
    engine = create_engine(admin.owner_url)
    with engine.begin() as connection:
        connection.execute(text("UPDATE users SET is_active = false WHERE role = 'viewer'"))
    engine.dispose()
    assert client.get("/api/v1/incidents", headers=tokens[Role.VIEWER]).status_code == 401


def test_import_is_repeatable_and_shows_no_labels(client: TestClient, tokens: Tokens) -> None:
    body, headers = {"dataset": "demo"}, tokens[Role.ADMIN]
    first = client.post("/api/v1/datasets/import", json=body, headers=headers).json()
    second = client.post("/api/v1/datasets/import", json=body, headers=headers).json()
    assert (first["created"], first["existing"]) == (3, 0)
    assert (second["created"], second["existing"]) == (0, 3)
    listed = client.get("/api/v1/datasets", headers=headers).json()
    assert listed == [{"name": "demo", "cases": 3, "imported": 3}]
    page = client.get("/api/v1/incidents", headers=headers).text
    assert not any(word in page for word in ("adservice", "cpu", "RE1", "development"))

    for name, status in (("missing", 404), ("../eval", 422)):
        response = client.post("/api/v1/datasets/import", json={"dataset": name}, headers=headers)
        assert response.status_code == status


def test_pages_cover_everything_once(client: TestClient, tokens: Tokens) -> None:
    for day in (3, 1, 2, 2, 2):  # equal times must not repeat or skip an incident
        body = {
            "project": "shop",
            "title": f"day {day}",
            "severity": "high" if day == 2 else None,
            "started_at": f"2025-01-0{day}T00:00:00Z",
        }
        created = client.post("/api/v1/incidents", json=body, headers=tokens[Role.ENGINEER])
        assert created.status_code == 201

    def pages(**query: str | int) -> list[str]:
        titles: list[str] = []
        cursor: str | None = None
        while True:
            parameters = query | {"limit": 2} | ({"cursor": cursor} if cursor else {})
            page = client.get("/api/v1/incidents", params=parameters, headers=tokens[Role.VIEWER])
            titles += [item["title"] for item in page.json()["items"]]
            cursor = page.json()["next_cursor"]
            if cursor is None:
                return titles

    assert pages() == ["day 3", "day 2", "day 2", "day 2", "day 1"]
    assert pages(severity="high") == ["day 2"] * 3
    assert pages(started_from="2025-01-03T00:00:00Z") == ["day 3"]
    bad = client.get("/api/v1/incidents?cursor=xyz", headers=tokens[Role.VIEWER])
    assert bad.status_code == 400


def test_metrics_never_show_the_future(
    client: TestClient, tokens: Tokens, incidents: list[str]
) -> None:
    url, headers = f"/api/v1/incidents/{incidents[0]}/metrics", tokens[Role.VIEWER]
    query: dict[str, str | int] = {"service": "adservice", "metric": "cpu", "points": 480}
    everything = client.get(url, params=query, headers=headers).json()
    assert len(everything["times"]) == 480
    assert len(everything["series"]) == 1

    present = "2025-01-01T00:01:40Z"
    visible = client.get(url, params=query | {"until": present}, headers=headers).json()
    assert len(visible["times"]) == 100
    assert max(visible["times"]) < present
    assert visible["series"][0]["values"] == everything["series"][0]["values"][:100]

    assert client.get(url, params={"service": "nope"}, headers=headers).status_code == 404


def test_parallel_requests_with_one_key_create_one_investigation(
    client: TestClient, tokens: Tokens, incidents: list[str]
) -> None:
    headers = tokens[Role.ENGINEER] | {"Idempotency-Key": "k1"}

    def request(incident: str) -> tuple[int, str]:
        url = f"/api/v1/incidents/{incident}/investigate"
        response = client.post(url, json={}, headers=headers)
        return response.status_code, response.json().get("id")

    with ThreadPoolExecutor(5) as pool:
        results = set(pool.map(request, [incidents[0]] * 5))
    assert len(results) == 1
    assert results.pop()[0] == 202
    assert request(incidents[1])[0] == 409


def test_status_needs_an_investigation(
    client: TestClient, tokens: Tokens, incidents: list[str]
) -> None:
    url = f"/api/v1/incidents/{incidents[0]}/status"
    assert client.get(url, headers=tokens[Role.VIEWER]).status_code == 404


def test_changes_are_audited(
    client: TestClient, tokens: Tokens, incidents: list[str], admin: AdminSettings
) -> None:
    headers = tokens[Role.ENGINEER] | {"X-Request-ID": "trace-me"}
    client.post(f"/api/v1/incidents/{incidents[0]}/investigate", json={}, headers=headers)
    engine = create_engine(admin.owner_url)
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT action, request_id FROM audit_logs ORDER BY created_at DESC")
        ).all()
    engine.dispose()
    assert tuple(rows[0]) == ("investigation.request", "trace-me")
    assert rows[1].action == "dataset.import"
