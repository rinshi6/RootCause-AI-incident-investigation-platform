"""Past incidents in the database: who gets in, who can see them, and what they are used for."""

import asyncio
import sys
import uuid
from collections.abc import Callable, Iterator
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.exc import IntegrityError

from rootcause import manage, worker
from rootcause.core.config import AdminSettings, Settings
from rootcause.core.database import Sessions
from rootcause.evaluation.knowledge import past_incidents
from rootcause.evaluation.labels import import_labels
from rootcause.evaluation.retrieval import MemoryLibrary
from rootcause.evaluation.statistics import load_cases
from rootcause.identity.models import Role
from rootcause.incidents.models import Incident, Project
from rootcause.investigation.models import ApiCall
from rootcause.llm.client import ModelClient
from rootcause.retrieval.library import DatabaseLibrary
from rootcause.retrieval.models import DocumentChunk
from rootcause.retrieval.search import Question, search
from rootcause.worker import Tools

from ..fake_openai import FakeOpenAI, fake_vector
from .test_workflow import ADVICE, ANSWER

pytestmark = pytest.mark.integration
Headers = dict[Role, dict[str, str]]


@pytest.fixture
def evaluation(admin: AdminSettings, settings: Settings) -> Iterator[Engine]:
    engine = create_engine(admin.evaluation_url)
    yield engine
    engine.dispose()


@pytest.fixture
def server(
    client: TestClient,
    tokens: Headers,
    admin: AdminSettings,
    settings: Settings,
    evaluation: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> FakeOpenAI:
    """The dataset and its labels are imported. Embeddings come from a stand-in."""
    imported = client.post(
        "/api/v1/datasets/import", json={"dataset": "demo"}, headers=tokens[Role.ADMIN]
    )
    assert imported.status_code == 200
    directory = settings.processed_dir.parent / "eval"
    with evaluation.begin() as connection:
        import_labels(connection, directory / "demo" / "labels.parquet")
    monkeypatch.setenv("POSTGRES_DB", admin.postgres_db)
    monkeypatch.setenv("EVAL_DIR", str(directory))
    server = FakeOpenAI(ANSWER, ADVICE)
    monkeypatch.setattr(
        manage, "create_model_client", lambda _: ModelClient(server.api, "gpt-6-luna")
    )
    return server


def build_knowledge(monkeypatch: pytest.MonkeyPatch, *options: str) -> str | None:
    monkeypatch.setattr(sys, "argv", ["manage", "build-knowledge", "demo", *options])
    return manage.main()


INSERT = text(
    "INSERT INTO historical_incidents (project_id, opaque_case_id, split, root_cause_service, "
    "fault_type, origin, pattern) SELECT id, :case, :split, 'adservice', 'cpu', 'derived', '{}' "
    "FROM projects"
)


@pytest.mark.parametrize("real_split", ["validation", "test"])
def test_validation_and_test_cases_cannot_get_in(
    server: FakeOpenAI, evaluation: Engine, real_split: str
) -> None:
    with evaluation.begin() as connection:
        connection.execute(
            text("INSERT INTO eval.labels VALUES ('secret', :split, 'adservice', 'cpu', 1, 240)"),
            {"split": real_split},
        )
    # Honest about the split, lying about it, and a case that does not exist.
    for case, split, constraint in (
        ("secret", real_split, "ck_historical_incidents_split"),
        ("secret", "development", "fk_historical_incidents_opaque_case_id_split"),
        ("unknown", "development", "fk_historical_incidents_opaque_case_id_split"),
    ):
        with pytest.raises(IntegrityError, match=constraint), evaluation.begin() as connection:
            connection.execute(INSERT, {"case": case, "split": split})


def test_building_again_pays_only_for_new_texts(
    server: FakeOpenAI,
    evaluation: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert build_knowledge(monkeypatch) is None
    assert server.embedded == []
    assert "3 past incidents stored, 6 texts without an embedding" in capsys.readouterr().out
    assert build_knowledge(monkeypatch, "--pay") is None
    assert len(server.embedded) == 6
    with evaluation.begin() as connection:
        one = connection.scalar(select(DocumentChunk.id).limit(1))
        connection.execute(
            text("UPDATE document_chunks SET content = 'old text' WHERE id = :id"), {"id": one}
        )
    assert build_knowledge(monkeypatch, "--pay") is None
    assert len(server.embedded) == 7
    with evaluation.connect() as connection:
        assert connection.scalar(select(func.count(DocumentChunk.embedding))) == 6


async def test_database_search_agrees_with_the_one_in_memory(
    server: FakeOpenAI,
    settings: Settings,
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await asyncio.to_thread(build_knowledge, monkeypatch, "--pay")
    entries = past_incidents(load_cases(settings.processed_dir.parent, "demo"))
    entries.sort(key=lambda entry: entry.case_id)
    own = entries[0]
    async with sessions() as session:
        project_id = (await session.scalars(select(Project.id))).one()
    visible = [entry.incident for entry in entries[1:]]
    vectors = {t: fake_vector(t) for incident in visible for t in incident.sections.values()}

    async def embed(wanted: str) -> list[float]:
        return fake_vector(wanted)

    stored = DatabaseLibrary(sessions, project_id, own.case_id)
    assert await stored.incidents() == visible
    question = Question(visible[1].resolution, visible[1].pattern)
    for method in ("keyword", "vector", "hybrid"):
        found = await search(stored, question, method, embed)
        assert found == await search(MemoryLibrary(visible, vectors), question, method, embed)
        assert own.incident.id not in [incident.id for incident in found]

    # An incident that is not from a dataset sees all of them, another system sees none.
    assert len(await DatabaseLibrary(sessions, project_id, None).incidents()) == 3
    elsewhere = DatabaseLibrary(sessions, uuid.uuid4(), None)
    assert await elsewhere.incidents() == await elsewhere.nearest(fake_vector("cpu"), 5) == []


async def test_history_reaches_the_report(
    server: FakeOpenAI,
    client: TestClient,
    tokens: Headers,
    investigate: Callable[..., tuple[str, str]],
    tools: Tools,
    sessions: Sessions,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await asyncio.to_thread(build_knowledge, monkeypatch, "--pay")
    server.embedded.clear()
    incident, _ = investigate(variant="llm_hybrid_rag")
    assert await worker.run_once(replace(tools, model=ModelClient(server.api, "gpt-6-luna")))

    url, viewer = f"/api/v1/incidents/{incident}", tokens[Role.VIEWER]
    report = client.get(f"{url}/report", headers=viewer).json()
    assert (report["result"]["answered_by"], report["gaps"]) == ("model", [])
    history = [item for item in report["evidence"] if item["kind"] == "history"]
    assert len(history) == 2 and len(server.embedded) == 1  # the third one is this incident
    async with sessions() as session:
        steps = list(await session.scalars(select(ApiCall.step).order_by(ApiCall.created_at)))
        own = (await session.get_one(Incident, uuid.UUID(incident))).opaque_case_id
    assert steps == ["history", "root_cause", "advice"]

    similar = client.get(f"{url}/similar", headers=viewer).json()
    sources = {item["source"] for item in history}
    assert {f"historical_incident:{item['id']}" for item in similar} == sources
    assert similar[0]["origin"] == "derived" and str(own) not in str(similar)
    assert len(server.embedded) == 1  # looking is free
    assert client.get(f"{url}/similar").status_code == 401
