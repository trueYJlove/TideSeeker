"""Stable diagnostics safe to persist and display for provider failures."""

import logging
from datetime import date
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
    REPAIR_MISMATCH = "SYNC_REPAIR_EVIDENCE_MISMATCH"
    CALENDAR = "SYNC_CALENDAR_INCOMPLETE"
    DISCLOSURE = "SYNC_DISCLOSURE_CONFLICT"


class MarketValidationError(ValueError):
    def __init__(
        self,
        code: ValidationCode,
        detail: str,
        *,
        trade_date: date | None = None,
        check: Literal["ohlc", "amount_volume", "adjustment", "repair_evidence"]
        | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.trade_date = trade_date
        self.check = check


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


_CHECKS = frozenset({"ohlc", "amount_volume", "adjustment", "repair_evidence"})


def persisted_sync_error(
    code: str | None,
    trade_date: str | None,
    check: str | None,
) -> str | None:
    """Keep diagnostics in the existing field, with no free-form provider text."""
    if code is not None and trade_date is not None and check in _CHECKS:
        return f"{code}|{trade_date}|{check}"
    return code


def public_sync_diagnostic(value: object) -> dict[str, str | None]:
    diagnostic: dict[str, str | None] = {"error_date": None, "error_check": None}
    if not isinstance(value, str):
        return diagnostic
    fields = value.split("|")
    if len(fields) == 3 and fields[0] in tuple(ValidationCode) and fields[2] in _CHECKS:
        try:
            diagnostic["error_date"] = date.fromisoformat(fields[1]).isoformat()
            diagnostic["error_check"] = fields[2]
        except ValueError:
            pass
    return diagnostic


def public_sync_error(value: object) -> str | None:
    if value is None:
        return None
    code = str(value).split("|", 1)[0]
    return (
        code
        if code in (*_ERRORS.values(), *ValidationCode, *TransientCode)
        else "SYNC_FAILED"
    )
