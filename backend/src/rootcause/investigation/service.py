"""Request investigations, and hand them to workers safely.

A worker holds an investigation through a lease. If the worker dies, the lease runs
out and another worker takes over. `attempts` rises with every claim, so it also
identifies the claim: a worker that lost its lease cannot write a late result.
"""

import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rootcause.core.errors import ConflictError, NotFoundError
from rootcause.incidents import service as incidents
from rootcause.investigation.models import Investigation

Variant = Literal["statistical"]  # the model variants arrive with Phase 7
MAX_ATTEMPTS = 3


async def request_investigation(
    session: AsyncSession,
    incident_id: uuid.UUID,
    user_id: uuid.UUID,
    variant: Variant,
    cost_limit_usd: Decimal,
    observed_until: datetime | None = None,
    idempotency_key: str | None = None,
) -> tuple[Investigation, bool]:
    """Return the investigation, and whether this call created it."""
    await incidents.get_incident(session, incident_id)
    file = await incidents.metrics_file(session, incident_id)
    until = observed_until or file.ends_at
    if not file.starts_at < until <= file.ends_at:
        raise ConflictError("observed_until is outside the recorded telemetry")

    created = await session.scalar(
        insert(Investigation)
        .values(
            incident_id=incident_id,
            requested_by=user_id,
            idempotency_key=idempotency_key,
            variant=variant,
            observed_until=until,
            cost_limit_usd=cost_limit_usd,
        )
        .on_conflict_do_nothing()
        .returning(Investigation)
    )
    if created is not None:
        return created, True

    # The database decided that this key was used before, even for requests in parallel.
    existing = (
        await session.scalars(
            select(Investigation).where(
                Investigation.requested_by == user_id,
                Investigation.idempotency_key == idempotency_key,
            )
        )
    ).one()
    same = (existing.incident_id, existing.variant, existing.observed_until) == (
        incident_id,
        variant,
        until,
    ) and existing.cost_limit_usd == cost_limit_usd
    if not same:
        raise ConflictError("this Idempotency-Key was used for a different request")
    return existing, False


async def latest_investigation(session: AsyncSession, incident_id: uuid.UUID) -> Investigation:
    await incidents.get_incident(session, incident_id)
    found = await session.scalar(
        select(Investigation)
        .where(Investigation.incident_id == incident_id)
        .order_by(Investigation.created_at.desc(), Investigation.id.desc())
        .limit(1)
    )
    if found is None:
        raise NotFoundError("this incident has not been investigated")
    return found


async def claim_next(session: AsyncSession, lease: timedelta) -> Investigation | None:
    """Take the oldest waiting or abandoned investigation."""
    abandoned = (Investigation.status == "running") & (Investigation.lease_until < func.now())
    await session.execute(
        update(Investigation)
        .where(abandoned, Investigation.attempts >= MAX_ATTEMPTS)
        .values(
            status="failed",
            lease_until=None,
            finished_at=func.now(),
            error_code="too_many_attempts",
        )
    )
    # SKIP LOCKED: workers that ask at the same time get different rows, without waiting.
    next_id = (
        select(Investigation.id)
        .where(or_(Investigation.status == "queued", abandoned))
        .order_by(Investigation.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    claimed: Investigation | None = await session.scalar(
        update(Investigation)
        .where(Investigation.id == next_id)
        .values(
            status="running",
            attempts=Investigation.attempts + 1,
            lease_until=func.now() + lease,
            started_at=func.coalesce(Investigation.started_at, func.now()),
        )
        .returning(Investigation)
    )
    return claimed


async def _update_claimed(session: AsyncSession, claim: Investigation, **values: Any) -> bool:
    """Change the row only while this claim is still the current one."""
    changed = await session.scalar(
        update(Investigation)
        .where(
            Investigation.id == claim.id,
            Investigation.status == "running",
            Investigation.attempts == claim.attempts,
        )
        .values(**values)
        .returning(Investigation.id)
        .execution_options(synchronize_session=False)
    )
    return changed is not None


async def extend_lease(session: AsyncSession, claim: Investigation, lease: timedelta) -> bool:
    return await _update_claimed(session, claim, lease_until=func.now() + lease)


async def complete(session: AsyncSession, claim: Investigation, summary: dict[str, Any]) -> bool:
    return await _update_claimed(
        session,
        claim,
        status="completed",
        lease_until=None,
        finished_at=func.now(),
        summary=summary,
    )


async def fail(session: AsyncSession, claim: Investigation, code: str, retry: bool) -> bool:
    """Give up, or put it back in the queue if attempts remain."""
    if retry and claim.attempts < MAX_ATTEMPTS:
        return await _update_claimed(session, claim, status="queued", lease_until=None)
    return await _update_claimed(
        session,
        claim,
        status="failed",
        lease_until=None,
        finished_at=func.now(),
        error_code=code,
    )
