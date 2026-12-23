"""Late notice: clause 8.1 of both wordings asks for a report within 30 days.

The clause does not say what happens after that, so neither code nor a model may decide it. The
claim is assessed as usual, and the person who decides gets an open point.
"""

from __future__ import annotations

from datetime import date

NOTICE_CLAUSE = "8.1"
NOTICE_DAYS = 30


def late_notice(incident_date: date, reported_on: date | None) -> str | None:
    """The open point for the person who decides, or ``None`` when the report was in time."""
    days = (reported_on - incident_date).days if reported_on else 0
    if days <= NOTICE_DAYS:
        return None
    return (
        f"Reported {days} days after the incident. Clause {NOTICE_CLAUSE} asks for {NOTICE_DAYS} "
        "days and does not say what happens after that: decide if this claim can still be paid."
    )
