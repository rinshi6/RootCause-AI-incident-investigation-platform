"""The whole way: request, worker, simulated model, database, API."""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from sqlalchemy import create_engine, func, select, text

from rootcause import worker
from rootcause.core.config import AdminSettings, Settings
from rootcause.core.database import Sessions
from rootcause.identity.models import Role
from rootcause.investigation import workflow
from rootcause.investigation.findings import check_answer
from rootcause.investigation.models import AgentToolCall, ApiCall
from rootcause.investigation.recorder import open_checkpointer
from rootcause.llm.client import ModelClient
from rootcause.worker import Tools

from ..fake_openai import FakeOpenAI, Reply, called, completed

pytestmark = pytest.mark.integration
Queue = Callable[..., tuple[str, str]]
Headers = dict[Role, dict[str, str]]

QUESTION = called(("detect_anomalies", {"service": "cartservice"}))
ANSWER = completed(
    json.dumps(
        {
            "abstained": False,
            "abstain_reason": None,
            "hypotheses": [
                {
                    "service": "cartservice",
                    "fault_type": "cpu",
                    "support": "strong",
                    "reasoning": "Its CPU changed far more than anything else.",
                    "supporting": ["E-02"],
                    "contradicting": ["E-01"],
                }
            ],
            "symptoms": ["frontend"],
        }
    )
)
ADVICE = completed(
    json.dumps(
        {
            "summary": "The cart service ran out of CPU.",
            "actions": [
                {"action_id": "relieve-cpu", "service": "cartservice", "reason": "CPU is short."}
            ],
        }
    )
)


def with_model(tools: Tools, *replies: Reply) -> tuple[Tools, FakeOpenAI]:
    server = FakeOpenAI(*replies)
    return replace(tools, model=ModelClient(server.api, "gpt-6-luna")), server


def read_events(client: TestClient, investigation: str, headers: dict[str, str]) -> list[Any]:
    url = f"/api/v1/investigations/{investigation}/events"
    with client.stream("GET", url, headers=headers) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        lines = list(response.iter_lines())
    return [json.loads(line.removeprefix("data: ")) for line in lines if line.startswith("data: ")]


async def test_report_covers_the_whole_investigation(
    client: TestClient, tokens: Headers, investigate: Queue, tools: Tools, sessions: Sessions
) -> None:
    incident, investigation = investigate(variant="llm_no_rag")
    tools, _ = with_model(tools, QUESTION, ANSWER, ADVICE)
    assert await worker.run_once(tools)

    url = f"/api/v1/incidents/{incident}"
    viewer, engineer = tokens[Role.VIEWER], tokens[Role.ENGINEER]
    report = client.get(f"{url}/report", headers=viewer).json()
    assert report["result"]["answered_by"] == "model"
    assert report["summary"] == "The cart service ran out of CPU."
    assert (report["affected_services"], report["symptoms"]) == (
        ["cartservice", "frontend"],
        ["frontend"],
    )
    (cause,) = report["result"]["root_causes"]
    assert (cause["supporting_evidence"], cause["contradicting_evidence"]) == (["E-02"], ["E-01"])
    evidence = {item["id"]: item for item in report["evidence"]}
    assert evidence["E-02"]["service"] == "cartservice"
    assert any(item["source"].startswith("detect_anomalies(") for item in evidence.values())
    times = [entry["at"] for entry in report["timeline"]]
    assert times == sorted(times) and times
    assert float(report["cost_usd"]) > 0
    assert (report["gaps"], report["review_status"]) == ([], "pending")

    async with sessions() as session:
        steps = list(await session.scalars(select(ApiCall.step).order_by(ApiCall.created_at)))
        call = (await session.scalars(select(AgentToolCall))).one()
    assert steps == ["root_cause", "root_cause", "advice"]
    assert (call.tool, call.evidence_ref in evidence) == ("detect_anomalies", True)

    # A person decides, once. Reading is not enough for that.
    (proposal,) = client.get(f"{url}/recommendations", headers=viewer).json()
    assert proposal["status"] == "pending" and proposal["risk"] and proposal["rollback"]
    decision = f"{url}/recommendations/{proposal['id']}/decision"
    assert client.post(decision, json={"approved": True}, headers=viewer).status_code == 403
    decided = client.post(decision, json={"approved": True}, headers=engineer).json()
    assert decided["status"] == "approved" and decided["decided_at"]
    assert client.post(decision, json={"approved": False}, headers=engineer).status_code == 409

    feedback = {"verdict": "incorrect", "corrected_service": "redis", "comment": "It was Redis."}
    assert client.post(f"{url}/feedback", json=feedback, headers=viewer).status_code == 403
    assert client.post(f"{url}/feedback", json=feedback, headers=engineer).status_code == 201
    unknown = feedback | {"corrected_service": "nobody"}
    assert client.post(f"{url}/feedback", json=unknown, headers=engineer).status_code == 404
    report = client.get(f"{url}/report", headers=viewer).json()
    assert (report["review_status"], report["corrected_service"]) == ("rejected", "redis")
    assert report["recommendations"][0]["status"] == "approved"

    events = read_events(client, investigation, viewer)
    assert events[-1]["status"] == "completed"
    assert [step["step"] for step in events[-1]["steps"]][-2:] == ["verify", "advice"]
    assert {step["status"] for step in events[-1]["steps"]} == {"completed"}
    assert sum(step["tool_calls"] for step in events[-1]["steps"]) == 1
    missing = f"/api/v1/investigations/{incident}/events"
    assert client.get(missing, headers=viewer).status_code == 404


