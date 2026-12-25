from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from rootcause.core.database import Base


class Label(Base):
    """The answer to one case, in a schema the inference role cannot open."""

    __tablename__ = "labels"
    __table_args__ = (
        CheckConstraint("split IN ('development', 'validation', 'test')", name="split"),
        {"schema": "eval"},
    )

    opaque_case_id: Mapped[str] = mapped_column(primary_key=True)
    split: Mapped[str]
    root_cause_service: Mapped[str]
    fault_type: Mapped[str]
    repetition: Mapped[int]
    onset_offset_s: Mapped[int]
