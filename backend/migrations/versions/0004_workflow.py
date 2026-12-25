"""Call graph, evidence, explanations, recommendations, feedback and workflow progress."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TABLES = (
    "service_dependencies",
    "investigation_evidence",
    "prediction_evidence",
    "recommendations",
    "human_feedback",
    "agent_executions",
    "agent_tool_calls",
)


def _create(name: str, *parts: sa.Column[object] | sa.Constraint) -> None:
    op.create_table(
        name,
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        *parts,
        sa.PrimaryKeyConstraint("id", name=f"pk_{name}"),
    )


def _text(name: str, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.String(), nullable=nullable)


def _time(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _reference(
    table: str, column: str, target: str, nullable: bool = False
) -> tuple[sa.Column[object], sa.Constraint]:
    return (
        sa.Column(column, sa.Uuid(), nullable=nullable),
        sa.ForeignKeyConstraint([column], [f"{target}.id"], name=f"fk_{table}_{column}"),
    )


def upgrade() -> None:
    _create(
        "service_dependencies",
        *_reference("service_dependencies", "caller_id", "services"),
        *_reference("service_dependencies", "callee_id", "services"),
        _text("origin"),
        sa.CheckConstraint("caller_id <> callee_id", name="ck_service_dependencies_not_itself"),
        sa.CheckConstraint("origin IN ('static', 'traces')", name="ck_service_dependencies_origin"),
        sa.UniqueConstraint(
            "caller_id", "callee_id", name="uq_service_dependencies_caller_id_callee_id"
        ),
    )
    for name in ("fault_type", "support", "reasoning"):
        op.add_column("root_cause_predictions", _text(name, nullable=True))
    _create(
        "investigation_evidence",
        *_reference("investigation_evidence", "investigation_id", "investigations"),
        _text("ref"),
        _text("kind"),
        *_reference("investigation_evidence", "service_id", "services", nullable=True),
        _time("observed_at"),
        _text("summary"),
        sa.Column("values", JSONB(), nullable=False),
        _text("source"),
        sa.CheckConstraint("kind IN ('metric', 'topology')", name="ck_investigation_evidence_kind"),
        sa.UniqueConstraint(
            "investigation_id", "ref", name="uq_investigation_evidence_investigation_id_ref"
        ),
    )
    op.create_table(
        "prediction_evidence",
        *_reference("prediction_evidence", "prediction_id", "root_cause_predictions"),
        *_reference("prediction_evidence", "evidence_id", "investigation_evidence"),
        _text("role"),
        sa.CheckConstraint(
            "role IN ('supporting', 'contradicting')", name="ck_prediction_evidence_role"
        ),
        sa.PrimaryKeyConstraint(
            "prediction_id", "evidence_id", "role", name="pk_prediction_evidence"
        ),
    )
    _create(
        "recommendations",
        *_reference("recommendations", "investigation_id", "investigations"),
        sa.Column("rank", sa.Integer(), nullable=False),
        *_reference("recommendations", "service_id", "services"),
        *(
            _text(name)
            for name in (
                "action_id",
                "title",
                "reason",
                "action",
                "risk",
                "verification",
                "rollback",
                "prevention",
            )
        ),
        sa.Column("status", sa.String(), server_default="pending", nullable=False),
        *_reference("recommendations", "decided_by", "users", nullable=True),
        _time("decided_at"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')", name="ck_recommendations_status"
        ),
        sa.CheckConstraint(
            "(status = 'pending') = (decided_by IS NULL AND decided_at IS NULL)",
            name="ck_recommendations_decision",
        ),
        sa.UniqueConstraint(
            "investigation_id", "rank", name="uq_recommendations_investigation_id_rank"
        ),
    )
    _create(
        "human_feedback",
        *_reference("human_feedback", "investigation_id", "investigations"),
        *_reference("human_feedback", "user_id", "users"),
        _text("verdict"),
        *_reference("human_feedback", "corrected_service_id", "services", nullable=True),
        _text("comment", nullable=True),
        sa.CheckConstraint(
            "verdict IN ('correct', 'partly_correct', 'incorrect')",
            name="ck_human_feedback_verdict",
        ),
    )
    _create(
        "agent_executions",
        *_reference("agent_executions", "investigation_id", "investigations"),
        _text("step"),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), server_default="running", nullable=False),
        _time("finished_at"),
        _text("error_code", nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'failed')", name="ck_agent_executions_status"
        ),
        sa.CheckConstraint(
            "(status = 'running') = (finished_at IS NULL)", name="ck_agent_executions_finished"
        ),
    )
    _create(
        "agent_tool_calls",
        *_reference("agent_tool_calls", "agent_execution_id", "agent_executions"),
        _text("tool"),
        _text("arguments"),
        _text("evidence_ref", nullable=True),
    )
    for table, column in (
        ("human_feedback", "investigation_id"),
        ("agent_executions", "investigation_id"),
        ("agent_tool_calls", "agent_execution_id"),
    ):
        op.create_index(f"ix_{table}_{column}", table, [column])

    # Findings are written once. Only a decision or the end of a step changes a row.
    op.execute(f"GRANT SELECT, INSERT ON {', '.join(TABLES)} TO app_inference")
    op.execute("GRANT UPDATE (status, decided_by, decided_at) ON recommendations TO app_inference")
    op.execute(
        "GRANT UPDATE (status, finished_at, error_code) ON agent_executions TO app_inference"
    )
    op.execute(f"GRANT SELECT ON {', '.join(TABLES)} TO app_evaluation")

    # LangGraph creates its own tables in here, see `rootcause.manage`.
    op.execute("CREATE SCHEMA checkpoints")
    op.execute("GRANT USAGE ON SCHEMA checkpoints TO app_inference")


def downgrade() -> None:
    op.execute("DROP SCHEMA checkpoints CASCADE")
    for table in reversed(TABLES):
        op.drop_table(table)
    for name in ("reasoning", "support", "fault_type"):
        op.drop_column("root_cause_predictions", name)
