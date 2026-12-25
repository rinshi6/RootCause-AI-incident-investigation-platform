import sys

import pytest
from alembic import command
from sqlalchemy import URL, create_engine, text
from sqlalchemy.exc import ProgrammingError

from rootcause.core.config import AdminSettings, Settings
from rootcause.evaluation.labels import import_labels
from rootcause.manage import alembic_config, main

pytestmark = pytest.mark.integration


def run(url: URL, statement: str) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text(statement))
    finally:
        engine.dispose()


def test_migrations_match_the_models(admin: AdminSettings) -> None:
    engine = create_engine(admin.owner_url)
    command.check(alembic_config(engine))
    engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM eval.labels",
        "SET ROLE app_evaluation",
        "UPDATE audit_logs SET action = 'x'",
        "DELETE FROM audit_logs",
        "UPDATE users SET role = 'admin'",
        "CREATE TABLE extra (id int)",
        "CREATE TABLE checkpoints.extra (id int)",
        "UPDATE recommendations SET action = 'x'",
        "UPDATE investigation_evidence SET summary = 'x'",
        "DELETE FROM human_feedback",
        "DELETE FROM historical_incidents",
        "UPDATE document_chunks SET content = 'x'",
    ],
)
def test_inference_role_is_denied(settings: Settings, statement: str) -> None:
    with pytest.raises(ProgrammingError, match="permission denied"):
        run(settings.database_url, statement)


def test_evaluation_role_cannot_read_password_hashes(admin: AdminSettings) -> None:
    run(admin.evaluation_url, "SELECT * FROM eval.labels")
    with pytest.raises(ProgrammingError, match="permission denied"):
        run(admin.evaluation_url, "SELECT * FROM users")


def test_commands_report_success_and_failure(
    admin: AdminSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POSTGRES_DB", admin.postgres_db)
    monkeypatch.setattr(sys, "argv", ["manage", "migrate"])
    assert main() is None  # anything else, even "", would exit with code 1
    monkeypatch.setattr(sys, "argv", ["manage", "import-labels", "missing"])
    assert "is missing" in str(main())


def test_labels_can_be_imported_twice(admin: AdminSettings, settings: Settings) -> None:
    path = settings.processed_dir.parent / "eval" / "demo" / "labels.parquet"
    engine = create_engine(admin.evaluation_url)
    with engine.begin() as connection:
        assert import_labels(connection, path) == import_labels(connection, path) == 3
        assert connection.scalar(text("SELECT count(*) FROM eval.labels")) == 3
    engine.dispose()
