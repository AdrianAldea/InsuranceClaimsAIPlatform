"""Request and response shapes.

Pydantic validates data when an object is created, so an invalid request never reaches
an endpoint: FastAPI answers 422 with the reasons. This replaces FluentValidation.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from claims_api.auth import Role
from claims_api.models import ClaimStatus


def _no_nul(value: str) -> str:
    """PostgreSQL text cannot hold the NUL character; refuse it with a 422, not a 500."""
    if "\x00" in value:
        raise ValueError("text must not contain NUL characters")
    return value


# A str that PostgreSQL can store. Used for every free-text field a person types.
Text = Annotated[str, AfterValidator(_no_nul)]

Amount = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
DocumentType = Literal[
    "police_report", "repair_estimate", "photos", "accident_report", "invoice", "other"
]

# Customers never see internal statuses, so a claim under fraud review does not tip
# anyone off (requirement F12).
CUSTOMER_STATUS = {
    ClaimStatus.DRAFT: "Draft",
    ClaimStatus.SUBMITTED: "Being assessed",
    ClaimStatus.IN_PROGRESS: "Being assessed",
    ClaimStatus.READY_FOR_DECISION: "Being assessed",
    ClaimStatus.WITH_SPECIALIST: "Being assessed",
    ClaimStatus.NEEDS_ATTENTION: "Being assessed",
    ClaimStatus.WAITING_FOR_CUSTOMER: "We need something from you",
    ClaimStatus.APPROVED: "Approved",
    ClaimStatus.REJECTED: "Decision made, see letter",
    ClaimStatus.WITHDRAWN: "Closed",
    ClaimStatus.CLOSED: "Closed",
}


class EstimateLineIn(BaseModel):
    """One line of a repair estimate, typed in or read from a PDF."""

    line_id: str = Field(pattern=r"^L[0-9]{1,3}$", examples=["L1"])
    description: Text = Field(min_length=2, max_length=500)
    net: Amount
    vat: Amount = Decimal("0")
    betterment: Amount = Decimal("0")

    @model_validator(mode="after")
    def betterment_within_net(self) -> EstimateLineIn:
        # Betterment is the part of the net amount the customer pays; it cannot exceed it.
        if self.betterment > self.net:
            raise ValueError("betterment cannot be more than the net amount")
        return self


class EstimateLineRead(BaseModel):
    """A stored estimate line. It repeats none of the limits above: a line saved before a
    limit existed must stay readable, or the whole claim page fails."""

    model_config = ConfigDict(from_attributes=True)

    line_id: str
    description: str
    net: Decimal
    vat: Decimal
    betterment: Decimal


def _unique_line_ids(value: list[EstimateLineIn]) -> list[EstimateLineIn]:
    ids = [line.line_id for line in value]
    if len(ids) != len(set(ids)):
        raise ValueError("estimate line ids must be unique")
    return value


EstimateIn = Annotated[
    list[EstimateLineIn],
    Field(default_factory=list, max_length=200),
    AfterValidator(_unique_line_ids),
]


class ClaimCreate(BaseModel):
    """What a customer sends to open a draft claim."""

    policy_number: Text = Field(min_length=3, max_length=32, examples=["POL-2026-0042"])
    incident_date: date = Field(examples=["2026-11-14"])
    description: Text = Field(min_length=10, max_length=5000)
    # 0.00 is allowed for a draft whose estimate comes as a PDF: the upload sets the amount
    # from the PDF's total, and a claim with no amount cannot be submitted.
    amount_claimed: Amount = Field(examples=["1840.00"])
    documents: list[DocumentType] = Field(default_factory=list)
    estimate: EstimateIn

    @field_validator("incident_date")
    @classmethod
    def not_in_the_future(cls, value: date) -> date:
        # date.today() uses the server clock; good enough for a date without a time.
        if value > date.today():  # noqa: DTZ011
            raise ValueError("the incident date cannot be in the future")
        return value


class ClaimRead(BaseModel):
    """What the API returns for a claim."""

    # from_attributes lets Pydantic read a SQLAlchemy object, like AutoMapper would.
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reference: str
    status: ClaimStatus
    policy_number: str
    incident_date: date
    description: str
    amount_claimed: Decimal
    documents: list[str]
    amount_approved: Decimal | None = None
    decision_letter: str | None = None
    created_at: datetime
    updated_at: datetime

    question: list[str] | None = None  # what the customer was asked for, while waiting
    last_error: str | None = None  # why the worker gave up, while the claim needs attention

    @computed_field  # type: ignore[prop-decorator]
    @property
    def customer_status(self) -> str:
        return CUSTOMER_STATUS[self.status]


class CustomerClaimRead(BaseModel):
    """What a customer sees: no internal status, so a claim under fraud review looks like
    any other claim being assessed (requirement F12)."""

    id: uuid.UUID
    reference: str
    customer_status: str
    policy_number: str
    incident_date: date
    description: str
    amount_claimed: Decimal
    documents: list[str]
    amount_approved: Decimal | None = None
    decision_letter: str | None = None
    question: list[str] | None = None
    created_at: datetime


class FileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    file_name: str
    size_bytes: int
    page_count: int
    sha256: str
    created_at: datetime


class AgentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    step: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    duration_ms: int
    ok: bool
    error: str | None
    created_at: datetime


class AnswersIn(BaseModel):
    """The customer's reply to a question from the workflow."""

    text: Text = Field(min_length=1, max_length=5000)
    documents: list[DocumentType] = Field(default_factory=list)
    estimate: EstimateIn


