import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from rootcause.core.database import Base, Row


class Project(Row, Base):
    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(unique=True)


class Service(Row, Base):
    __tablename__ = "services"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    name: Mapped[str]


class ServiceDependency(Row, Base):
    """The caller sends requests to the callee and waits for it."""

    __tablename__ = "service_dependencies"
    __table_args__ = (
        UniqueConstraint("caller_id", "callee_id"),
        CheckConstraint("caller_id <> callee_id", name="not_itself"),
        CheckConstraint("origin IN ('static', 'traces')", name="origin"),
    )

    caller_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id"))
    callee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id"))
    origin: Mapped[str]


class Incident(Row, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint("severity IN ('critical', 'high', 'medium', 'low')", name="severity"),
        CheckConstraint("severity_source IN ('user', 'derived')", name="severity_source"),
        CheckConstraint(
            "(severity IS NULL) = (severity_source IS NULL)", name="severity_has_source"
        ),
        CheckConstraint("status IN ('open', 'resolved')", name="status"),
        Index(None, "project_id"),
        # Both serve the incident list, which is always sorted newest first.
        Index(None, "started_at", "id"),
        Index(None, "status", "started_at", "id"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"))
    opaque_case_id: Mapped[str | None] = mapped_column(unique=True)
    title: Mapped[str]
    severity: Mapped[str | None]
    severity_source: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="open")
    started_at: Mapped[datetime]


class TelemetryFile(Row, Base):
    __tablename__ = "telemetry_files"
    __table_args__ = (
        UniqueConstraint("incident_id", "kind"),
        CheckConstraint("kind IN ('metrics', 'logs', 'traces')", name="kind"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"))
    kind: Mapped[str]
    path: Mapped[str]  # relative to the processed directory
    sha256: Mapped[str]
    row_count: Mapped[int]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]  # exclusive
