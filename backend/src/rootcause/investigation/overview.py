"""Incidents together with their newest investigation, and totals for the dashboard."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Date, cast, func, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from rootcause.incidents.models import Incident, Service
from rootcause.incidents.service import Position, Severity, Status
from rootcause.investigation.models import HumanFeedback, Investigation, RootCausePrediction

Progress = Literal["none", "queued", "running", "completed", "failed"]
TREND_DAYS = 14


@dataclass(frozen=True)
class Filters:
    text: str | None = None  # part of the title
    status: Status | None = None
    severity: Severity | None = None
    investigation: Progress | None = None
    service: str | None = None  # the one that is suspected most
    started_from: datetime | None = None
    started_before: datetime | None = None


@dataclass(frozen=True)
class Entry:
    incident: Incident
    investigation: Investigation | None
    suspect: str | None


# The newest investigation of each incident. LATERAL lets the subquery look at the outer row.
_newest = (
    select(Investigation)
    .where(Investigation.incident_id == Incident.id)
    .order_by(Investigation.created_at.desc(), Investigation.id.desc())
    .limit(1)
    .lateral()
)
_Newest = aliased(Investigation, _newest)
_suspect = (
    select(Service.name)
    .join(RootCausePrediction, RootCausePrediction.service_id == Service.id)
    .where(RootCausePrediction.investigation_id == _Newest.id, RootCausePrediction.rank == 1)
    .correlate(_newest)
    .scalar_subquery()
)


async def list_incidents(
    session: AsyncSession, limit: int, after: Position | None, filters: Filters
) -> tuple[list[Entry], Position | None]:
    """One page, newest first, and the position where the next page starts."""
    query: Any = (
        select(Incident, _Newest, _suspect)
        .outerjoin(_newest, _newest.c.incident_id == Incident.id)
        .order_by(Incident.started_at.desc(), Incident.id.desc())
    )
    if after:
        query = query.where(tuple_(Incident.started_at, Incident.id) < after)
    if filters.text:
        query = query.where(Incident.title.icontains(filters.text, autoescape=True))
    if filters.status:
        query = query.where(Incident.status == filters.status)
    if filters.severity:
        query = query.where(Incident.severity == filters.severity)
    if filters.investigation == "none":
        query = query.where(_Newest.id.is_(None))
    elif filters.investigation:
        query = query.where(_Newest.status == filters.investigation)
    if filters.service:
        query = query.where(_suspect == filters.service)
    if filters.started_from:
        query = query.where(Incident.started_at >= filters.started_from)
    if filters.started_before:
        query = query.where(Incident.started_at < filters.started_before)
    # One extra row tells us whether another page exists.
    rows = [Entry(*row) for row in await session.execute(query.limit(limit + 1))]
    page = rows[:limit]
    if len(rows) <= limit:
        return page, None
    return page, (page[-1].incident.started_at, page[-1].incident.id)


@dataclass(frozen=True)
class Day:
    day: date
    investigations: int
    cost_usd: Decimal


@dataclass(frozen=True)
class Totals:
    incidents: dict[str, int]  # by status
    investigations: dict[str, int]  # by status
    median_seconds: float | None
    p95_seconds: float | None
    cost_usd: Decimal
    verdicts: dict[str, int]  # the newest judgement of each investigation
    suspects: dict[str, int]  # how many incidents point to each service first
    days: list[Day]


async def get_totals(session: AsyncSession) -> Totals:
    async def counts(query: Any) -> dict[str, int]:
        return {name: count for name, count in await session.execute(query)}

    seconds = func.extract("epoch", Investigation.finished_at - Investigation.started_at)
    median, p95 = (
        await session.execute(
            select(
                func.percentile_cont(0.5).within_group(seconds),
                func.percentile_cont(0.95).within_group(seconds),
            ).where(Investigation.status == "completed")
        )
    ).one()
    newest_verdict = (
        select(HumanFeedback.verdict)
        .ext(distinct_on(HumanFeedback.investigation_id))
        .order_by(
            HumanFeedback.investigation_id,
            HumanFeedback.created_at.desc(),
            HumanFeedback.id.desc(),
        )
        .subquery()
    )
    suspect = (
        select(_suspect.label("name"))
        .select_from(Incident)
        .join(_newest, _newest.c.incident_id == Incident.id)
        .subquery()
    )
    day = cast(Investigation.created_at, Date)
    days = await session.execute(
        select(day, func.count(), func.sum(Investigation.cost_usd))
        .where(day > func.current_date() - TREND_DAYS)
        .group_by(day)
        .order_by(day)
    )
    return Totals(
        incidents=await counts(select(Incident.status, func.count()).group_by(Incident.status)),
        investigations=await counts(
            select(Investigation.status, func.count()).group_by(Investigation.status)
        ),
        median_seconds=None if median is None else float(median),
        p95_seconds=None if p95 is None else float(p95),
        cost_usd=await session.scalar(select(func.sum(Investigation.cost_usd))) or Decimal(0),
        verdicts=await counts(
            select(newest_verdict.c.verdict, func.count()).group_by(newest_verdict.c.verdict)
        ),
        suspects=await counts(
            select(suspect.c.name, func.count())
            .where(suspect.c.name.is_not(None))
            .group_by(suspect.c.name)
            .order_by(func.count().desc(), suspect.c.name)
        ),
        days=[Day(*row) for row in days],
    )
