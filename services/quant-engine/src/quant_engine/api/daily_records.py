"""Inspect one security's stored bars without adjusting or filling any prices."""

from datetime import date, datetime, timedelta, timezone

import polars as pl

from quant_engine.api.errors import ApiError
from quant_engine.api.response_schemas import DailyRecordValues
from quant_engine.data.store import ParquetStore

# Bound both the partition scan and the calendar expansion, including empty stores.
MAX_DAYS = 3660
_SHANGHAI = timezone(timedelta(hours=8))


def daily_records(
    store: ParquetStore, ts_code: str, start: date, end: date
) -> dict[str, object]:
    span = (end - start).days + 1
    if not 1 <= span <= MAX_DAYS:
        raise ApiError(400, "INVALID_ARGUMENT", f"Expected 1 to {MAX_DAYS} days")

    with store.read_snapshot() as read:
        metadata = (
            read.scan("stock_basic")
            .filter(pl.col("ts_code") == ts_code)
            .select("name", "list_date", "delist_date", "is_delisted")
            .collect()
        )
        frame = (
            read.scan("daily_bars", start=start, end=end)
            .filter(pl.col("ts_code") == ts_code)
            .select("trade_date", "is_suspended", *DailyRecordValues.model_fields)
            .collect()
        )
        if metadata.is_empty() and frame.is_empty():
            raise ApiError(404, "RESOURCE_NOT_FOUND", "No local security or bars")
        sessions = set(read("trade_calendar")["trade_date"].drop_nulls().to_list())

    profile = {} if metadata.is_empty() else metadata.row(0, named=True)
    listed, delisted = profile.get("list_date"), profile.get("delist_date")
    first, last = min(sessions, default=None), max(sessions, default=None)
    today = datetime.now(_SHANGHAI).date()
    bars = {}
    for row in frame.iter_rows(named=True):
        day = row.pop("trade_date")
        flag = row.pop("is_suspended")
        bars[day] = {
            "date": day,
            "status": "SUSPENSION_FLAG" if flag else "RECORDED",
            "bar": row,
        }
    if len(bars) != frame.height:
        raise ApiError(
            409, "CONFLICT", "Duplicate local bars for one security and date"
        )

    def absent_status(day: date) -> str:
        if listed and day < listed:
            return "NOT_LISTED"
        if delisted and day >= delisted:
            return "DELISTED"
        if day not in sessions:
            # Calendars contain only open dates, not explicit holiday records.
            # A weekday gap may instead be missing calendar coverage.
            if first and last and first < day < last and day.weekday() >= 5:
                return "NON_TRADING"
            return "CALENDAR_UNKNOWN"
        if not listed or (profile.get("is_delisted") and not delisted):
            return "LISTING_UNKNOWN"
        if day >= today:
            return "PENDING"
        return "MISSING"

    days = (end - timedelta(days=i) for i in range(span))
    return {
        "ts_code": ts_code,
        "name": profile.get("name"),
        "items": [
            bars.get(day) or {"date": day, "status": absent_status(day), "bar": None}
            for day in days
        ],
    }
