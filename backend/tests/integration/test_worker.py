import asyncio
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from rootcause import worker
from rootcause.anomaly.analysis import Anomaly
from rootcause.core.config import Settings
from rootcause.core.database import Sessions
from rootcause.identity.models import Role
from rootcause.investigation import reports, service
from rootcause.investigation.findings import Evidence, Result, Suspect
from rootcause.processing.canonical import SYNTHETIC_START
from rootcause.worker import Tools

pytestmark = pytest.mark.integration
Queue = Callable[[], tuple[str, str]]
Tokens = dict[Role, dict[str, str]]
SHORT = timedelta(seconds=1)

# Claims work with the real code, reports it, then hangs until it is killed.
HANGING_WORKER = """
import asyncio
from datetime import timedelta
from rootcause import worker
from rootcause.core.aio import run
from rootcause.core.config import get_settings

async def hang(*_):
    print("claimed", flush=True)
    await asyncio.sleep(60)

async def main():
    async with worker.open_tools(get_settings()) as tools:
        await worker.run_once(tools, timedelta(seconds=2))

worker.investigate = hang
run(main())
"""


@pytest.fixture
def status(client: TestClient, tokens: Tokens) -> Callable[[str], dict[str, Any]]:
    def read(incident: str) -> dict[str, Any]:
        url = f"/api/v1/incidents/{incident}/status"
        body: dict[str, Any] = client.get(url, headers=tokens[Role.VIEWER]).json()
        return body

    return read


async def test_investigation_completes(
    investigate: Queue, tools: Tools, status: Callable[[str], Any]
) -> None:
    incident, _ = investigate()
    assert await worker.run_once(tools)
    result = status(incident)
    assert (result["status"], result["attempts"]) == ("completed", 1)
    assert result["summary"]["telemetry"]["seconds"] == 480
    assert result["summary"]["abstained"] is False
    assert not await worker.run_once(tools)


async def test_root_causes_come_with_evidence(
    client: TestClient,
    tokens: Tokens,
    investigate: Queue,
    tools: Tools,
    settings: Settings,
) -> None:
    incident, investigation = investigate()
    url = f"/api/v1/incidents/{incident}/root-causes"
    assert client.get(url, headers=tokens[Role.VIEWER]).status_code == 404

    assert await worker.run_once(tools)
    body = client.get(url, headers=tokens[Role.VIEWER]).json()
    assert (body["investigation_id"], body["abstained"]) == (investigation, False)
    first = body["root_causes"][0]
    assert (first["rank"], first["service"]) == (1, "cartservice")
    evidence = first["anomalies"][0]
    assert evidence["metric"] == "cpu"
    assert evidence["observed"] - evidence["baseline"] > 90_000
    assert evidence["first_seen_at"] == body["onset_at"]

    labels = pd.read_parquet(settings.processed_dir.parent / "eval" / "demo" / "labels.parquet")
    onset = int(datetime.fromisoformat(body["onset_at"]).timestamp())
    assert onset - SYNTHETIC_START in set(labels["onset_offset_s"])


async def test_too_little_data_means_no_answer(
    client: TestClient,
    tokens: Tokens,
    investigate: Queue,
    tools: Tools,
) -> None:
    incident, _ = investigate()
    assert await worker.run_once(tools)
    early = datetime.fromtimestamp(SYNTHETIC_START + 100, UTC).isoformat()
    response = client.post(
        f"/api/v1/incidents/{incident}/investigate",
        json={"observed_until": early},
        headers=tokens[Role.ENGINEER],
    )
    assert response.status_code == 202, response.text
    assert await worker.run_once(tools)
    url = f"/api/v1/incidents/{incident}/root-causes"
    body = client.get(url, headers=tokens[Role.VIEWER]).json()
    assert (body["abstained"], body["abstain_reason"]) == (True, "not_enough_data")
    assert (body["onset_at"], body["root_causes"]) == (None, [])


def start_hanging_worker(database: str) -> subprocess.Popen[bytes]:
    """Return once the worker has claimed an investigation."""
    process = subprocess.Popen(  # noqa: S603 - fixed command
        [sys.executable, "-c", HANGING_WORKER],
        stdout=subprocess.PIPE,
        env=os.environ | {"POSTGRES_DB": database},
    )
    assert process.stdout is not None
    assert any(line.strip() == b"claimed" for line in process.stdout)
    return process


