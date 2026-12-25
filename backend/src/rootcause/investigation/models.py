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
    score: Mapped[float]  # always the statistical one, whoever chose the rank
    fault_type: Mapped[str | None]
    support: Mapped[str | None]
    reasoning: Mapped[str | None]


class EvidenceRecord(Row, Base):
    """One observation. `ref` is the ID that explanations use, such as E-07."""

    __tablename__ = "investigation_evidence"
    __table_args__ = (
        UniqueConstraint("investigation_id", "ref"),
        CheckConstraint("kind IN ('metric', 'topology', 'history')", name="kind"),
    )

    investigation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("investigations.id"))
    ref: Mapped[str]
    kind: Mapped[str]
    service_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("services.id"))
    observed_at: Mapped[datetime | None]
    summary: Mapped[str]
    values: Mapped[dict[str, float]] = mapped_column(JSONB)
    source: Mapped[str]


class PredictionEvidence(Base):
    __tablename__ = "prediction_evidence"
    __table_args__ = (CheckConstraint("role IN ('supporting', 'contradicting')", name="role"),)

    prediction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("root_cause_predictions.id"), primary_key=True
    )
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_evidence.id"), primary_key=True
    )
    role: Mapped[str] = mapped_column(primary_key=True)


class Recommendation(Row, Base):
    """A copy of the approved action, so that later edits cannot rewrite history."""

    __tablename__ = "recommendations"
    __table_args__ = (
        UniqueConstraint("investigation_id", "rank"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="status"),
        CheckConstraint(
            "(status = 'pending') = (decided_by IS NULL AND decided_at IS NULL)", name="decision"
        ),
    )

    investigation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("investigations.id"))
    rank: Mapped[int]
    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id"))
    action_id: Mapped[str]
    title: Mapped[str]
    reason: Mapped[str]
    action: Mapped[str]
    risk: Mapped[str]
    verification: Mapped[str]
    rollback: Mapped[str]
    prevention: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="pending")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None]


class HumanFeedback(Row, Base):
    """What a person thinks of the result. The newest entry counts."""

    __tablename__ = "human_feedback"
    __table_args__ = (
        CheckConstraint("verdict IN ('correct', 'partly_correct', 'incorrect')", name="verdict"),
    )

    investigation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("investigations.id"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    verdict: Mapped[str]
    corrected_service_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("services.id"))
    comment: Mapped[str | None]


class AgentExecution(Row, Base):
    """One run of one workflow step. `attempt` says which worker claim ran it."""

    __tablename__ = "agent_executions"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'completed', 'failed')", name="status"),
        CheckConstraint("(status = 'running') = (finished_at IS NULL)", name="finished"),
    )

    investigation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("investigations.id"), index=True)
    step: Mapped[str]
    attempt: Mapped[int]
    status: Mapped[str] = mapped_column(server_default="running")
    finished_at: Mapped[datetime | None]
    error_code: Mapped[str | None]


class AgentToolCall(Row, Base):
    """What the model asked for. `evidence_ref` is empty when the request was refused."""

    __tablename__ = "agent_tool_calls"

    agent_execution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_executions.id"), index=True
    )
    tool: Mapped[str]
    arguments: Mapped[str]  # as the model wrote them, so not always valid JSON
    evidence_ref: Mapped[str | None]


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
