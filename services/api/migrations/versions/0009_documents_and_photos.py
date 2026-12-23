"""Files in a volume, the source of each line and fact, photos, and the cost of a model call.

Uploaded files move out of the database: photos are too large for it. New files go to the
Docker volume; files from before this migration stay where they are and can still be read,
so nothing has to be copied.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BOX: sa.ARRAY[float] = sa.ARRAY(sa.Double())


def upgrade() -> None:
    op.alter_column("claim_file", "content", nullable=True)
    op.add_column("claim_file", sa.Column("storage_path", sa.String(128), nullable=True))
    op.create_check_constraint(
        "ck_claim_file_one_place", "claim_file", "(content IS NULL) <> (storage_path IS NULL)"
    )
    # The existing files were read by the old code, and their claims are on their way.
    op.add_column(
        "claim_file",
        sa.Column("read_status", sa.String(16), server_default="read", nullable=False),
    )
    op.alter_column("claim_file", "read_status", server_default="waiting")
    op.create_check_constraint(
        "ck_claim_file_read_status", "claim_file", "read_status IN ('waiting', 'read', 'failed')"
    )
    op.add_column("claim_file", sa.Column("read_by", sa.String(64), nullable=True))
    op.add_column("claim_file", sa.Column("read_note", sa.Text(), nullable=True))
    op.add_column("claim_file", sa.Column("warnings", JSONB(), server_default="[]", nullable=False))
    op.add_column("claim_file", sa.Column("taken_at", sa.DateTime(), nullable=True))
    op.add_column("claim_file", sa.Column("photo_hash", sa.String(16), nullable=True))
    op.add_column("claim_file", sa.Column("photo", JSONB(), nullable=True))
    op.create_index("ix_claim_file_photo_hash", "claim_file", ["photo_hash"])

    op.add_column("estimate_line", sa.Column("file_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_estimate_line_file",
        "estimate_line",
        "claim_file",
        ["file_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("estimate_line", sa.Column("page", sa.Integer(), nullable=True))
    op.add_column("estimate_line", sa.Column("box", BOX, nullable=True))

    op.create_table(
        "claim_fact",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "claim_id", sa.Uuid(), sa.ForeignKey("claim.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "file_id",
            sa.BigInteger(),
            sa.ForeignKey("claim_file.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("box", BOX, nullable=True),
    )
    op.create_index("ix_claim_fact_claim_id", "claim_fact", ["claim_id"])

    op.add_column("agent_run", sa.Column("cost_usd", sa.Numeric(12, 6), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_run", "cost_usd")
    op.drop_table("claim_fact")
    for column in ("box", "page", "file_id"):
        op.drop_column("estimate_line", column)
    # The old code needs every file in the database; files in the volume are lost to it.
    op.execute("DELETE FROM claim_file WHERE content IS NULL")
    op.drop_index("ix_claim_file_photo_hash", "claim_file")
    for constraint in ("ck_claim_file_one_place", "ck_claim_file_read_status"):
        op.drop_constraint(constraint, "claim_file", type_="check")
    for column in (
        "photo",
        "photo_hash",
        "taken_at",
        "warnings",
        "read_note",
        "read_by",
        "read_status",
        "storage_path",
    ):
        op.drop_column("claim_file", column)
    op.alter_column("claim_file", "content", nullable=False)
