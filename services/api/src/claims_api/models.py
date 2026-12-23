"""Database tables: claims, policy wordings, the workflow's tables, files and model calls.

Alembic compares this module with the database, so every table has its class here, also the
ones that only the worker writes.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    Sequence,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, ExcludeConstraint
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
    # A draft may have 0.00 until its estimate PDF is uploaded; submitting needs an amount.
    __table_args__ = (CheckConstraint("amount_claimed >= 0", name="ck_claim_amount_not_negative"),)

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
    # Who submitted it, "CUS-001"; empty while it is a draft. The worker sends it with every
    # question to the policy service, which answers only about this customer's policies.
    customer_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    incident_date: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text)
    # Numeric(12, 2) stores exact money, like decimal(12,2) in SQL Server. Never a float.
    amount_claimed: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # The kinds of documents sent, e.g. "police_report"; the PDFs are in ``claim_file``.
    documents: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), default=list, server_default="{}"
    )
    # Set by the worker when a person has decided.
    amount_approved: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    decision_letter: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @property
    def reference(self) -> str:
        """The number people use, for example ``CLM-1042``."""
        return f"CLM-{self.number}"


# --- Policy wordings and clauses ------------------------------------------------------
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


# --- People ---------------------------------------------------------------------------


class Person(Base):
    """The user name behind an id such as ``EMP-001``. Keycloak owns the accounts; this is a
    copy for the history, which stores ids only. Deleting a row removes the name from every
    claim's history at once, and the history itself stays unchanged."""

    __tablename__ = "person"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(64))


# --- The claim workflow ---------------------------------------------------------------


