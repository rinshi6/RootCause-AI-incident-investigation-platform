"""The real API and worker with demo data, for the browser tests of the dashboard.

Playwright starts it: `PYTHONPATH=backend uv run python -m tests.e2e.serve`. It uses the test
database, like the integration tests, and it has no OpenAI key. So nothing can cost money.
"""

import asyncio
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch

import psycopg
import uvicorn
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from rootcause.api.app import create_app
from rootcause.core.aio import run
from rootcause.core.config import AdminSettings, Settings
from rootcause.identity.models import Role
from rootcause.identity.service import new_user
from rootcause.investigation.recorder import DatabaseRecorder
from rootcause.manage import migrate
from rootcause.processing.build import build
from rootcause.worker import open_tools, run_once

from ..integration.conftest import DATABASE, PASSWORD
from ..unit.test_processing import raw_case

PORT = 8100
STEP_S = 0.6  # A real step takes milliseconds, too short to reload a page in between.


def prepare(directory: Path) -> Settings:
    server = AdminSettings().owner_url.set(drivername="postgresql")
    with psycopg.connect(server.render_as_string(hide_password=False), autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {DATABASE}")
    settings = AdminSettings(postgres_db=DATABASE)
    migrate(settings)

    engine = create_engine(settings.owner_url)
    with Session(engine) as session, session.begin():
        session.add_all(new_user(f"{role}@example.com", PASSWORD, role) for role in Role)
    engine.dispose()

    cases = [raw_case(f"RE1-OB/{name}") for name in ("adservice_cpu/1", "cartservice_mem/2")]
    for case in cases:  # whatever the label says, the visible fault is always this one
        case.frame.loc[case.frame["time"] >= case.onset, "cartservice_cpu"] += 100_000
    build("demo", "md5", cases, directory)
    return Settings(
        postgres_db=DATABASE, processed_dir=directory / "processed", openai_api_key=None
    )


class SlowRecorder(DatabaseRecorder):
    async def started(self, step: str) -> uuid.UUID:
        execution = await super().started(step)
        await asyncio.sleep(STEP_S)
        return execution


async def work(settings: Settings) -> None:
    async with open_tools(settings) as tools:
        while True:
            if not await run_once(tools):
                await asyncio.sleep(0.2)


async def serve(settings: Settings) -> None:
    config = uvicorn.Config(create_app(settings), host="127.0.0.1", port=PORT, access_log=False)
    async with asyncio.TaskGroup() as group:
        worker = group.create_task(work(settings))
        await uvicorn.Server(config).serve()
        worker.cancel()


if __name__ == "__main__":
    with (
        patch("rootcause.worker.DatabaseRecorder", SlowRecorder),
        tempfile.TemporaryDirectory(prefix="rootcause-e2e-") as directory,
    ):
        run(serve(prepare(Path(directory))))
