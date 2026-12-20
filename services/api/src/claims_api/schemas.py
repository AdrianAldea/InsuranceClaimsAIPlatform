"""Request and response shapes.

Pydantic validates data when an object is created, so an invalid request never reaches
an endpoint: FastAPI answers 422 with the reasons. This replaces FluentValidation.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from claims_api.models import ClaimStatus

Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]


class ClaimCreate(BaseModel):
    """What a customer sends to open a draft claim."""

    policy_number: str = Field(min_length=3, max_length=32, examples=["POL-2026-0042"])
    incident_date: date = Field(examples=["2026-11-14"])
    description: str = Field(min_length=10, max_length=5000)
    amount_claimed: Money = Field(examples=["1840.00"])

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
    created_at: datetime
    updated_at: datetime
