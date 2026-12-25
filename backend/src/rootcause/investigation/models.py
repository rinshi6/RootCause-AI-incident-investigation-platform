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
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), server_default="0")
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[int] = mapped_column(server_default="0")
    lease_until: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    error_code: Mapped[str | None]
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
