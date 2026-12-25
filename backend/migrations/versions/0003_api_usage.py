"""Tokens and cost of every model call."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A small call costs less than the hundredth of a cent that this column could show.
    op.alter_column("investigations", "cost_usd", type_=sa.Numeric(12, 6))
    op.create_table(
        "api_usage",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("investigation_id", sa.Uuid(), nullable=False),
        sa.Column("step", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("response_id", sa.String(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("cached_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("reasoning_tokens", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "status IN ('reserved', 'completed', 'rejected')", name="ck_api_usage_status"
        ),
        sa.CheckConstraint("cost_usd >= 0", name="ck_api_usage_cost"),
        sa.CheckConstraint(
            "(status = 'completed') = (input_tokens IS NOT NULL AND output_tokens IS NOT NULL)",
            name="ck_api_usage_tokens",
        ),
        sa.ForeignKeyConstraint(
            ["investigation_id"], ["investigations.id"], name="fk_api_usage_investigation_id"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_api_usage"),
    )
    op.create_index("ix_api_usage_investigation_id", "api_usage", ["investigation_id"])
    op.execute("GRANT SELECT, INSERT, UPDATE ON api_usage TO app_inference")
    op.execute("GRANT SELECT ON api_usage TO app_evaluation")


def downgrade() -> None:
    op.drop_table("api_usage")
    op.alter_column("investigations", "cost_usd", type_=sa.Numeric(10, 4))
