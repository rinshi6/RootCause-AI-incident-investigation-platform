import asyncio
import base64
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query, Request, Response, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from rootcause.api.deps import AppSettings, Database, Engineer, Viewer, limit_rate
from rootcause.core.errors import DomainError, NotFoundError
from rootcause.identity.service import record_audit
from rootcause.incidents import service
from rootcause.incidents.service import Position, Severity, Status
from rootcause.incidents.telemetry import downsample, read_metrics
from rootcause.investigation import overview
from rootcause.investigation import service as investigations
from rootcause.investigation.findings import Variant

router = APIRouter(prefix="/incidents", tags=["incidents"])

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Metric = Literal["cpu", "mem", "workload", "latency"]


class IncidentCreate(BaseModel):
    project: Name
    title: Title
    severity: Severity | None = None
    started_at: AwareDatetime


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    severity: Severity | None
    severity_source: Literal["user", "derived"] | None
    status: Status
    started_at: datetime
    created_at: datetime


class IncidentDetail(IncidentOut):
    services: list[str]
    calls: list[tuple[str, str]] = Field(description="Who calls whom, as caller and callee")


class LatestInvestigation(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    variant: str
    status: Literal["queued", "running", "completed", "failed"]
    finished_at: datetime | None


class ListedIncident(IncidentOut):
    investigation: LatestInvestigation | None
    suspect: str | None = Field(description="First suspect of that investigation")


class IncidentPage(BaseModel):
    items: list[ListedIncident]
    next_cursor: str | None


class InvestigateRequest(BaseModel):
    variant: Variant = "statistical"
    max_cost_usd: Decimal = Field(default=Decimal("0.05"), ge=0, le=5, decimal_places=4)
    observed_until: AwareDatetime | None = Field(
        default=None, description="The simulated present. Later telemetry stays hidden."
    )


class InvestigationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    variant: str
    status: Literal["queued", "running", "completed", "failed"]
    attempts: int
    observed_until: datetime
    cost_usd: Decimal
    cost_limit_usd: Decimal
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_code: str | None
    summary: dict[str, Any] | None


class Series(BaseModel):
    service: str
    metric: str
    values: list[float | None]


class MetricsOut(BaseModel):
    times: list[datetime]
    series: list[Series]


def _encode(position: Position) -> str:
    started_at, incident_id = position
    return base64.urlsafe_b64encode(f"{started_at.isoformat()}|{incident_id}".encode()).decode()


def _decode(cursor: str) -> Position:
    try:
        started_at, _, incident_id = base64.urlsafe_b64decode(cursor).decode().partition("|")
        position = datetime.fromisoformat(started_at), uuid.UUID(incident_id)
    except ValueError as error:
        raise DomainError("the cursor is invalid") from error
    if position[0].tzinfo is None:
        raise DomainError("the cursor is invalid")
    return position


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_incident(body: IncidentCreate, user: Engineer, database: Database) -> IncidentOut:
    async with database.begin() as session:
        incident = await service.create_incident(
            session, body.project, body.title, body.severity, body.started_at
        )
        record_audit(session, user, "incident.create", "incident", incident.id)
        return IncidentOut.model_validate(incident)


@router.get("")
async def list_incidents(
    _: Viewer,
    database: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
    status: Status | None = None,
    severity: Severity | None = None,
    started_from: AwareDatetime | None = None,
    started_before: AwareDatetime | None = None,
    q: Annotated[str | None, Query(max_length=200, description="Part of the title")] = None,
    investigation: overview.Progress | None = None,
    service_name: Annotated[
        str | None, Query(alias="service", max_length=100, description="The first suspect")
    ] = None,
) -> IncidentPage:
    """Newest first. Pass `next_cursor` back as `cursor` to get the next page."""
    async with database() as session:
        entries, following = await overview.list_incidents(
            session,
            limit,
            _decode(cursor) if cursor else None,
            overview.Filters(
                text=q,
                status=status,
                severity=severity,
                investigation=investigation,
                service=service_name,
                started_from=started_from,
                started_before=started_before,
            ),
        )
    return IncidentPage(
        items=[
            ListedIncident(
                **IncidentOut.model_validate(entry.incident).model_dump(),
                investigation=LatestInvestigation.model_validate(entry.investigation)
                if entry.investigation
                else None,
                suspect=entry.suspect,
            )
            for entry in entries
        ],
        next_cursor=_encode(following) if following else None,
    )


@router.get("/{incident_id}")
async def get_incident(incident_id: uuid.UUID, _: Viewer, database: Database) -> IncidentDetail:
    async with database() as session:
        incident = await service.get_incident(session, incident_id)
        services = await service.service_names(session, incident.project_id)
        calls = await service.service_calls(session, incident.project_id)
    known = IncidentOut.model_validate(incident).model_dump()
    return IncidentDetail(**known, services=services, calls=calls)


@router.get("/{incident_id}/metrics")
async def get_metrics(
    incident_id: uuid.UUID,
    _: Viewer,
    settings: AppSettings,
    database: Database,
    service_name: Annotated[list[str] | None, Query(alias="service")] = None,
    metric: Annotated[list[Metric] | None, Query()] = None,
    until: AwareDatetime | None = None,
    points: Annotated[int, Query(ge=1, le=480)] = 120,
) -> MetricsOut:
    """Metric series, averaged down to at most `points` values each."""
    async with database() as session:
        incident = await service.get_incident(session, incident_id)
        known = await service.service_names(session, incident.project_id)
        file = await service.metrics_file(session, incident_id)
    if unknown := set(service_name or []) - set(known):
        raise NotFoundError(f"unknown service: {', '.join(sorted(unknown))}")

    frame = await asyncio.to_thread(
        read_metrics, settings.processed_dir, file, until or file.ends_at
    )
    wanted = [
        column
        for column in frame.columns
        if (service_name is None or column.partition("_")[0] in service_name)
        and (metric is None or column.partition("_")[2] in metric)
    ]
    reduced = downsample(frame[wanted], points)
    return MetricsOut(
        times=[datetime.fromtimestamp(second, UTC) for second in reduced.index],
        series=[
            Series(
                service=column.partition("_")[0],
                metric=column.partition("_")[2],
                # JSON has no NaN. A gap is reported as null.
                values=[None if value != value else value for value in reduced[column]],
            )
            for column in wanted
        ],
    )


@router.post("/{incident_id}/investigate", status_code=status.HTTP_202_ACCEPTED)
async def investigate(
    incident_id: uuid.UUID,
    body: InvestigateRequest,
    request: Request,
    response: Response,
    user: Engineer,
    database: Database,
    idempotency_key: Annotated[str | None, Header(min_length=1, max_length=200)] = None,
) -> InvestigationOut:
    """Queue an investigation. Repeating an `Idempotency-Key` returns the first one."""
    await limit_rate(request.app.state.redis, "investigate", str(user.id), limit=30)
    async with database.begin() as session:
        investigation, created = await investigations.request_investigation(
            session,
            incident_id,
            user.id,
            body.variant,
            body.max_cost_usd,
            body.observed_until,
            idempotency_key,
        )
        if created:
            record_audit(session, user, "investigation.request", "investigation", investigation.id)
        result = InvestigationOut.model_validate(investigation)
    response.headers["Location"] = f"/api/v1/incidents/{incident_id}/status"
    return result


@router.get("/{incident_id}/status")
async def get_status(incident_id: uuid.UUID, _: Viewer, database: Database) -> InvestigationOut:
    """The latest investigation of this incident."""
    async with database() as session:
        found = await investigations.latest_investigation(session, incident_id)
    return InvestigationOut.model_validate(found)
