"""Stable diagnostics safe to persist and display for provider failures."""

import logging
from enum import StrEnum
from typing import Literal

_ERRORS = {
    "plan": "SYNC_PLAN_FAILED",
    "fetch": "SYNC_FETCH_FAILED",
    "publish": "SYNC_PUBLISH_FAILED",
}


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


def sync_failure(stage: Literal["plan", "fetch", "publish"], error: Exception) -> str:
    code = (
        error.code.value if isinstance(error, MarketValidationError) else _ERRORS[stage]
    )
    logging.getLogger(__name__).warning("%s (%s)", code, type(error).__name__)
    return code


def public_sync_error(value: object) -> str | None:
    if value is None:
        return None
    return (
        str(value) if value in (*_ERRORS.values(), *ValidationCode) else "SYNC_FAILED"
    )
