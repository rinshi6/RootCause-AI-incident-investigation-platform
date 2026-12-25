"""Administration commands: `uv run python -m rootcause.manage --help`.

These use the database owner's password, which the API and the worker never load.
"""

import argparse
import getpass
import sys

import psycopg
from alembic import command
from alembic.config import Config
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql
from psycopg.rows import DictRow, dict_row
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rootcause import models  # noqa: F401 - registers all tables
from rootcause.core.config import (
    CHECKPOINT_SCHEMA,
    EVALUATION_ROLE,
    INFERENCE_ROLE,
    AdminSettings,
)
from rootcause.evaluation.labels import import_labels
from rootcause.identity.models import Role
from rootcause.identity.service import new_user

MIN_PASSWORD_LENGTH = 12


def alembic_config(engine: Engine) -> Config:
    config = Config(toml_file="pyproject.toml")
    config.attributes["engine"] = engine
    return config


def set_role_password(engine: Engine, role: str, password: SecretStr) -> None:
    """Allow a restricted role to log in. PostgreSQL takes no parameters here."""
    statement = sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
        sql.Identifier(role), sql.Literal(password.get_secret_value())
    )
    connection = engine.raw_connection()
    try:
        connection.cursor().execute(statement)
        connection.commit()
    finally:
        connection.close()


def create_checkpoint_tables(settings: AdminSettings) -> None:
    """LangGraph brings its own migrations. The worker's role may use the tables, not make them."""
    server = settings.owner_url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.Connection[DictRow].connect(
        server,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        options=f"-c search_path={CHECKPOINT_SCHEMA}",
    ) as connection:
        PostgresSaver(connection).setup()
        connection.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(
                sql.Identifier(CHECKPOINT_SCHEMA), sql.Identifier(INFERENCE_ROLE)
            )
        )


def migrate(settings: AdminSettings) -> None:
    """Bring the schema up to date and set the passwords of the restricted roles."""
    engine = create_engine(settings.owner_url)
    try:
        command.upgrade(alembic_config(engine), "head")
        create_checkpoint_tables(settings)
        set_role_password(engine, INFERENCE_ROLE, settings.postgres_inference_password)
        set_role_password(engine, EVALUATION_ROLE, settings.postgres_evaluation_password)
    finally:
        engine.dispose()


def _create_user(settings: AdminSettings, email: str, role: Role) -> str | None:
    password = getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"the password needs at least {MIN_PASSWORD_LENGTH} characters"
    if password != getpass.getpass("Repeat password: "):
        return "the passwords differ"
    try:
        with Session(create_engine(settings.owner_url)) as session, session.begin():
            session.add(new_user(email, password, role))
    except IntegrityError:
        return f"{email} already exists"
    print(f"created {role} {email}")
    return None


def _import_labels(settings: AdminSettings, dataset: str) -> str | None:
    path = settings.eval_dir / dataset / "labels.parquet"
    if not path.exists():
        return f"{path} is missing; build the dataset first"
    with create_engine(settings.evaluation_url).begin() as connection:
        print(f"{import_labels(connection, path)} labels stored")
    return None


def main() -> str | None:
    """Return an error message, which becomes exit code 1, or None for success."""
    parser = argparse.ArgumentParser(prog="python -m rootcause.manage")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create or update the database schema")
    user = commands.add_parser("create-user", help="add a user; asks for the password")
    user.add_argument("email")
    user.add_argument("--role", type=Role, choices=list(Role), default=Role.VIEWER)
    labels = commands.add_parser("import-labels", help="load labels into the eval schema")
    labels.add_argument("dataset")
    args = parser.parse_args()

    settings = AdminSettings()
    if args.command == "migrate":
        migrate(settings)
        print("database is up to date")
        return None
    if args.command == "create-user":
        return _create_user(settings, args.email, args.role)
    return _import_labels(settings, args.dataset)


if __name__ == "__main__":
    sys.exit(main())
