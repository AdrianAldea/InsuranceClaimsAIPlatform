"""Job retries: a wait between attempts, and a "continue" job for a person's retry.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "claim_job",
        sa.Column(
            "run_after", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
    )
    op.drop_constraint("ck_job_kind", "claim_job", type_="check")
    op.create_check_constraint(
        "ck_job_kind", "claim_job", "kind IN ('start', 'resume', 'continue')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM claim_job WHERE kind = 'continue'")
    op.drop_constraint("ck_job_kind", "claim_job", type_="check")
    op.create_check_constraint("ck_job_kind", "claim_job", "kind IN ('start', 'resume')")
    op.drop_column("claim_job", "run_after")
