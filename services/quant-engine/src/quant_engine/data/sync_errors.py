"""Stable diagnostics safe to persist and display for provider failures."""

import logging
from enum import StrEnum
from typing import Literal

_ERRORS = {
    "plan": "SYNC_PLAN_FAILED",
    "fetch": "SYNC_FETCH_FAILED",
    "publish": "SYNC_PUBLISH_FAILED",
}


class TransientCode(StrEnum):
    RATE_LIMITED = "SYNC_RATE_LIMITED"
    DISCONNECTED = "SYNC_DISCONNECTED"


class ValidationCode(StrEnum):
    PRICE = "SYNC_INVALID_PRICE"
    UNITS = "SYNC_INVALID_UNITS"
    ADJUSTMENT = "SYNC_ADJUSTMENT_DISCONTINUITY"
    CALENDAR = "SYNC_CALENDAR_INCOMPLETE"
    DISCLOSURE = "SYNC_DISCLOSURE_CONFLICT"


class MarketValidationError(ValueError):
    def __init__(self, code: ValidationCode, detail: str) -> None:
        super().__init__(detail)
        self.code = code


class DisclosureTimelineError(MarketValidationError):
    public_message = (
        "Invalid disclosure timeline. Check the source dates and rebuild "
        "financial data from verified disclosures."
    )

    def __init__(self, detail: str) -> None:
        super().__init__(ValidationCode.DISCLOSURE, detail)


def sync_failure(stage: Literal["plan", "fetch", "publish"], error: Exception) -> str:
    if isinstance(error, MarketValidationError):
        code = error.code.value
    elif bool(getattr(error, "limited", False)):
        code = TransientCode.RATE_LIMITED.value
    elif bool(getattr(error, "disconnected", False)):
        code = TransientCode.DISCONNECTED.value
    else:
        code = _ERRORS[stage]
    logging.getLogger(__name__).warning("%s (%s)", code, type(error).__name__)
    return code


def public_sync_error(value: object) -> str | None:
    if value is None:
        return None
    return (
        str(value)
        if value in (*_ERRORS.values(), *ValidationCode, *TransientCode)
        else "SYNC_FAILED"
    )
