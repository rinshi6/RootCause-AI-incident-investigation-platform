"""Anomalies and root cause predictions."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _row_columns() -> tuple[sa.Column[object], ...]:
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
    op.create_table(
        "anomalies",
        *_row_columns(),
        sa.Column("investigation_id", sa.Uuid(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("metric", sa.String(), nullable=False),
        sa.Column("detector", sa.String(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("baseline", sa.Float(), nullable=False),
        sa.Column("observed", sa.Float(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["investigation_id"], ["investigations.id"], name="fk_anomalies_investigation_id"
        ),
        sa.ForeignKeyConstraint(["service_id"], ["services.id"], name="fk_anomalies_service_id"),
        sa.PrimaryKeyConstraint("id", name="pk_anomalies"),
        sa.UniqueConstraint(
            "investigation_id",
            "service_id",
            "metric",
            name="uq_anomalies_investigation_id_service_id_metric",
        ),
    )
    op.create_table(
        "root_cause_predictions",
        *_row_columns(),
        sa.Column("investigation_id", sa.Uuid(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("service_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.CheckConstraint("rank >= 1", name="ck_root_cause_predictions_rank"),
        sa.ForeignKeyConstraint(
            ["investigation_id"],
            ["investigations.id"],
            name="fk_root_cause_predictions_investigation_id",
        ),
        sa.ForeignKeyConstraint(
            ["service_id"], ["services.id"], name="fk_root_cause_predictions_service_id"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_root_cause_predictions"),
        sa.UniqueConstraint(
            "investigation_id", "rank", name="uq_root_cause_predictions_investigation_id_rank"
        ),
        sa.UniqueConstraint(
            "investigation_id",
            "service_id",
            name="uq_root_cause_predictions_investigation_id_service_id",
        ),
    )
    # Findings are written once and never changed.
    op.execute("GRANT SELECT, INSERT ON anomalies, root_cause_predictions TO app_inference")
    op.execute("GRANT SELECT ON anomalies, root_cause_predictions TO app_evaluation")


def downgrade() -> None:
    op.drop_table("root_cause_predictions")
    op.drop_table("anomalies")
