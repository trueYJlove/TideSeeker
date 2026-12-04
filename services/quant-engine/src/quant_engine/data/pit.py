"""Build versioned financial reports and join only information known on a date."""

from bisect import bisect_right
from collections.abc import Iterable
from datetime import date

import polars as pl

from quant_engine.data.base import Row, as_date, number, required_date

_QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))
_REPORT_TYPES = ("Q1", "H1", "Q3", "FY")


def report_type(period: date) -> str:
    return _REPORT_TYPES[_QUARTER_ENDS.index((period.month, period.day))]


def effective_date(
    period: date, announcement: date | None, calendar: tuple[date, ...]
) -> date | None:
    if announcement is None:
        deadline = {3: (5, 1), 6: (9, 1), 9: (11, 1), 12: (5, 1)}[period.month]
        announcement = date(period.year + int(period.month == 12), *deadline)
    if not calendar or announcement < calendar[0]:
        return None
    index = bisect_right(calendar, announcement)
    return calendar[index] if index < len(calendar) else None


def _rollup(period: date, row: Row, versions: dict[date, Row]) -> Row:
    current = number(row.get("net_profit_cum"))
    last_period = period.replace(year=period.year - 1)
    previous_fy = versions.get(date(period.year - 1, 12, 31), {})
    prior_year = number(versions.get(last_period, {}).get("net_profit_cum"))
    previous_annual = number(previous_fy.get("net_profit_cum"))
    if period.month == 12:
        ttm = current
    elif current is not None and previous_annual is not None and prior_year is not None:
        ttm = current + previous_annual - prior_year
    else:
        ttm = None
    begin = row.get("equity_begin")
    if begin is None:
        begin = previous_fy.get("equity_end")
    return dict(
        row, net_profit_ttm=ttm, net_profit_cum_ly=prior_year, equity_begin=begin
    )


def build_financial_pit(
    incoming: Iterable[Row], history: Iterable[Row], calendar: tuple[date, ...]
) -> list[Row]:
    """Replay report announcements in visible order and retain earlier versions."""
    events: dict[tuple[str, date, date, date | None], Row] = {}
    for row in history:
        key = (
            str(row["ts_code"]),
            required_date(row["report_period"]),
            required_date(row["effective_date"]),
            as_date(row.get("ann_date")),
        )
        events[key] = row
    new_events: dict[tuple[str, date, date, date | None], Row] = {}
    for row in incoming:
        period = required_date(row["report_period"])
        ann = as_date(row.get("ann_date"))
        available = effective_date(period, ann, calendar)
        if available is None:
            continue
        key = (str(row["ts_code"]), period, available, ann)
        stamped = dict(
            row,
            report_type=report_type(period),
            effective_date=available.isoformat(),
            is_statutory_fallback=ann is None,
        )
        if key in new_events and new_events[key] != stamped:
            raise ValueError(
                f"Conflicting report versions with the same announcement: {key}"
            )
        new_events[key] = stamped

    # Preserve the values first published for each announcement date.
    for key, row in new_events.items():
        events.setdefault(key, row)

    result: list[Row] = []
    versions: dict[date, Row] = {}
    quarters: dict[date, float] = {}
    symbol = ""
    for code, period, available, ann in sorted(
        events, key=lambda item: (item[0], item[2], item[1], item[3] or date.min)
    ):
        if code != symbol:
            versions.clear()
            quarters.clear()
            symbol = code
        row = events[(code, period, available, ann)]
        quarter = number(row.get("net_profit_quarter"))
        if quarter is not None:
            quarters[period] = quarter
            ends = [
                date(period.year, month, day)
                for month, day in _QUARTER_ENDS
                if month <= period.month
            ]
            cumulative = (
                sum(quarters[end] for end in ends)
                if all(end in quarters for end in ends)
                else None
            )
            row = dict(row, net_profit_cum=cumulative)
        else:
            current = number(row.get("net_profit_cum"))
            trailing = (
                versions.get(
                    date(period.year, *_QUARTER_ENDS[period.month // 3 - 2]), {}
                )
                if period.month > 3
                else {}
            )
            prior = 0.0 if period.month == 3 else number(trailing.get("net_profit_cum"))
            if current is not None and prior is not None:
                quarters[period] = current - prior

        versions[period] = row
        result.append(_rollup(period, row, versions))
    return result


def join_financial_asof(daily: pl.DataFrame, financial: pl.DataFrame) -> pl.DataFrame:
    """Use the latest visible fiscal period, including visible input corrections."""
    snapshots: dict[tuple[str, date], Row] = {}
    versions: dict[date, Row] = {}
    symbol = ""
    for raw in financial.sort(
        ["ts_code", "effective_date", "report_period", "ann_date"]
    ).iter_rows(named=True):
        code, day, period = raw["ts_code"], raw["effective_date"], raw["report_period"]
        if code != symbol:
            versions.clear()
            symbol = code
        versions[period] = raw
        latest = max(versions)
        snapshots[(code, day)] = dict(
            _rollup(latest, versions[latest], versions), effective_date=day
        )
    visible = pl.DataFrame(
        list(snapshots.values()), schema=financial.schema, strict=False
    )
    return daily.sort(["trade_date", "ts_code"]).join_asof(
        visible.sort(["effective_date", "ts_code"]),
        left_on="trade_date",
        right_on="effective_date",
        by="ts_code",
        strategy="backward",
        check_sortedness=False,
    )


def earnings_yield(
    net_profit_ttm: float | None, total_mv: float | None, pe_ttm: float | None
) -> float | None:
    if net_profit_ttm is not None and total_mv is not None and total_mv > 0:
        return net_profit_ttm / total_mv
    if pe_ttm is not None and pe_ttm != 0:
        return 1.0 / pe_ttm
    return None
