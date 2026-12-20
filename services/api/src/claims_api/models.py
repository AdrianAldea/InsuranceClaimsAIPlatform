"""Database tables.

Week 1: ``claim``. Week 2: ``policy_wording`` and ``policy_clause``. Files, facts, agent
runs, recommendations, decisions and the audit log arrive in week 3.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Numeric,
    Sequence,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR, ExcludeConstraint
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


# --- Policy wordings and clauses (week 2) -------------------------------------------
#
# The worker loads these tables from data/policies/*.md and searches them. They live in
# the API's models because Alembic, which owns the schema, reads this module.


class PolicyWording(Base):
    """One published version of a product's wording, for example COMP-2026."""

    __tablename__ = "policy_wording"
    __table_args__ = (
        # Two versions of the same product may never be on sale on the same day.
        # [valid_from, valid_to) is half-open: valid_to is the first day it no longer applies.
        ExcludeConstraint(
            ("product", "="),
            (
                func.daterange(
                    text("valid_from"), text("coalesce(valid_to, 'infinity'::date)"), "[)"
                ),
                "&&",
            ),
            name="ex_policy_wording_no_overlap",
            using="gist",
        ),
        CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="ck_wording_dates"),
    )

    version: Mapped[str] = mapped_column(String(32), primary_key=True)
    product: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(Text)
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_file: Mapped[str] = mapped_column(Text)


class PolicyClause(Base):
    """One clause of one wording version: the unit that search returns."""

    __tablename__ = "policy_clause"
    __table_args__ = (
        UniqueConstraint("wording_version", "clause_no", name="uq_clause_per_wording"),
        Index("ix_policy_clause_words", "words", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    wording_version: Mapped[str] = mapped_column(
        ForeignKey("policy_wording.version", ondelete="CASCADE"), index=True
    )
    clause_no: Mapped[str] = mapped_column(String(16))  # "4.2"
    title: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))  # cover, exclusion, definition, ...
    section: Mapped[str] = mapped_column(Text)  # "Part 4. Damage to your car"
    body: Mapped[str] = mapped_column(Text)  # the exact clause text, quoted by agents
    context_header: Mapped[str] = mapped_column(Text)  # added before embedding
    refers_to: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    content_hash: Mapped[str] = mapped_column(String(64))
    embedding_model: Mapped[str] = mapped_column(String(128))
    # No fixed size: different embedding models give different sizes. Rows are always
    # compared within one embedding_model. At a few hundred clauses a full scan is exact
    # and fast, so no vector index is needed (add HNSW past about 50,000 rows).
    embedding: Mapped[list[float]] = mapped_column(Vector())
    # Kept up to date by PostgreSQL itself from the header and body.
    words: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(context_header, '') || ' ' || body)", persisted=True
        ),
    )
