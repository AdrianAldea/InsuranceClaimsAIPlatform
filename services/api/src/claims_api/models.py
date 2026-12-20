"""Database tables.

Only the ``claim`` table exists in week 1. Files, facts, policy clauses, agent runs,
recommendations, decisions and the audit log arrive in weeks 2 and 3.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Numeric,
    Sequence,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from claims_api.db import Base

# Human-friendly numbers such as CLM-1001 come from a database sequence, so two claims
# created at the same moment can never get the same number.
claim_number_seq = Sequence("claim_number_seq", start=1001)


class ClaimStatus(enum.StrEnum):
    """Every status a claim can have. Customers see a simpler set (see the plan)."""

    DRAFT = "draft"
    SUBMITTED = "submitted"
    IN_PROGRESS = "in_progress"
    WAITING_FOR_CUSTOMER = "waiting_for_customer"
    READY_FOR_DECISION = "ready_for_decision"
    WITH_SPECIALIST = "with_specialist"
    NEEDS_ATTENTION = "needs_attention"
    APPROVED = "approved"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    CLOSED = "closed"


class Claim(Base):
    __tablename__ = "claim"
    __table_args__ = (CheckConstraint("amount_claimed > 0", name="ck_claim_amount_positive"),)

    # Mapped[...] gives the Python type; mapped_column(...) gives the database column.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    number: Mapped[int] = mapped_column(
        claim_number_seq, server_default=claim_number_seq.next_value(), unique=True
    )
    status: Mapped[ClaimStatus] = mapped_column(
        Enum(ClaimStatus, name="claim_status", values_callable=lambda e: [m.value for m in e]),
        default=ClaimStatus.DRAFT,
    )
    policy_number: Mapped[str] = mapped_column(String(32), index=True)  # ix_claim_policy_number
    incident_date: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text)
    # Numeric(12, 2) stores exact money, like decimal(12,2) in SQL Server. Never a float.
    amount_claimed: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @property
    def reference(self) -> str:
        """The number people use, for example ``CLM-1042``."""
        return f"CLM-{self.number}"
