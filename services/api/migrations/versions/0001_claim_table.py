"""Create the claim table and enable pgvector.

Revision ID: 0001
Revises:
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = (
    "draft",
    "submitted",
    "in_progress",
    "waiting_for_customer",
    "ready_for_decision",
    "with_specialist",
    "needs_attention",
    "approved",
    "rejected",
    "withdrawn",
    "closed",
)


def upgrade() -> None:
    # pgvector stores embeddings for policy search. Enabled now, used from week 2.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE SEQUENCE claim_number_seq START WITH 1001")
    op.create_table(
        "claim",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "number",
            sa.Integer(),
            nullable=False,
            unique=True,
            server_default=sa.text("nextval('claim_number_seq')"),
        ),
        sa.Column(
            "status",
            postgresql.ENUM(*STATUSES, name="claim_status"),
            nullable=False,
        ),
        sa.Column("policy_number", sa.String(32), nullable=False),
        sa.Column("incident_date", sa.Date(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("amount_claimed", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("amount_claimed > 0", name="ck_claim_amount_positive"),
    )
    op.create_index("ix_claim_policy_number", "claim", ["policy_number"])
    op.execute("ALTER SEQUENCE claim_number_seq OWNED BY claim.number")


def downgrade() -> None:
    op.drop_index("ix_claim_policy_number", table_name="claim")
    op.drop_table("claim")
    op.execute("DROP TYPE IF EXISTS claim_status")
    op.execute("DROP SEQUENCE IF EXISTS claim_number_seq")
