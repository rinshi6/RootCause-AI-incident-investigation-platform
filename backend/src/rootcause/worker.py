"""Run queued investigations: `uv run python -m rootcause.worker`.

There is no shutdown procedure. Stopping the process at any point is safe, because the
lease of an unfinished investigation runs out and another worker continues it.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

import psycopg
import structlog
from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy.exc import SQLAlchemyError

from rootcause import models  # noqa: F401 - registers all tables
from rootcause.core.aio import run
from rootcause.core.config import Settings, get_settings
from rootcause.core.database import Sessions, create_engine, create_sessions
from rootcause.core.errors import DomainError
from rootcause.core.logging import configure_logging
from rootcause.incidents import service as incidents
from rootcause.incidents.telemetry import read_metrics
from rootcause.investigation import service
from rootcause.investigation.findings import Result, Variant
from rootcause.investigation.ledger import InvestigationLedger
from rootcause.investigation.models import Investigation
from rootcause.investigation.recorder import DatabaseRecorder, open_checkpointer
from rootcause.investigation.tools import Case
from rootcause.investigation.workflow import Context, Workflow, build_workflow, run_workflow
from rootcause.llm.client import ModelClient, create_model_client
from rootcause.llm.errors import ModelNotConfiguredError
from rootcause.retrieval.library import DatabaseLibrary

log = structlog.get_logger()
LEASE = timedelta(seconds=60)
POLL_S = 1.0
Findings = tuple[Result, dict[str, Any]]


@dataclass(frozen=True)
class Tools:
    """What a worker keeps between investigations."""

    sessions: Sessions
    processed_dir: Path
    workflow: Workflow
    model: ModelClient | None


@asynccontextmanager
async def open_tools(settings: Settings) -> AsyncIterator[Tools]:
    try:
        model = create_model_client(settings)
    except ModelNotConfiguredError as error:
        # Statistical investigations work without it, and the others fall back to them.
        log.warning("model_not_configured", reason=str(error))
        model = None
    engine = create_engine(settings.database_url)
    try:
        async with open_checkpointer(settings.database_url) as checkpointer:
            yield Tools(
                create_sessions(engine),
                settings.processed_dir,
                build_workflow(checkpointer),
                model,
            )
    finally:
        await engine.dispose()


async def investigate(tools: Tools, claim: Investigation) -> Findings:
    """Analyze the telemetry that is visible at the simulated present."""
    async with tools.sessions() as session:
        incident = await incidents.get_incident(session, claim.incident_id)
        file = await incidents.metrics_file(session, incident.id)
        services = await incidents.service_names(session, incident.project_id)
        calls = await incidents.service_calls(session, incident.project_id)
    frame = await asyncio.to_thread(read_metrics, tools.processed_dir, file, claim.observed_until)
    context = Context(
        case=Case(incident.title, frame, tuple(services), tuple(calls)),
        variant=cast(Variant, claim.variant),  # the API accepts nothing else
        model=tools.model,
        ledger=InvestigationLedger(tools.sessions, claim),
        recorder=DatabaseRecorder(tools.sessions, claim),
        library=DatabaseLibrary(tools.sessions, incident.project_id, incident.opaque_case_id),
    )
    result = await run_workflow(tools.workflow, context, thread=str(claim.id))
    telemetry = {
        "seconds": len(frame),
        "metrics": len(frame.columns),
        "missing_share": round(float(frame.isna().to_numpy().mean()), 4),
    }
    return result, telemetry


async def _keep_lease(sessions: Sessions, claim: Investigation, lease: timedelta) -> None:
    """Return only when the lease is lost."""
    while True:
        await asyncio.sleep(lease.total_seconds() / 3)
        try:
            async with sessions.begin() as session:
                if not await service.extend_lease(session, claim, lease):
                    return
        except SQLAlchemyError as error:
            # Two more tries fit into the lease.
            log.warning("lease_not_extended", error_type=type(error).__name__)


async def run_once(tools: Tools, lease: timedelta = LEASE) -> bool:
    """Process one investigation. Return False if none was waiting."""
    sessions = tools.sessions
    async with sessions.begin() as session:
        claim = await service.claim_next(session, lease)
    if claim is None:
        return False

    with structlog.contextvars.bound_contextvars(
        investigation_id=str(claim.id), attempt=claim.attempts
    ):
        log.info("investigation_started")
        work = asyncio.create_task(investigate(tools, claim))
        keeper = asyncio.create_task(_keep_lease(sessions, claim, lease))
        try:
            await asyncio.wait({work, keeper}, return_when=asyncio.FIRST_COMPLETED)
            if not work.done():
                log.warning("lease_lost")
                return True
            await _save(tools, claim, work)
        finally:
            for task in (work, keeper):
                task.cancel()
    return True


async def _save(tools: Tools, claim: Investigation, work: asyncio.Task[Findings]) -> None:
    error = work.exception()
    async with tools.sessions.begin() as session:
        if error is None:
            saved = await service.complete(session, claim, *work.result())
        elif isinstance(error, DomainError):
            # Bad data stays bad, so trying again would not help.
            saved = await service.fail(session, claim, error.code, retry=False)
        else:
            saved = await service.fail(session, claim, "internal_error", retry=True)
    if error is None:
        log.info("investigation_finished", saved=saved)
        if saved:
            await _forget_checkpoints(tools, claim)
    else:
        log.error("investigation_error", saved=saved, exc_info=error)


async def _forget_checkpoints(tools: Tools, claim: Investigation) -> None:
    """The result is saved, so the way there is no longer needed."""
    checkpointer = tools.workflow.checkpointer
    if isinstance(checkpointer, BaseCheckpointSaver):
        await checkpointer.adelete_thread(str(claim.id))


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    async with open_tools(settings) as tools:
        log.info("worker_started")
        while True:
            try:
                busy = await run_once(tools)
            except (SQLAlchemyError, psycopg.Error) as error:
                log.error("database_unavailable", error_type=type(error).__name__)
                busy = False
            if not busy:
                await asyncio.sleep(POLL_S)


if __name__ == "__main__":
    try:
        run(main())
    except KeyboardInterrupt:
        pass
