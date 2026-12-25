"""Run queued investigations: `uv run python -m rootcause.worker`.

There is no shutdown procedure. Stopping the process at any point is safe, because the
lease of an unfinished investigation runs out and another worker repeats it.
"""

import asyncio
from datetime import timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy.exc import SQLAlchemyError

from rootcause import models  # noqa: F401 - registers all tables
from rootcause.anomaly.analysis import Analysis, analyze
from rootcause.core.aio import run
from rootcause.core.config import get_settings
from rootcause.core.database import Sessions, create_engine, create_sessions
from rootcause.core.errors import DomainError
from rootcause.core.logging import configure_logging
from rootcause.incidents.service import metrics_file
from rootcause.incidents.telemetry import read_metrics
from rootcause.investigation import service
from rootcause.investigation.models import Investigation

log = structlog.get_logger()
LEASE = timedelta(seconds=60)
POLL_S = 1.0
Findings = tuple[Analysis, dict[str, Any]]


async def investigate(sessions: Sessions, processed_dir: Path, claim: Investigation) -> Findings:
    """Analyze the telemetry that is visible at the simulated present."""
    async with sessions() as session:
        file = await metrics_file(session, claim.incident_id)

    def work() -> Findings:
        frame = read_metrics(processed_dir, file, claim.observed_until)
        telemetry = {
            "seconds": len(frame),
            "metrics": len(frame.columns),
            "missing_share": round(float(frame.isna().to_numpy().mean()), 4),
        }
        return analyze(frame), telemetry

    return await asyncio.to_thread(work)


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


async def run_once(sessions: Sessions, processed_dir: Path, lease: timedelta = LEASE) -> bool:
    """Process one investigation. Return False if none was waiting."""
    async with sessions.begin() as session:
        claim = await service.claim_next(session, lease)
    if claim is None:
        return False

    with structlog.contextvars.bound_contextvars(
        investigation_id=str(claim.id), attempt=claim.attempts
    ):
        log.info("investigation_started")
        work = asyncio.create_task(investigate(sessions, processed_dir, claim))
        keeper = asyncio.create_task(_keep_lease(sessions, claim, lease))
        try:
            await asyncio.wait({work, keeper}, return_when=asyncio.FIRST_COMPLETED)
            if not work.done():
                log.warning("lease_lost")
                return True
            await _save(sessions, claim, work)
        finally:
            for task in (work, keeper):
                task.cancel()
    return True


async def _save(sessions: Sessions, claim: Investigation, work: asyncio.Task[Findings]) -> None:
    error = work.exception()
    async with sessions.begin() as session:
        if error is None:
            saved = await service.complete(session, claim, *work.result())
        elif isinstance(error, DomainError):
            # Bad data stays bad, so trying again would not help.
            saved = await service.fail(session, claim, error.code, retry=False)
        else:
            saved = await service.fail(session, claim, "internal_error", retry=True)
    if error is None:
        log.info("investigation_finished", saved=saved)
    else:
        log.error("investigation_error", saved=saved, exc_info=error)


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings.database_url)
    sessions = create_sessions(engine)
    log.info("worker_started")
    try:
        while True:
            try:
                busy = await run_once(sessions, settings.processed_dir)
            except SQLAlchemyError as error:
                log.error("database_unavailable", error_type=type(error).__name__)
                busy = False
            if not busy:
                await asyncio.sleep(POLL_S)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        run(main())
    except KeyboardInterrupt:
        pass