class SpecialistIn(BaseModel):
    finding: Literal["clear", "suspicious"]
    notes: Text = Field(default="", max_length=5000)


ReasonCode = Literal["wrong_clause", "missed_exclusion", "wrong_amount", "missing_fact", "other"]
# What happened to the car: it sets the limit and the excess of the payout. The same values
# as in claims_worker/rules/cover_types.py; a worker test compares the two.
CoverType = Literal[
    "collision", "parked", "weather", "theft_of_parts", "glass_repair", "glass_replacement"
]


class DecisionIn(BaseModel):
    """A person's decision. "change" means choosing which lines are not paid, and correcting
    the cover type if needed; code then recalculates the amount. There is no field for typing
    an amount, and none for the user or role: the API takes those from the signed-in user."""

    recommendation_version: int = Field(ge=1)
    action: Literal["approve", "reject", "change"]
    reason_code: ReasonCode | None = None
    reason: Text = Field(default="", max_length=5000)
    removed_line_ids: list[str] = Field(default_factory=list)
    cover_type: CoverType | None = None  # None: keep the agents' cover type

    @model_validator(mode="after")
    def reasons_where_needed(self) -> DecisionIn:
        if self.action in ("reject", "change") and (not self.reason_code or not self.reason):
            raise ValueError("a rejection or a change needs a reason_code and a reason")
        if self.action != "change" and self.removed_line_ids:
            raise ValueError("removed_line_ids is only used with action 'change'")
        if self.action != "change" and self.cover_type:
            raise ValueError("cover_type is only used with action 'change'")
        return self


class RecommendationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    coverage: dict[str, Any]
    fraud: dict[str, Any]
    payout: dict[str, Any] | None
    problems: list[Any]
    decided_by_role: str
    created_at: datetime


class MeRead(BaseModel):
    """The signed-in person."""

    name: str
    full_name: str
    role: Role
    policies: list[str]


class AuditEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor: str  # stored with the user's id, shown with the name (claim_service.actor_names)
    action: str
    detail: dict[str, Any]
    created_at: datetime


class ClauseRead(BaseModel):
    """One policy clause as the handler reads it, next to the agent's quote."""

    model_config = ConfigDict(from_attributes=True)

    clause_no: str
    title: str
    kind: str
    section: str
    body: str
