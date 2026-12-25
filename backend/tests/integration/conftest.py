"""Integration tests use their own database and never touch the development one."""

from collections.abc import AsyncIterator, Callable, Iterator
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from rootcause.api.app import create_app
from rootcause.core.aio import new_event_loop
from rootcause.core.config import AdminSettings, Settings
from rootcause.core.database import Sessions, create_sessions
from rootcause.core.database import create_engine as create_async_engine
from rootcause.identity.models import Role
from rootcause.identity.service import create_token, new_user
from rootcause.manage import alembic_config, migrate
from rootcause.processing.build import build
from rootcause.worker import Tools, open_tools

from ..unit.test_processing import raw_case

DATABASE = "rootcause_test"
PASSWORD = "correct horse battery"


@pytest.fixture(scope="session")
def admin() -> Iterator[AdminSettings]:
    """A fresh database that has been migrated up, down and up again."""
    settings = AdminSettings()
    server = settings.owner_url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)")
        connection.execute(f"CREATE DATABASE {DATABASE}")

    settings = AdminSettings(postgres_db=DATABASE)
    migrate(settings)
    engine = create_engine(settings.owner_url)
    command.downgrade(alembic_config(engine), "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    engine.dispose()
    migrate(settings)
    yield settings


@pytest.fixture(scope="session")
def processed_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("data")
    names = ("adservice_cpu/1", "cartservice_mem/2", "currencyservice_loss/3")
    cases = [raw_case(f"RE1-OB/{name}") for name in names]
    for case in cases:  # whatever the label says, the visible fault is always this one
        case.frame.loc[case.frame["time"] >= case.onset, "cartservice_cpu"] += 100_000
    build("demo", "md5", cases, directory)
    return directory / "processed"


@pytest.fixture
def settings(admin: AdminSettings, processed_dir: Path) -> Settings:
    """Application settings, with every table emptied."""
    engine = create_engine(admin.owner_url)
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE users, projects, eval.labels CASCADE"))
    engine.dispose()
    return Settings(postgres_db=DATABASE, processed_dir=processed_dir)


@pytest.fixture
def tokens(admin: AdminSettings, settings: Settings) -> dict[Role, dict[str, str]]:
    """Request headers for one user per role."""
    engine = create_engine(admin.owner_url)
    users = {role: new_user(f"{role}@example.com", PASSWORD, role) for role in Role}
    with Session(engine, expire_on_commit=False) as session, session.begin():
        session.add_all(users.values())
    engine.dispose()
    secret = settings.auth_secret.get_secret_value()
    return {
        role: {"Authorization": f"Bearer {create_token(user.id, secret, timedelta(minutes=5))}"}
        for role, user in users.items()
    }


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    with TestClient(app, backend_options={"loop_factory": new_event_loop}) as client:
        yield client


@pytest.fixture
async def sessions(settings: Settings) -> AsyncIterator[Sessions]:
    engine = create_async_engine(settings.database_url)
    yield create_sessions(engine)
    await engine.dispose()


@pytest.fixture
async def tools(settings: Settings) -> AsyncIterator[Tools]:
    """What a worker needs. Its model client has a key that no server accepts."""
    async with open_tools(settings) as tools:
        yield tools


@pytest.fixture
def investigate(
    client: TestClient, tokens: dict[Role, dict[str, str]]
) -> Callable[..., tuple[str, str]]:
    """Queue an investigation of a newly imported incident; return both IDs."""

    def queue(**body: object) -> tuple[str, str]:
        client.post("/api/v1/datasets/import", json={"dataset": "demo"}, headers=tokens[Role.ADMIN])
        listed = client.get("/api/v1/incidents", headers=tokens[Role.VIEWER]).json()
        incident = listed["items"][0]["id"]
        response = client.post(
            f"/api/v1/incidents/{incident}/investigate", json=body, headers=tokens[Role.ENGINEER]
        )
        assert response.status_code == 202, response.text
        return incident, response.json()["id"]

    return queue
