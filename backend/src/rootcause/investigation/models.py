import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rootcause.core.database import Base, Row


class Investigation(Row, Base):
    """The result and the queue entry are one row, so they can never disagree."""

    __tablename__ = "investigations"
    __table_args__ = (
        UniqueConstraint("requested_by", "idempotency_key"),
        CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="status"),
        CheckConstraint("(status = 'running') = (lease_until IS NOT NULL)", name="lease"),
        CheckConstraint("cost_usd >= 0 AND cost_limit_usd >= 0", name="cost"),
        Index(None, "incident_id", "created_at"),
        # Small, because finished investigations leave it.
        Index(
            "ix_investigations_queue",
            "created_at",
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id"))
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    idempotency_key: Mapped[str | None]
    variant: Mapped[str]
    observed_until: Mapped[datetime]
    cost_limit_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    # The sum of `api_usage`, changed in the same transactions.
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default="0")
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[int] = mapped_column(server_default="0")
    lease_until: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    error_code: Mapped[str | None]
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class AnomalyRecord(Row, Base):
    """One metric that changed, with the numbers that show it."""

    __tablename__ = "anomalies"
    __table_args__ = (UniqueConstraint("investigation_id", "service_id", "metric"),)

    investigation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("investigations.id"))
    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id"))
    metric: Mapped[str]
    detector: Mapped[str]
    score: Mapped[float]
    baseline: Mapped[float]
    observed: Mapped[float]
    first_seen_at: Mapped[datetime | None]


class RootCausePrediction(Row, Base):
    """A suspected service. Rank 1 is the strongest suspicion."""

    __tablename__ = "root_cause_predictions"
    __table_args__ = (
        UniqueConstraint("investigation_id", "rank"),
        UniqueConstraint("investigation_id", "service_id"),
        CheckConstraint("rank >= 1", name="rank"),
    )

    investigation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("investigations.id"))
    rank: Mapped[int]
    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id"))
    score: Mapped[float]


class ApiCall(Row, Base):
    """One attempt to call a model. `reserved` also means that the outcome is unknown."""

    __tablename__ = "api_usage"
    __table_args__ = (
        CheckConstraint("status IN ('reserved', 'completed', 'rejected')", name="status"),
        CheckConstraint("cost_usd >= 0", name="cost"),
        CheckConstraint(
            "(status = 'completed') = (input_tokens IS NOT NULL AND output_tokens IS NOT NULL)",
            name="tokens",
        ),
    )

    investigation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("investigations.id"), index=True)
    step: Mapped[str]
    model: Mapped[str]
    prompt_version: Mapped[str]
    status: Mapped[str]
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    finished_at: Mapped[datetime | None]
    response_id: Mapped[str | None]
    duration_ms: Mapped[int | None]
    input_tokens: Mapped[int | None]
    cached_tokens: Mapped[int | None]
    cache_write_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    reasoning_tokens: Mapped[int | None]
