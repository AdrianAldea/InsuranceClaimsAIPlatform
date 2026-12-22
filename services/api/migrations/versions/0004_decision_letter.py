"""The outcome on the claim: approved amount and the decision letter.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("claim", sa.Column("amount_approved", sa.Numeric(12, 2), nullable=True))
    op.add_column("claim", sa.Column("decision_letter", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("claim", "decision_letter")
    op.drop_column("claim", "amount_approved")