async def test_next_worker_continues_without_paying_twice(
    client: TestClient,
    tokens: Headers,
    admin: AdminSettings,
    investigate: Queue,
    tools: Tools,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    incident, investigation = investigate(variant="llm_no_rag")
    tools, server = with_model(tools, QUESTION, ANSWER, ADVICE)

    def crash(*_: object) -> None:
        raise RuntimeError("the worker breaks while it checks the answer")

    monkeypatch.setattr(workflow, "check_answer", crash)
    assert await worker.run_once(tools)
    assert len(server.requests) == 2
    monkeypatch.setattr(workflow, "check_answer", check_answer)

    assert checkpoints(admin) > 0
    assert await worker.run_once(tools)
    assert len(server.requests) == 3  # only the advice was still missing
    assert checkpoints(admin) == 0

    viewer = tokens[Role.VIEWER]
    status = client.get(f"/api/v1/incidents/{incident}/status", headers=viewer).json()
    assert (status["status"], status["attempts"]) == ("completed", 2)
    steps = read_events(client, investigation, viewer)[-1]["steps"]
    second = [step["step"] for step in steps if step["attempt"] == 2]
    assert second == ["verify", "advice"]


def checkpoints(admin: AdminSettings) -> int:
    engine = create_engine(admin.owner_url)
    try:
        with engine.connect() as connection:
            count = connection.scalar(text("SELECT count(*) FROM checkpoints.checkpoints"))
    finally:
        engine.dispose()
    return int(count or 0)


async def test_missing_model_falls_back_to_statistics(
    client: TestClient, tokens: Headers, investigate: Queue, tools: Tools, sessions: Sessions
) -> None:
    incident, _ = investigate(variant="llm_no_rag")
    assert await worker.run_once(replace(tools, model=None))
    url = f"/api/v1/incidents/{incident}/report"
    report = client.get(url, headers=tokens[Role.VIEWER]).json()
    result = report["result"]
    assert (result["method"], result["answered_by"]) == ("llm_no_rag", "statistics")
    assert result["fallback_reason"] == "model_not_configured"
    assert result["root_causes"][0]["service"] == "cartservice"
    assert "cartservice" in report["summary"]
    async with sessions() as session:
        assert await session.scalar(select(func.count(ApiCall.id))) == 0


async def test_progress_shows_what_a_dead_worker_left(
    client: TestClient, tokens: Headers, admin: AdminSettings, investigate: Queue, tools: Tools
) -> None:
    _, investigation = investigate()
    assert await worker.run_once(tools)
    engine = create_engine(admin.owner_url)
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE agent_executions SET status = 'running', finished_at = NULL")
        )
    engine.dispose()
    steps = read_events(client, investigation, tokens[Role.VIEWER])[-1]["steps"]
    assert {step["status"] for step in steps} == {"interrupted"}


@dataclass
class Planted:
    """Stands for any class that somebody could name in a manipulated checkpoint."""

    value: int


async def test_checkpoints_can_only_contain_plain_data(settings: Settings) -> None:
    kind, content = JsonPlusSerializer(allowed_msgpack_modules=True).dumps_typed(Planted(1))
    async with open_checkpointer(settings.database_url) as checkpointer:
        loaded = checkpointer.serde.loads_typed((kind, content))
    assert not isinstance(loaded, Planted)
