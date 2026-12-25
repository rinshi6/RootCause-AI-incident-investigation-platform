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
from rootcause.investigation import service as investigations
from rootcause.investigation.service import Variant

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


class IncidentPage(BaseModel):
    items: list[IncidentOut]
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


class AnomalyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    metric: str
    score: float = Field(description="Typical distance from the baseline, in usual spreads")
    baseline: float
    observed: float
    first_seen_at: datetime | None


class RootCauseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rank: int
    service: str
    score: float
    anomalies: list[AnomalyOut]


class RootCausesOut(BaseModel):
    investigation_id: uuid.UUID
    method: str
    abstained: bool
    abstain_reason: str | None
    onset_at: datetime | None
    root_causes: list[RootCauseOut]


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
) -> IncidentPage:
    """Newest first. Pass `next_cursor` back as `cursor` to get the next page."""
    async with database() as session:
        incidents, following = await service.list_incidents(
            session,
            limit,
            _decode(cursor) if cursor else None,
            status,
            severity,
            started_from,
            started_before,
        )
    return IncidentPage(
        items=[IncidentOut.model_validate(incident) for incident in incidents],
        next_cursor=_encode(following) if following else None,
    )


@router.get("/{incident_id}")
async def get_incident(incident_id: uuid.UUID, _: Viewer, database: Database) -> IncidentDetail:
    async with database() as session:
        incident = await service.get_incident(session, incident_id)
        services = await service.service_names(session, incident.project_id)
    return IncidentDetail(**IncidentOut.model_validate(incident).model_dump(), services=services)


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


@router.get("/{incident_id}/root-causes")
async def get_root_causes(incident_id: uuid.UUID, _: Viewer, database: Database) -> RootCausesOut:
    """Suspected services, strongest first, from the newest completed investigation."""
    async with database() as session:
        investigation, suspects = await investigations.root_causes(session, incident_id)
    summary = investigation.summary or {}
    return RootCausesOut(
        investigation_id=investigation.id,
        method=investigation.variant,
        abstained=summary["abstained"],
        abstain_reason=summary["abstain_reason"],
        onset_at=summary["onset_at"],
        root_causes=[RootCauseOut.model_validate(suspect) for suspect in suspects],
    )
