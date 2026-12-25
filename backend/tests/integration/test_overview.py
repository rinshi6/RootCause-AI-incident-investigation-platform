"""What the dashboard shows first: the filtered list and the totals."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from rootcause import worker
from rootcause.identity.models import Role
from rootcause.worker import Tools

pytestmark = pytest.mark.integration
Headers = dict[Role, dict[str, str]]


async def test_list_and_totals_follow_the_investigations(
    client: TestClient, tokens: Headers, investigate: Callable[..., tuple[str, str]], tools: Tools
) -> None:
    viewer = tokens[Role.VIEWER]

    def listed(**filters: Any) -> list[dict[str, Any]]:
        response = client.get("/api/v1/incidents", params=filters, headers=viewer)
        assert response.status_code == 200, response.text
        items: list[dict[str, Any]] = response.json()["items"]
        return items

    incident, investigation = investigate()
    assert [item["id"] for item in listed(investigation="queued")] == [incident]
    assert len(listed(investigation="none")) == 2
    assert await worker.run_once(tools)

    (found,) = listed(investigation="completed")
    assert found["investigation"]["id"] == investigation
    assert found["suspect"] == "cartservice"
    assert [item["id"] for item in listed(service="cartservice")] == [incident]
    assert listed(service="redis") == []
    # A newer investigation without a result yet hides the older one.
    _, newer = investigate()
    rows = {item["id"]: item for item in listed()}
    assert rows[incident]["investigation"]["id"] == newer and len(rows) == 3
    assert rows[incident]["suspect"] is None

    title = rows[incident]["title"]
    assert [item["id"] for item in listed(q=title.upper())] == [incident]
    assert listed(q="%") == listed(q="Replayed%") == []  # no wildcards
    assert client.get("/api/v1/incidents?investigation=x", headers=viewer).status_code == 422

    # Pages do not repeat or lose anything.
    first = client.get("/api/v1/incidents?limit=2", headers=viewer).json()
    query = {"limit": 2, "cursor": first["next_cursor"]}
    second = client.get("/api/v1/incidents", params=query, headers=viewer).json()
    assert {item["id"] for item in first["items"] + second["items"]} == set(rows)
    assert second["next_cursor"] is None

    url = f"/api/v1/incidents/{incident}"
    for verdict in ("incorrect", "correct"):
        sent = client.post(
            f"{url}/feedback", json={"verdict": verdict}, headers=tokens[Role.ENGINEER]
        )
        assert sent.status_code == 201
    totals = client.get("/api/v1/analytics", headers=viewer).json()
    assert totals["incidents"] == {"open": 3}
    assert totals["investigations"] == {"completed": 1, "queued": 1}
    assert totals["verdicts"] == {"correct": 1}  # only the newest judgement counts
    assert totals["median_seconds"] > 0
    assert [day["investigations"] for day in totals["days"]] == [2]
    assert ["cartservice", "redis"] in client.get(url, headers=viewer).json()["calls"]


def test_empty_system_has_totals(client: TestClient, tokens: Headers) -> None:
    totals = client.get("/api/v1/analytics", headers=tokens[Role.VIEWER]).json()
    assert (totals["incidents"], totals["median_seconds"], totals["days"]) == ({}, None, [])
    assert client.get("/api/v1/analytics").status_code == 401


def test_user_learns_their_own_role(client: TestClient, tokens: Headers) -> None:
    me = client.get("/api/v1/auth/me", headers=tokens[Role.ENGINEER]).json()
    assert me == {"email": "engineer@example.com", "role": "engineer"}
    assert client.get("/api/v1/auth/me").status_code == 401
    # Aggregates only, for everybody who may sign in.
    results = client.get("/api/v1/evaluations/results", headers=tokens[Role.VIEWER])
    assert results.status_code == 200 and results.json()["models"]
