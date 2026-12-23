"""The audit log holds IDs, versions and fixed codes only, no personal data.

Rows can never be changed or deleted, so what must be deletable may not get in. The
database checks it, because two services write here.

Rows from before this migration are cleaned first: the one exception to "rows are never
changed", decided by Adrian on 2026-12-23. They keep who, what and when, and the details
that are allowed. This cannot be undone: a downgrade does not bring the rest back.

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

ALLOWED = (
    "ARRAY['error_type', 'file_id', 'interrupt_id', 'job_id', 'kind', 'lines',"
    " 'missing', 'pages', 'prompt_version', 'reason_code', 'recommendation_version',"
    " 'removed_line_ids', 'role', 'status', 'wording_version']"
)


def upgrade() -> None:
    # All in one transaction: if anything fails, no row has changed and the trigger is on.
    op.execute("ALTER TABLE audit_event DISABLE TRIGGER audit_event_append_only")
    op.execute(
        f"""
        UPDATE audit_event SET detail = (
            SELECT coalesce(jsonb_object_agg(key, value), '{{}}') FROM jsonb_each(detail)
            WHERE key = ANY ({ALLOWED})
        )
        """  # noqa: S608 - fixed text, nothing from outside
    )
    op.execute(
        """
        UPDATE audit_event SET actor = ids.new
        FROM (VALUES
            ('customer:ana', 'customer:CUS-001'),
            ('customer:mihai', 'customer:CUS-002'),
            ('customer:elena', 'customer:CUS-003'),
            ('customer:radu.ilie', 'customer:CUS-004'),
            ('handler:adrian', 'handler:EMP-001'),
            ('team_lead:ioana', 'team_lead:EMP-002'),
            ('specialist:radu', 'specialist:EMP-003')
        ) AS ids (old, new)
        WHERE actor = ids.old
        """
    )
    op.execute("ALTER TABLE audit_event ENABLE TRIGGER audit_event_append_only")
    # "detail" without the allowed keys must be empty.
    op.create_check_constraint(
        "ck_audit_ids_only", "audit_event", sa.text(f"detail - {ALLOWED} = '{{}}'::jsonb")
    )


def downgrade() -> None:
    op.drop_constraint("ck_audit_ids_only", "audit_event", type_="check")
