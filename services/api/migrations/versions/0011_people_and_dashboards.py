"""The customer on each claim, the names behind the ids, and the answer as its own column.

Until now both were in the code, as a fixed list of test users. People now sign in with
Keycloak, so the claim records who submitted it, and ``person`` keeps the user name for each
id. Claims that were submitted before get their customer from the audit log.

``recommendation.answer`` is for the dashboards, which may not read the explanation.

Revision ID: 0011
Revises: 0007
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("claim", sa.Column("customer_id", sa.String(32), nullable=True))
    op.execute(
        """
        UPDATE claim SET customer_id = split_part(audit_event.actor, ':', 2)
        FROM audit_event
        WHERE audit_event.claim_id = claim.id
          AND audit_event.action = 'submitted'
          AND audit_event.actor LIKE 'customer:%'
        """
    )
    person = op.create_table(
        "person",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
    )
    # The test users that the code knew, so that old history keeps its names. The API adds
    # everyone else the first time they do something.
    names = {
        "CUS-001": "ana",
        "CUS-002": "mihai",
        "CUS-003": "elena",
        "CUS-004": "radu.ilie",
        "EMP-001": "adrian",
        "EMP-002": "ioana",
        "EMP-003": "radu",
    }
    op.bulk_insert(person, [{"id": id, "name": name} for id, name in names.items()])

    op.add_column(
        "recommendation",
        sa.Column("answer", sa.Text(), sa.Computed("coverage ->> 'answer'", persisted=True)),
    )


def downgrade() -> None:
    op.drop_column("recommendation", "answer")
    op.drop_table("person")
    op.drop_column("claim", "customer_id")
