"""Conservative comparison of assertions against confirmed source metadata."""

from datetime import date, datetime
from typing import Literal

from pydantic import Field, ValidationError, model_validator

from .auth import StrictModel


class ConfirmedApplicability(StrictModel):
    region: str = Field(pattern=r"^[A-Z]{2}$")
    published_on: date
    starts_on: date
    ends_on: date
    unit: str
    currency: str | None
    version: str | int
    basis: str = Field(min_length=1, max_length=150)

    @model_validator(mode="after")
    def ordered_period(self):
        if self.starts_on > self.ends_on:
            raise ValueError("contradictory period")
        return self


Status = Literal["CONFIRMED", "MISMATCH", "INSUFFICIENT_DATA"]


def applicability(proposal, source, *, period_end=None) -> tuple[Status, str]:
    metadata = source.get("confirmed_applicability")
    if metadata is None or not proposal.get("region") or not proposal.get("applicable_on"):
        return "INSUFFICIENT_DATA", "MISSING_APPLICABILITY"
    try:
        confirmed = ConfirmedApplicability.model_validate(metadata)
        target = date.fromisoformat(proposal["applicable_on"])
        target_end = date.fromisoformat(period_end) if period_end else target
        if target_end < target:
            raise ValueError("contradictory requested period")
        retrieved_at = source.get("retrieved_at")
        if retrieved_at:
            retrieved = (
                retrieved_at if isinstance(retrieved_at, datetime)
                else datetime.fromisoformat(retrieved_at)
            )
            if confirmed.published_on > retrieved.date():
                raise ValueError("publication after recorded retrieval")
    except (ValidationError, TypeError, ValueError):
        return "INSUFFICIENT_DATA", "CONTRADICTORY_APPLICABILITY"
    if confirmed.version != source.get("version"):
        return "MISMATCH", "APPLICABILITY_VERSION"
    if confirmed.region != proposal["region"]:
        return "MISMATCH", "APPLICABILITY_REGION"
    if (confirmed.unit, confirmed.currency) != (proposal.get("unit"), proposal.get("currency")):
        return "MISMATCH", "APPLICABILITY_MEASURE"
    if target_end < confirmed.starts_on or target > confirmed.ends_on:
        return "MISMATCH", "APPLICABILITY_PERIOD"
    if target < confirmed.starts_on or target_end > confirmed.ends_on:
        return "INSUFFICIENT_DATA", "APPLICABILITY_PARTIAL_OVERLAP"
    return "CONFIRMED", "CONFIRMED_APPLICABILITY"
