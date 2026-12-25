import asyncio
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from rootcause import worker
from rootcause.core.config import Settings
from rootcause.core.database import Sessions
from rootcause.identity.models import Role
from rootcause.investigation import service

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
from rootcause.core.database import create_engine, create_sessions

async def hang(*_):
    print("claimed", flush=True)
    await asyncio.sleep(60)

worker.investigate = hang
settings = get_settings()
sessions = create_sessions(create_engine(settings.database_url))
run(worker.run_once(sessions, settings.processed_dir, timedelta(seconds=2)))
"""


@pytest.fixture
def status(client: TestClient, tokens: Tokens) -> Callable[[str], dict[str, Any]]:
    def read(incident: str) -> dict[str, Any]:
        url = f"/api/v1/incidents/{incident}/status"
        body: dict[str, Any] = client.get(url, headers=tokens[Role.VIEWER]).json()
        return body

    return read


async def test_investigation_completes(
    investigate: Queue, sessions: Sessions, settings: Settings, status: Callable[[str], Any]
) -> None:
    incident, _ = investigate()
    assert await worker.run_once(sessions, settings.processed_dir)
    result = status(incident)
    assert (result["status"], result["attempts"]) == ("completed", 1)
    assert result["summary"]["telemetry"]["seconds"] == 480
    assert not await worker.run_once(sessions, settings.processed_dir)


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
    investigate: Queue, sessions: Sessions, settings: Settings, status: Callable[[str], Any]
) -> None:
    incident, _ = investigate()
    process = await asyncio.to_thread(start_hanging_worker, settings.postgres_db)
    try:
        # While the worker lives, it keeps the lease and nobody else gets the work.
        await asyncio.sleep(3)
        assert not await worker.run_once(sessions, settings.processed_dir)
    finally:
        process.kill()
        process.wait()

    assert status(incident)["status"] == "running"
    await asyncio.sleep(2.5)  # longer than the lease
    assert await worker.run_once(sessions, settings.processed_dir)
    result = status(incident)
    assert (result["status"], result["attempts"]) == ("completed", 2)


async def test_worker_without_lease_cannot_save(investigate: Queue, sessions: Sessions) -> None:
    investigate()
    async with sessions.begin() as session:
        old = await service.claim_next(session, timedelta(seconds=-1))
    async with sessions.begin() as session:
        new = await service.claim_next(session, SHORT)
    assert old is not None and new is not None and old.id == new.id
    async with sessions.begin() as session:
        assert not await service.complete(session, old, {"from": "old"})
        assert await service.complete(session, new, {"from": "new"})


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
    sessions: Sessions,
    status: Callable[[str], Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(*_: object) -> dict[str, Any]:
        raise RuntimeError("boom")

    monkeypatch.setattr(worker, "investigate", broken)
    incident, _ = investigate()
    for expected in ("queued", "queued", "failed"):
        assert await worker.run_once(sessions, Path())
        assert status(incident)["status"] == expected
    assert status(incident)["error_code"] == "internal_error"


async def test_changed_telemetry_is_refused(
    investigate: Queue,
    sessions: Sessions,
    settings: Settings,
    status: Callable[[str], Any],
    tmp_path: Path,
) -> None:
    incident, _ = investigate()
    (tmp_path / "demo").mkdir()
    for file in (settings.processed_dir / "demo").glob("*.parquet"):
        (tmp_path / "demo" / file.name).write_bytes(file.read_bytes() + b"x")
    assert await worker.run_once(sessions, tmp_path)
    result = status(incident)
    assert (result["status"], result["error_code"]) == ("failed", "telemetry_unavailable")
