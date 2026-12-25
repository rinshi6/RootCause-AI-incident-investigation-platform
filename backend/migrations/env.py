"""Alembic entry point. `rootcause.manage` passes the engine in."""

from alembic import context
from sqlalchemy import Engine

from rootcause import models  # noqa: F401 - registers the application tables
from rootcause.core.database import Base
from rootcause.evaluation.models import Label  # noqa: F401 - registers the label table

engine: Engine = context.config.attributes["engine"]
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, include_schemas=True)
    with context.begin_transaction():
        context.run_migrations()
