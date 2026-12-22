"""Workflow tables: estimate lines, job table, recommendations, decisions, audit log.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")


def _claim_fk() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "claim_id", sa.Uuid(), sa.ForeignKey("claim.id", ondelete="CASCADE"), nullable=False
    )


def upgrade() -> None:
    op.add_column(
        "claim",
        sa.Column(
            "documents", postgresql.ARRAY(sa.String(32)), nullable=False, server_default="{}"
        ),
    )

    op.create_table(
        "estimate_line",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _claim_fk(),
        sa.Column("line_id", sa.String(16), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("net", sa.Numeric(12, 2), nullable=False),
        sa.Column("vat", sa.Numeric(12, 2), nullable=False),
        sa.Column("betterment", sa.Numeric(12, 2), nullable=False),
        sa.UniqueConstraint("claim_id", "line_id", name="uq_estimate_line_per_claim"),
        sa.CheckConstraint("net >= 0 AND vat >= 0 AND betterment >= 0", name="ck_line_amounts"),
        sa.CheckConstraint("betterment <= net", name="ck_line_betterment"),
    )
    op.create_index("ix_estimate_line_claim_id", "estimate_line", ["claim_id"])

    op.create_table(
        "claim_job",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _claim_fk(),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('start', 'resume')", name="ck_job_kind"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')", name="ck_job_status"
        ),
    )
    op.create_index("ix_claim_job_claim_id", "claim_job", ["claim_id"])
    op.create_index(
        "ix_claim_job_queued", "claim_job", ["id"], postgresql_where=sa.text("status = 'queued'")
    )

    op.create_table(
        "recommendation",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _claim_fk(),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("coverage", postgresql.JSONB(), nullable=False),
        sa.Column("fraud", postgresql.JSONB(), nullable=False),
        sa.Column("payout", postgresql.JSONB(), nullable=True),
        sa.Column("problems", postgresql.JSONB(), nullable=False),
        sa.Column("decided_by_role", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint("claim_id", "version", name="uq_recommendation_version"),
    )
    op.create_index("ix_recommendation_claim_id", "recommendation", ["claim_id"])

    op.create_table(
        "decision",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _claim_fk(),
        sa.Column("recommendation_version", sa.Integer(), nullable=False),
        sa.Column("user_name", sa.String(64), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("reason_code", sa.String(32), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "removed_line_ids",
            postgresql.ARRAY(sa.String(16)),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("action IN ('approve', 'reject', 'change')", name="ck_decision_action"),
    )
    op.create_index("ix_decision_claim_id", "decision", ["claim_id"])

    op.create_table(
        "audit_event",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("detail", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_audit_event_claim_id", "audit_event", ["claim_id"])
    # Append-only: the database itself refuses to change or delete history.
    op.execute(
        """
        CREATE FUNCTION audit_event_is_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_event rows cannot be changed or deleted';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_event_append_only
        BEFORE UPDATE OR DELETE ON audit_event
        FOR EACH ROW EXECUTE FUNCTION audit_event_is_append_only()
        """
    )
    # TRUNCATE skips row triggers, so it gets its own.
    op.execute(
        """
        CREATE TRIGGER audit_event_no_truncate
        BEFORE TRUNCATE ON audit_event
        FOR EACH STATEMENT EXECUTE FUNCTION audit_event_is_append_only()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_event_no_truncate ON audit_event")
    op.execute("DROP TRIGGER audit_event_append_only ON audit_event")
    op.execute("DROP FUNCTION audit_event_is_append_only()")
    for table in ("audit_event", "decision", "recommendation", "claim_job", "estimate_line"):
        op.drop_table(table)
    op.drop_column("claim", "documents")
