"""The progress of an investigation, and the place where its checkpoints are stored."""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import URL, func, update

from rootcause.core.config import CHECKPOINT_SCHEMA
from rootcause.core.database import Sessions
from rootcause.investigation.models import AgentExecution, AgentToolCall, Investigation


class DatabaseRecorder:
    """Every method is its own short transaction, so readers see each step at once."""

    def __init__(self, sessions: Sessions, claim: Investigation) -> None:
        self._sessions = sessions
        self._claim = claim

    async def started(self, step: str) -> uuid.UUID:
        async with self._sessions.begin() as session:
            execution = AgentExecution(
                id=uuid.uuid4(),
                investigation_id=self._claim.id,
                step=step,
                attempt=self._claim.attempts,
            )
            session.add(execution)
            return execution.id

    async def finished(self, execution: uuid.UUID, error: str | None = None) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(AgentExecution)
                .where(AgentExecution.id == execution)
                .values(
                    status="failed" if error else "completed",
                    finished_at=func.now(),
                    error_code=error,
                )
            )

    async def tool_called(
        self, execution: uuid.UUID, tool: str, arguments: str, evidence: str | None
    ) -> None:
        async with self._sessions.begin() as session:
            session.add(
                AgentToolCall(
                    agent_execution_id=execution,
                    tool=tool[:100],
                    arguments=arguments[:2_000],
                    evidence_ref=evidence,
                )
            )


@asynccontextmanager
async def open_checkpointer(url: URL) -> AsyncIterator[AsyncPostgresSaver]:
    """The tables are created by `rootcause.manage migrate`; this role could not."""
    conninfo = url.set(drivername="postgresql").render_as_string(hide_password=False)
    options: dict[str, Any] = {
        "autocommit": True,
        "prepare_threshold": 0,
        "row_factory": dict_row,
        "options": f"-c search_path={CHECKPOINT_SCHEMA} -c statement_timeout=10000",
        "connect_timeout": 5,
    }
    async with AsyncConnectionPool(
        conninfo,
        connection_class=AsyncConnection[DictRow],
        kwargs=options,
        min_size=1,
        max_size=2,
        timeout=10,
        check=AsyncConnectionPool.check_connection,
        open=False,
    ) as pool:
        # By default, loading a checkpoint can import and run any Python function that it
        # names. An empty allowlist limits it to plain data, which is all we store.
        yield AsyncPostgresSaver(pool, serde=JsonPlusSerializer(allowed_msgpack_modules=None))
