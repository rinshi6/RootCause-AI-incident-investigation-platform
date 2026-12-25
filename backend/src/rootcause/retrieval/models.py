import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rootcause.core.database import Base, Row
from rootcause.llm.client import EMBEDDING_SIZE


class HistoricalIncident(Row, Base):
    """An earlier incident whose root cause is known and may be used.

    The database guarantees that none of them is a validation or test case: `split` must be
    'development', and together with the case it must match the label table.
    """

    __tablename__ = "historical_incidents"
    __table_args__ = (
        CheckConstraint("split = 'development'", name="split"),
        # A made-up claim about the split fails here. The label table itself stays closed.
        ForeignKeyConstraint(
            ["opaque_case_id", "split"], ["eval.labels.opaque_case_id", "eval.labels.split"]
        ),
        CheckConstraint("origin IN ('derived')", name="origin"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), index=True)
    opaque_case_id: Mapped[str] = mapped_column(unique=True)
    split: Mapped[str]
    root_cause_service: Mapped[str]
    fault_type: Mapped[str]
    pattern: Mapped[dict[str, float]] = mapped_column(JSONB)
    origin: Mapped[str]  # 'derived': generated from measurements and a label, not by a person


class DocumentChunk(Row, Base):
    """One section of the description. The embedding is missing until somebody pays for it."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("historical_incident_id", "section"),
        CheckConstraint("section IN ('symptoms', 'resolution')", name="section"),
        CheckConstraint("(embedding IS NULL) = (embedding_model IS NULL)", name="embedding"),
    )

    historical_incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("historical_incidents.id", ondelete="CASCADE")
    )
    section: Mapped[str]
    content: Mapped[str]
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_SIZE))
    embedding_model: Mapped[str | None]
