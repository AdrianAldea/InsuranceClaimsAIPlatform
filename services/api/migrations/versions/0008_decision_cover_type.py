"""The cover type a person chose, next to the lines they removed.

The cover type sets the limit and the excess of the payout (stolen parts, glass). When the
agents got it wrong, the person who decides corrects it, and the permanent history keeps the
code, like it keeps the removed line ids: both explain the amount.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = (
    "'error_type', 'file_id', 'interrupt_id', 'job_id', 'kind', 'lines',"
    " 'missing', 'pages', 'prompt_version', 'reason_code', 'recommendation_version',"
    " 'removed_line_ids', 'role', 'status', 'wording_version'"
)


def _allow(keys: str, *, check_old_rows: bool = True) -> None:
    op.drop_constraint("ck_audit_ids_only", "audit_event", type_="check")
    op.create_check_constraint(
        "ck_audit_ids_only",
        "audit_event",
        sa.text(f"detail - ARRAY[{keys}] = '{{}}'::jsonb"),
        postgresql_not_valid=not check_old_rows,
    )


def upgrade() -> None:
    op.add_column("decision", sa.Column("cover_type", sa.String(32), nullable=True))
    _allow(f"'cover_type', {OLD}")


def downgrade() -> None:
    # History rows with a cover type stay as they are, because rows can never be changed: the
    # old rule then holds for new rows only (NOT VALID).
    _allow(OLD, check_old_rows=False)
    op.drop_column("decision", "cover_type")
