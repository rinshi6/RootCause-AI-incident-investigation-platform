"""The interface of this module. Other modules use it and not the tables."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from rootcause.core.errors import ConflictError, NotFoundError
from rootcause.incidents.models import (
    Incident,
    Project,
    Service,
    ServiceDependency,
    TelemetryFile,
)
from rootcause.incidents.topology import known_calls

Severity = Literal["critical", "high", "medium", "low"]
Status = Literal["open", "resolved"]
Position = tuple[datetime, uuid.UUID]


class _ManifestCase(BaseModel):
    case_id: str
    sha256: str


class _Manifest(BaseModel):
    dataset: str
    start_time: int
    window_s: int
    columns: list[str]
    cases: list[_ManifestCase]


class DatasetInfo(BaseModel):
    name: str
    cases: int
    imported: int


class ImportResult(BaseModel):
    dataset: str
    created: int
    existing: int


def _read_manifest(processed_dir: Path, dataset: str) -> _Manifest:
    try:
        text = (processed_dir / dataset / "manifest.json").read_text("utf-8")
        return _Manifest.model_validate_json(text)
    except FileNotFoundError as error:
        raise NotFoundError(f"dataset {dataset} has not been built") from error
    except (ValidationError, json.JSONDecodeError) as error:
        raise ConflictError(f"the manifest of dataset {dataset} is invalid") from error


def _read_manifests(processed_dir: Path) -> dict[str, _Manifest]:
    names = sorted(path.parent.name for path in processed_dir.glob("*/manifest.json"))
    return {name: _read_manifest(processed_dir, name) for name in names}


async def list_datasets(session: AsyncSession, processed_dir: Path) -> list[DatasetInfo]:
    counts = await session.execute(
        select(Project.name, func.count(Incident.opaque_case_id))
        .join(Incident)
        .group_by(Project.name)
    )
    imported = {name: count for name, count in counts}
    manifests = await asyncio.to_thread(_read_manifests, processed_dir)
    return [
        DatasetInfo(name=name, cases=len(manifest.cases), imported=imported.get(name, 0))
        for name, manifest in manifests.items()
    ]


async def import_dataset(session: AsyncSession, processed_dir: Path, dataset: str) -> ImportResult:
    """Create one incident per case. Running it again adds only what is missing."""
    manifest = await asyncio.to_thread(_read_manifest, processed_dir, dataset)
    project_id = await get_or_create_project(session, dataset)
    names = sorted({column.partition("_")[0] for column in manifest.columns})
    await session.execute(
        insert(Service)
        .values([{"project_id": project_id, "name": name} for name in names])
        .on_conflict_do_nothing()
    )
    if calls := known_calls(names):
        ids = await service_ids(session, project_id)
        await session.execute(
            insert(ServiceDependency)
            .values(
                [
                    {"caller_id": ids[caller], "callee_id": ids[callee], "origin": "static"}
                    for caller, callee in calls
                ]
            )
            .on_conflict_do_nothing()
        )

    starts_at = datetime.fromtimestamp(manifest.start_time, UTC)
    created = await session.execute(
        insert(Incident)
        .values(
            [
                {
                    "project_id": project_id,
                    "opaque_case_id": case.case_id,
                    "title": f"Replayed incident {case.case_id}",
                    "started_at": starts_at,
                }
                for case in manifest.cases
            ]
        )
        .on_conflict_do_nothing()
        .returning(Incident.opaque_case_id, Incident.id)
    )
    new = {case_id: incident_id for case_id, incident_id in created if case_id}
    if new:
        await session.execute(
            insert(TelemetryFile).values(
                [
                    {
                        "incident_id": new[case.case_id],
                        "kind": "metrics",
                        "path": f"{dataset}/{case.case_id}.parquet",
                        "sha256": case.sha256,
                        "row_count": manifest.window_s,
                        "starts_at": starts_at,
                        "ends_at": starts_at + timedelta(seconds=manifest.window_s),
                    }
                    for case in manifest.cases
                    if case.case_id in new
                ]
            )
        )
    return ImportResult(dataset=dataset, created=len(new), existing=len(manifest.cases) - len(new))


async def get_or_create_project(session: AsyncSession, name: str) -> uuid.UUID:
    await session.execute(insert(Project).values(name=name).on_conflict_do_nothing())
    return (await session.scalars(select(Project.id).where(Project.name == name))).one()


async def create_incident(
    session: AsyncSession,
    project: str,
    title: str,
    severity: Severity | None,
    started_at: datetime,
) -> Incident:
    incident = Incident(
        project_id=await get_or_create_project(session, project),
        title=title,
        severity=severity,
        severity_source="user" if severity else None,
        started_at=started_at,
    )
    session.add(incident)
    await session.flush()
    await session.refresh(incident)
    return incident


async def get_incident(session: AsyncSession, incident_id: uuid.UUID) -> Incident:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise NotFoundError("incident not found")
    return incident


async def list_incidents(
    session: AsyncSession,
    limit: int,
    after: Position | None = None,
    status: Status | None = None,
    severity: Severity | None = None,
    started_from: datetime | None = None,
    started_before: datetime | None = None,
) -> tuple[list[Incident], Position | None]:
    """One page, newest first, and the position where the next page starts."""
    order = tuple_(Incident.started_at, Incident.id)
    query = select(Incident).order_by(Incident.started_at.desc(), Incident.id.desc())
    if after:
        query = query.where(order < after)
    if status:
        query = query.where(Incident.status == status)
    if severity:
        query = query.where(Incident.severity == severity)
    if started_from:
        query = query.where(Incident.started_at >= started_from)
    if started_before:
        query = query.where(Incident.started_at < started_before)
    # One extra row tells us whether another page exists.
    rows = list(await session.scalars(query.limit(limit + 1)))
    page = rows[:limit]
    more = len(rows) > limit
    return page, (page[-1].started_at, page[-1].id) if more else None


async def service_names(session: AsyncSession, project_id: uuid.UUID) -> list[str]:
    query = select(Service.name).where(Service.project_id == project_id).order_by(Service.name)
    return list(await session.scalars(query))


async def service_ids(session: AsyncSession, project_id: uuid.UUID) -> dict[str, uuid.UUID]:
    rows = await session.execute(
        select(Service.name, Service.id).where(Service.project_id == project_id)
    )
    return {name: service_id for name, service_id in rows}


async def service_calls(session: AsyncSession, project_id: uuid.UUID) -> list[tuple[str, str]]:
    """The call graph as pairs of caller and callee."""
    caller, callee = aliased(Service), aliased(Service)
    rows = await session.execute(
        select(caller.name, callee.name)
        .select_from(ServiceDependency)
        .join(caller, ServiceDependency.caller_id == caller.id)
        .join(callee, ServiceDependency.callee_id == callee.id)
        .where(caller.project_id == project_id)
        .order_by(caller.name, callee.name)
    )
    return [(first, second) for first, second in rows]


async def metrics_file(session: AsyncSession, incident_id: uuid.UUID) -> TelemetryFile:
    file = await session.scalar(
        select(TelemetryFile).where(
            TelemetryFile.incident_id == incident_id, TelemetryFile.kind == "metrics"
        )
    )
    if file is None:
        raise NotFoundError("this incident has no metrics")
    return file
