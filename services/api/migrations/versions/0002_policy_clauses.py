"""Policy wordings and clauses for search.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # btree_gist lets an exclusion constraint compare a text column with "=".
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "policy_wording",
        sa.Column("version", sa.String(32), primary_key=True),
        sa.Column("product", sa.String(32), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("source_file", sa.Text(), nullable=False),
        sa.CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="ck_wording_dates"),
    )
    op.execute(
        "ALTER TABLE policy_wording ADD CONSTRAINT ex_policy_wording_no_overlap "
        "EXCLUDE USING gist (product WITH =, "
        "daterange(valid_from, coalesce(valid_to, 'infinity'::date), '[)') WITH &&)"
    )
    op.create_table(
        "policy_clause",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "wording_version",
            sa.String(32),
            sa.ForeignKey("policy_wording.version", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("clause_no", sa.String(16), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("section", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("context_header", sa.Text(), nullable=False),
        sa.Column("refers_to", postgresql.ARRAY(sa.String(16)), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("embedding_model", sa.String(128), nullable=False),
        sa.Column("embedding", Vector(), nullable=False),
        sa.Column(
            "words",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('english', coalesce(context_header, '') || ' ' || body)",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.UniqueConstraint("wording_version", "clause_no", name="uq_clause_per_wording"),
    )
    op.create_index("ix_policy_clause_wording_version", "policy_clause", ["wording_version"])
    op.create_index("ix_policy_clause_words", "policy_clause", ["words"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_table("policy_clause")
    op.drop_table("policy_wording")
