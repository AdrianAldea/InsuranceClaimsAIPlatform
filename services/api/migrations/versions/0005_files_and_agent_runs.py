"""Uploaded files and one row per model call.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")


def upgrade() -> None:
    # A draft may now be created before its estimate PDF arrives (amount 0.00).
    op.drop_constraint("ck_claim_amount_positive", "claim", type_="check")
    op.create_check_constraint("ck_claim_amount_not_negative", "claim", "amount_claimed >= 0")
    op.create_table(
        "claim_file",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "claim_id", sa.Uuid(), sa.ForeignKey("claim.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.UniqueConstraint("claim_id", "sha256", name="uq_claim_file_content"),
    )
    op.create_index("ix_claim_file_claim_id", "claim_file", ["claim_id"])

    op.create_table(
        "agent_run",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("claim_id", sa.Uuid(), nullable=False),
        sa.Column("step", sa.String(64), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    )
    op.create_index("ix_agent_run_claim_id", "agent_run", ["claim_id"])


def downgrade() -> None:
    op.drop_table("agent_run")
    op.drop_table("claim_file")
    op.drop_constraint("ck_claim_amount_not_negative", "claim", type_="check")
    op.create_check_constraint("ck_claim_amount_positive", "claim", "amount_claimed > 0")