class EstimateLine(Base):
    """One line of a repair estimate. Amounts are exact; the payout code reads them."""

    __tablename__ = "estimate_line"
    __table_args__ = (
        UniqueConstraint("claim_id", "line_id", name="uq_estimate_line_per_claim"),
        CheckConstraint("net >= 0 AND vat >= 0 AND betterment >= 0", name="ck_line_amounts"),
        CheckConstraint("betterment <= net", name="ck_line_betterment"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("claim.id", ondelete="CASCADE"), index=True
    )
    line_id: Mapped[str] = mapped_column(String(16))  # "L1", referred to by removals
    description: Mapped[str] = mapped_column(Text)
    net: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    vat: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    betterment: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    # Where the line was read; empty for a line that was typed in. ``box`` is a rectangle
    # [left, top, right, bottom] in fractions of the page, so it fits a picture of any size.
    file_id: Mapped[int | None] = mapped_column(
        ForeignKey("claim_file.id", ondelete="SET NULL"), nullable=True
    )
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    box: Mapped[list[float] | None] = mapped_column(ARRAY(Double), nullable=True)


class ClaimJob(Base):
    """The job table: work for the worker, a simple queue inside PostgreSQL.

    The API inserts a row; the worker takes the oldest queued row with
    ``FOR UPDATE SKIP LOCKED``, so two workers never take the same job. Decision 5 in
    docs/decisions says why this is not a message broker.
    """

    __tablename__ = "claim_job"
    __table_args__ = (
        # continue: run again from the last finished step (a person's retry)
        CheckConstraint("kind IN ('start', 'resume', 'continue')", name="ck_job_kind"),
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="ck_job_status"),
        Index("ix_claim_job_queued", "id", postgresql_where=text("status = 'queued'")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("claim.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict, server_default="{}")
    status: Mapped[str] = mapped_column(String(16), default="queued", server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # A failed job waits before its next attempt (30 s, then 60 s), so a model that is
    # still starting up gets time.
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Recommendation(Base):
    """What the agents propose, shown to the person who decides. A new version is added
    after every assessment; a decision must name the version it was made on."""

    __tablename__ = "recommendation"
    __table_args__ = (UniqueConstraint("claim_id", "version", name="uq_recommendation_version"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("claim.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    coverage: Mapped[dict[str, object]] = mapped_column(JSONB)
    # "covered", "not_covered" or "unclear", copied out of ``coverage`` by PostgreSQL itself.
    # The dashboards may read this and not the explanation next to it (grafana_user.py).
    answer: Mapped[str | None] = mapped_column(
        Text, Computed("coverage ->> 'answer'", persisted=True)
    )
    fraud: Mapped[dict[str, object]] = mapped_column(JSONB)
    payout: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    problems: Mapped[list[object]] = mapped_column(JSONB)
    decided_by_role: Mapped[str] = mapped_column(String(16))  # handler or team_lead
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Decision(Base):
    """A decision by a person. The amount is recalculated by code, never typed."""

    __tablename__ = "decision"
    __table_args__ = (
        CheckConstraint("action IN ('approve', 'reject', 'change')", name="ck_decision_action"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("claim.id", ondelete="CASCADE"), index=True
    )
    recommendation_version: Mapped[int] = mapped_column(Integer)
    user_name: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(16))
    reason_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    removed_line_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String(16)), default=list, server_default="{}"
    )
    cover_type: Mapped[str | None] = mapped_column(String(32), nullable=True)  # with "change"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditEvent(Base):
    """Permanent history: rows are only added. A database trigger refuses UPDATE and
    DELETE, so not even a bug in the code can rewrite history.

    No foreign key to ``claim`` on purpose: claim files are deleted after 90 days, the
    audit log is kept, with IDs only (see the plan, "Data kept"). So ``detail`` may only
    have the keys below. They hold IDs, versions, counts and fixed codes, never text that a
    person or a model wrote. A new key needs a migration, on purpose.
    """

    __tablename__ = "audit_event"
    __table_args__ = (
        CheckConstraint(
            "detail - ARRAY['cover_type', 'error_type', 'file_id', 'interrupt_id', 'job_id',"
            " 'kind', 'lines', 'missing', 'pages', 'prompt_version', 'reason_code',"
            " 'recommendation_version', 'removed_line_ids', 'role', 'status',"
            " 'wording_version'] = '{}'::jsonb",
            name="ck_audit_ids_only",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(index=True)
    actor: Mapped[str] = mapped_column(String(64))  # "worker", "customer:CUS-001"
    action: Mapped[str] = mapped_column(String(64))  # a step name or an API action
    detail: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# --- Files and model calls ------------------------------------------------------------


class ClaimFile(Base):
    """An uploaded document or photo. The file itself is in a Docker volume, at
    ``storage_path`` (see claims_documents/storage.py); this row has what was read from it."""

    __tablename__ = "claim_file"
    __table_args__ = (
        UniqueConstraint("claim_id", "sha256", name="uq_claim_file_content"),
        CheckConstraint(
            "(content IS NULL) <> (storage_path IS NULL)", name="ck_claim_file_one_place"
        ),
        CheckConstraint(
            "read_status IN ('waiting', 'read', 'failed')", name="ck_claim_file_read_status"
        ),
        Index("ix_claim_file_photo_hash", "photo_hash"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("claim.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32))  # repair_estimate, police_report, ...
    file_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    page_count: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))  # the same file twice is refused
    text: Mapped[str] = mapped_column(Text)  # what a person can read in it; empty for a photo
    storage_path: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Files from before migration 0009 are still here, and not in the volume.
    content: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)

    # The API reads digital PDFs at the upload. The worker does the rest after the claim is
    # submitted (scans, photos, facts), and then sets "read" or "failed".
    read_status: Mapped[str] = mapped_column(
        String(16), default="waiting", server_default="waiting"
    )
    read_by: Mapped[str | None] = mapped_column(String(64), nullable=True)  # pdfplumber, docling
    read_note: Mapped[str | None] = mapped_column(Text, nullable=True)  # why it failed
    # Hidden instructions that were found: [{"found_by": ..., "quote": ...}]. Staff only.
    warnings: Mapped[list[object]] = mapped_column(JSONB, default=list, server_default="[]")

    # Photos only: the camera's date, the fingerprint (claims_documents/images.py), and what
    # the vision model saw.
    taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    photo_hash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    photo: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClaimFact(Base):
    """A fact that a document states, with the exact words and their place on the page, so a
    person can check it with one click. Written by the worker."""

    __tablename__ = "claim_fact"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("claim.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[int] = mapped_column(ForeignKey("claim_file.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(32))  # vehicle_registration, report_number, ...
    value: Mapped[str] = mapped_column(Text)
    quote: Mapped[str] = mapped_column(Text)
    page: Mapped[int] = mapped_column(Integer)
    box: Mapped[list[float] | None] = mapped_column(ARRAY(Double), nullable=True)


class AgentRun(Base):
    """One model call: which step, which model, tokens, time and cost. Written by the worker."""

    __tablename__ = "agent_run"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    claim_id: Mapped[uuid.UUID] = mapped_column(index=True)
    step: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(128))
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer)
    ok: Mapped[bool] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # US dollars, six decimals: one call costs far less than a cent. Null: no known price.
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
