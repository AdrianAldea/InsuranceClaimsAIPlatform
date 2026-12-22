"""The audit log takes IDs, versions and fixed codes only, no personal data.

Rows can never be changed or deleted, so what must be deletable may not get in. The
database checks it, because two services write here. NOT VALID: the check applies to new
rows; rows that are already there stay as they are.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # "detail" without the allowed keys must be empty.
    op.create_check_constraint(
        "ck_audit_ids_only",
        "audit_event",
        sa.text(
            "detail - ARRAY['error_type', 'file_id', 'interrupt_id', 'job_id', 'kind', 'lines',"
            " 'missing', 'pages', 'prompt_version', 'reason_code', 'recommendation_version',"
            " 'removed_line_ids', 'role', 'status', 'wording_version'] = '{}'::jsonb"
        ),
        postgresql_not_valid=True,
    )


def downgrade() -> None:
    op.drop_constraint("ck_audit_ids_only", "audit_event", type_="check")
