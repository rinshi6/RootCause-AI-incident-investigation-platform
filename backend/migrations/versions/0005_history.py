"""Past incidents for retrieval. Only development cases can get in."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

EVIDENCE_KIND = "ck_investigation_evidence_kind"
# Migration 0004 did not mark its names as final, so SQLAlchemy added the prefix again.
OLD_EVIDENCE_KIND = f"ck_investigation_evidence_{EVIDENCE_KIND}"


def _standard_columns() -> tuple[sa.Column[object], sa.Column[object]]:
    return (
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def upgrade() -> None:
    # A foreign key can only point to columns that are unique together.
    op.create_unique_constraint(
        "uq_labels_opaque_case_id_split", "labels", ["opaque_case_id", "split"], schema="eval"
    )
    op.create_table(
        "historical_incidents",
        *_standard_columns(),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        *(
            sa.Column(name, sa.String(), nullable=False)
            for name in ("opaque_case_id", "split", "root_cause_service", "fault_type", "origin")
        ),
        sa.Column("pattern", JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_historical_incidents"),
        sa.UniqueConstraint("opaque_case_id", name="uq_historical_incidents_opaque_case_id"),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name="fk_historical_incidents_project_id"
        ),
        # Together, these two keep validation and test cases out, whatever the code claims.
        sa.CheckConstraint("split = 'development'", name=op.f("ck_historical_incidents_split")),
        sa.ForeignKeyConstraint(
            ["opaque_case_id", "split"],
            ["eval.labels.opaque_case_id", "eval.labels.split"],
            name="fk_historical_incidents_opaque_case_id_split",
        ),
        sa.CheckConstraint("origin IN ('derived')", name=op.f("ck_historical_incidents_origin")),
    )
    op.create_index("ix_historical_incidents_project_id", "historical_incidents", ["project_id"])
    op.create_table(
        "document_chunks",
        *_standard_columns(),
        sa.Column("historical_incident_id", sa.Uuid(), nullable=False),
        sa.Column("section", sa.String(), nullable=False),
        sa.Column("content", sa.String(), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=True),
        sa.Column("embedding_model", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_document_chunks"),
        sa.ForeignKeyConstraint(
            ["historical_incident_id"],
            ["historical_incidents.id"],
            name="fk_document_chunks_historical_incident_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "historical_incident_id",
            "section",
            name="uq_document_chunks_historical_incident_id_section",
        ),
        sa.CheckConstraint(
            "section IN ('symptoms', 'resolution')", name=op.f("ck_document_chunks_section")
        ),
        sa.CheckConstraint(
            "(embedding IS NULL) = (embedding_model IS NULL)",
            name=op.f("ck_document_chunks_embedding"),
        ),
    )
    op.execute("GRANT SELECT ON historical_incidents, document_chunks TO app_inference")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON historical_incidents, document_chunks "
        "TO app_evaluation"
    )
    op.drop_constraint(op.f(OLD_EVIDENCE_KIND), "investigation_evidence")
    op.create_check_constraint(
        op.f(EVIDENCE_KIND), "investigation_evidence", "kind IN ('metric', 'topology', 'history')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(EVIDENCE_KIND), "investigation_evidence")
    # NOT VALID: earlier findings stay, even if they cite past incidents.
    op.execute(
        f"ALTER TABLE investigation_evidence ADD CONSTRAINT {OLD_EVIDENCE_KIND} "
        "CHECK (kind IN ('metric', 'topology')) NOT VALID"
    )
    op.drop_table("document_chunks")
    op.drop_table("historical_incidents")
    op.drop_constraint("uq_labels_opaque_case_id_split", "labels", schema="eval")