async def test_work_of_a_killed_worker_is_resumed(
    investigate: Queue, tools: Tools, settings: Settings, status: Callable[[str], Any]
) -> None:
    incident, _ = investigate()
    process = await asyncio.to_thread(start_hanging_worker, settings.postgres_db)
    try:
        # While the worker lives, it keeps the lease and nobody else gets the work.
        await asyncio.sleep(3)
        assert not await worker.run_once(tools)
    finally:
        process.kill()
        process.wait()

    assert status(incident)["status"] == "running"
    await asyncio.sleep(2.5)  # longer than the lease
    assert await worker.run_once(tools)
    result = status(incident)
    assert (result["status"], result["attempts"]) == ("completed", 2)


def finding(service: str) -> Result:
    text = f"{service} cpu changed"
    return Result(
        onset=SYNTHETIC_START,
        abstained=False,
        answered_by="statistics",
        suspects=[Suspect(service=service, score=20.0, reasoning=text, supporting=["E-01"])],
        evidence=[
            Evidence(
                id="E-01", kind="metric", service=service, summary=text, values={}, source="test"
            )
        ],
        anomalies=[Anomaly(service, "cpu", 20.0, 1.0, 5.0, SYNTHETIC_START)],
    )


async def test_worker_without_lease_cannot_save(investigate: Queue, sessions: Sessions) -> None:
    investigate()
    async with sessions.begin() as session:
        old = await service.claim_next(session, timedelta(seconds=-1))
    async with sessions.begin() as session:
        new = await service.claim_next(session, SHORT)
    assert old is not None and new is not None and old.id == new.id
    async with sessions.begin() as session:
        assert not await service.complete(session, old, finding("adservice"), {})
        assert await service.complete(session, new, finding("cartservice"), {})
    async with sessions() as session:
        report = await reports.get_report(session, new.incident_id)
    assert [cause.service for cause in report.root_causes] == ["cartservice"]


async def test_parallel_workers_get_different_work(investigate: Queue, sessions: Sessions) -> None:
    expected = {investigate()[1], investigate()[1]}
    async with sessions.begin() as one, sessions.begin() as two:
        first = await service.claim_next(one, SHORT)
        second = await service.claim_next(two, SHORT)
    assert first is not None and second is not None
    assert {str(first.id), str(second.id)} == expected


async def test_repeated_crashes_end_in_failure(
    investigate: Queue, sessions: Sessions, status: Callable[[str], Any]
) -> None:
    incident, _ = investigate()
    for _ in range(service.MAX_ATTEMPTS):
        async with sessions.begin() as session:
            assert await service.claim_next(session, timedelta(seconds=-1)) is not None
    async with sessions.begin() as session:
        assert await service.claim_next(session, SHORT) is None
    assert status(incident)["error_code"] == "too_many_attempts"


async def test_unexpected_error_is_retried_then_reported(
    investigate: Queue,
    tools: Tools,
    status: Callable[[str], Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(*_: object) -> worker.Findings:
        raise RuntimeError("boom")

    monkeypatch.setattr(worker, "investigate", broken)
    incident, _ = investigate()
    for expected in ("queued", "queued", "failed"):
        assert await worker.run_once(tools)
        assert status(incident)["status"] == expected
    assert status(incident)["error_code"] == "internal_error"


async def test_changed_telemetry_is_refused(
    investigate: Queue,
    tools: Tools,
    settings: Settings,
    status: Callable[[str], Any],
    tmp_path: Path,
) -> None:
    incident, _ = investigate()
    (tmp_path / "demo").mkdir()
    for file in (settings.processed_dir / "demo").glob("*.parquet"):
        (tmp_path / "demo" / file.name).write_bytes(file.read_bytes() + b"x")
    assert await worker.run_once(replace(tools, processed_dir=tmp_path))
    result = status(incident)
    assert (result["status"], result["error_code"]) == ("failed", "telemetry_unavailable")
