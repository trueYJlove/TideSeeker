"""Build versioned financial reports and join only information known on a date."""

from bisect import bisect_right
from collections.abc import Iterable
from datetime import date

import polars as pl

from quant_engine.data.base import Row, Value, as_date, number, required_date
from quant_engine.data.sync_errors import (
    DisclosureTimelineError,
    MarketValidationError,
    ValidationCode,
)

_QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))
_REPORT_TYPES = ("Q1", "H1", "Q3", "FY")


def report_type(period: date) -> str:
    return _REPORT_TYPES[_QUARTER_ENDS.index((period.month, period.day))]


def _announcement_day(period: date, announcement: date | None) -> date:
    if announcement is not None:
        return announcement
    deadline = {3: (5, 1), 6: (9, 1), 9: (11, 1), 12: (5, 1)}[period.month]
    return date(period.year + int(period.month == 12), *deadline)


def _validate_timeline(
    period: date, announcement: date | None, effective: date
) -> None:
    # Imported and legacy reports must obey the same chronology as new disclosures.
    announced = _announcement_day(period, announcement)
    if announced < period:
        raise DisclosureTimelineError("Announcement precedes the report period")
    if effective <= announced:
        raise DisclosureTimelineError("The effective date must follow announcement")


def effective_date(
    period: date, announcement: date | None, calendar: tuple[date, ...]
) -> date | None:
    announcement = _announcement_day(period, announcement)
    if not calendar or announcement < calendar[0]:
        raise MarketValidationError(
            ValidationCode.CALENDAR,
            f"Trading calendar does not cover announcement {announcement}",
        )
    index = bisect_right(calendar, announcement)
    return calendar[index] if index < len(calendar) else None


def _opening_provenance(period: date, row: Row, versions: dict[date, Row]) -> Row:
    if "equity_begin_is_derived" in row and row["equity_begin_is_derived"] is None:
        begin = row.get("equity_begin")
        annual = versions.get(date(period.year - 1, 12, 31), {})
        if begin is None or begin != annual.get("equity_end"):
            return dict(row, equity_begin_is_derived=begin is None)
    return row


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
    derived = row.get("equity_begin_is_derived", begin is None)
    if begin is None or derived:
        begin = previous_fy.get("equity_end")
    elif derived is None and previous_fy.get("equity_end") != begin:
        # A legacy opening equal to the annual equity at publication could
        # have been either disclosed or inferred. A restatement separates
        # those outcomes, so ROE is unavailable until disclosures are rebuilt.
        begin = None
    return dict(
        row,
        net_profit_ttm=ttm,
        net_profit_cum_ly=prior_year,
        equity_begin=begin,
        equity_begin_is_derived=derived,
    )


def _same_disclosure(left: Row, right: Row) -> bool:
    def opening(row: Row) -> Value:
        return None if row.get("equity_begin_is_derived") else row.get("equity_begin")

    if any(
        left.get(field) != right.get(field)
        for field in ("equity_end", "net_profit_cum", "net_profit_quarter")
    ):
        return False
    # A legacy replay cannot establish provenance if its persisted opening already
    # combines raw and inferred values. Keep the original on a compatible replay.
    return opening(left) == opening(right) or (
        "equity_begin_is_derived" in left
        and left["equity_begin_is_derived"] is None
        and right.get("equity_begin") is None
    )


def build_financial_pit(
    incoming: Iterable[Row],
    history: Iterable[Row],
    calendar: tuple[date, ...],
    *,
    history_start: date | None = None,
    sample_end: date | None = None,
) -> list[Row]:
    """Replay report announcements in visible order and retain earlier versions."""
    events: dict[tuple[str, date, date | None, int | None], Row] = {}

    def add(row: Row) -> None:
        period = required_date(row["report_period"])
        ann = as_date(row.get("ann_date"))
        _validate_timeline(period, ann, required_date(row["effective_date"]))
        seq = row.get("revision_seq")
        if seq is not None and (type(seq) is not int or seq < 0):
            raise ValueError("Financial revision_seq must be a nonnegative integer")
        key = (str(row["ts_code"]), period, ann, seq)
        old = events.get(key)
        if old is not None and not _same_disclosure(old, row):
            raise MarketValidationError(
                ValidationCode.DISCLOSURE,
                f"Conflicting financial disclosures without unique order: {key}",
            )
        events.setdefault(key, row)

    for row in history:
        add(row)
    for row in incoming:
        period = required_date(row["report_period"])
        ann = as_date(row.get("ann_date"))
        announced = _announcement_day(period, ann)
        if history_start is not None and announced < history_start:
            continue
        if sample_end is not None and announced >= sample_end:
            continue
        available = effective_date(period, ann, calendar)
        if available is None:
            if sample_end is not None:
                raise ValueError(
                    f"Missing trading session after announcement {announced}"
                )
            continue
        if sample_end is not None and available > sample_end:
            continue
        add(
            dict(
                row,
                report_type=report_type(period),
                effective_date=available.isoformat(),
                is_statutory_fallback=ann is None,
            )
        )

    groups: dict[tuple[str, date, date | None], set[int | None]] = {}
    for code, period, ann, seq in events:
        groups.setdefault((code, period, ann), set()).add(seq)
    for key, sequences in groups.items():
        if len(sequences) > 1 and None in sequences:
            raise ValueError(
                f"Financial disclosures lack a common revision order: {key}"
            )

    result: list[Row] = []
    versions: dict[date, Row] = {}
    quarters: dict[date, float] = {}
    symbol = ""
    for event in sorted(
        events.values(),
        key=lambda row: (
            str(row["ts_code"]),
            required_date(row["effective_date"]),
            required_date(row["report_period"]),
            as_date(row.get("ann_date")) or date.min,
            int(row.get("revision_seq") or 0),
        ),
    ):
        code, period = str(event["ts_code"]), required_date(event["report_period"])
        if code != symbol:
            versions.clear()
            quarters.clear()
            symbol = code
        row = _opening_provenance(period, event, versions)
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


def _validate_timeline_frame(financial: pl.DataFrame) -> None:
    """Vectorized equivalent of _validate_timeline over a financial DataFrame."""
    month = pl.col("report_period").dt.month()
    year = pl.col("report_period").dt.year()
    statutory = (
        pl.when(month == 3)
        .then(pl.date(year, 5, 1))
        .when(month == 6)
        .then(pl.date(year, 9, 1))
        .when(month == 9)
        .then(pl.date(year, 11, 1))
        .when(month == 12)
        .then(pl.date(year + 1, 5, 1))
    )
    announced = pl.coalesce(pl.col("ann_date"), statutory)
    checks = financial.select(
        announced.is_null().any().alias("_bad_period"),
        (announced < pl.col("report_period")).any().alias("_before_period"),
        (pl.col("effective_date") <= announced).any().alias("_not_after_ann"),
    ).row(0)
    bad_period, before_period, not_after_ann = checks
    if bad_period:
        for raw in financial.select(
            "report_period", "ann_date", "effective_date"
        ).iter_rows():
            _validate_timeline(raw[0], raw[1], raw[2])
    if before_period:
        raise DisclosureTimelineError("Announcement precedes the report period")
    if not_after_ann:
        raise DisclosureTimelineError("The effective date must follow announcement")


def _replay_visible_snapshots(ordered: pl.DataFrame) -> pl.DataFrame:
    """Exact row-by-row replay for restated or legacy-provenance tickers."""
    snapshots: dict[tuple[str, date], Row] = {}
    versions: dict[date, Row] = {}
    symbol = ""
    for raw in ordered.iter_rows(named=True):
        code, day, period = raw["ts_code"], raw["effective_date"], raw["report_period"]
        if code != symbol:
            versions.clear()
            symbol = code
        versions[period] = _opening_provenance(period, raw, versions)
        latest = max(versions)
        snapshots[(code, day)] = dict(
            _rollup(latest, versions[latest], versions), effective_date=day
        )
    if not snapshots:
        return ordered.clear()
    return pl.DataFrame(
        list(snapshots.values()), schema=ordered.schema, strict=False
    )


def _vectorized_visible_snapshots(ordered: pl.DataFrame) -> pl.DataFrame:
    """Pure-Polars visible snapshot builder for monotonic, non-restated tickers."""
    cols = set(ordered.columns)
    schema = ordered.schema
    month = pl.col("report_period").dt.month()
    year = pl.col("report_period").dt.year()
    day = pl.col("report_period").dt.day()
    clean_cum = (
        pl.when(pl.col("net_profit_cum").cast(pl.Float64).is_finite())
        .then(pl.col("net_profit_cum").cast(pl.Float64))
        .otherwise(None)
        if "net_profit_cum" in cols
        else pl.lit(None, dtype=pl.Float64)
    )
    work = ordered.with_columns(
        _clean_cum=clean_cum,
        _prev_fy_period=pl.date(year - 1, 12, 31),
        _prev_yr_period=pl.date(year - 1, month, day),
    )
    # Each (ts_code, report_period) is unique on the vectorized fast path, so
    # earlier fiscal periods are strictly <= the current row's effective_date.
    fy_select: list[pl.Expr] = [
        pl.col("ts_code"),
        pl.col("report_period").alias("_prev_fy_period"),
        pl.col("_clean_cum").alias("_prev_fy_profit"),
    ]
    if "equity_end" in cols:
        fy_select.append(pl.col("equity_end").alias("_prev_fy_equity_end"))
    fy_lookup = work.filter(month == 12).select(fy_select)
    ly_lookup = work.select(
        pl.col("ts_code"),
        pl.col("report_period").alias("_prev_yr_period"),
        pl.col("_clean_cum").alias("_prior_yr_profit"),
    )
    work = work.join(
        fy_lookup, on=["ts_code", "_prev_fy_period"], how="left", validate="m:1"
    ).join(
        ly_lookup, on=["ts_code", "_prev_yr_period"], how="left", validate="m:1"
    )
    updates: list[pl.Expr] = []
    if "net_profit_ttm" in cols:
        updates.append(
            pl.when(month == 12)
            .then(pl.col("_clean_cum"))
            .when(
                pl.col("_clean_cum").is_not_null()
                & pl.col("_prev_fy_profit").is_not_null()
                & pl.col("_prior_yr_profit").is_not_null()
            )
            .then(
                pl.col("_clean_cum")
                + pl.col("_prev_fy_profit")
                - pl.col("_prior_yr_profit")
            )
            .otherwise(None)
            .alias("net_profit_ttm")
        )
    if "net_profit_cum_ly" in cols:
        updates.append(pl.col("_prior_yr_profit").alias("net_profit_cum_ly"))
    if "equity_begin" in cols and "equity_end" in cols:
        needs_fill = (
            pl.col("equity_begin").is_null() | pl.col("equity_begin_is_derived")
            if "equity_begin_is_derived" in cols
            else pl.col("equity_begin").is_null()
        )
        updates.append(
            pl.when(needs_fill)
            .then(pl.col("_prev_fy_equity_end"))
            .otherwise(pl.col("equity_begin"))
            .alias("equity_begin")
        )
    if "equity_begin_is_derived" in cols and "equity_begin" in cols:
        # Leave explicit False/True untouched; already filtered out None above.
        pass
    elif "equity_begin_is_derived" in cols:
        updates.append(pl.lit(True, dtype=pl.Boolean).alias("equity_begin_is_derived"))
    if updates:
        work = work.with_columns(updates)
    return (
        work.unique(
            subset=["ts_code", "effective_date"],
            keep="last",
            maintain_order=True,
        )
        .select(list(schema.keys()))
        .cast(schema)
    )


def join_financial_asof(daily: pl.DataFrame, financial: pl.DataFrame) -> pl.DataFrame:
    """Use the latest visible fiscal period, including visible input corrections."""
    if financial.is_empty():
        return daily.sort(["trade_date", "ts_code"]).join_asof(
            financial.clear(),
            left_on="trade_date",
            right_on="effective_date",
            by="ts_code",
            strategy="backward",
            check_sortedness=False,
        )

    _validate_timeline_frame(financial)

    order = ["ts_code", "effective_date", "report_period", "ann_date"]
    if "revision_seq" in financial.columns:
        order.append("revision_seq")
    ordered = financial.sort(order)

    needs_replay = (
        pl.col("report_period") < pl.col("report_period").cum_max().over("ts_code")
    ) | (pl.col("report_period").count().over(["ts_code", "report_period"]) > 1)
    if "equity_begin_is_derived" in ordered.columns:
        needs_replay = needs_replay | pl.col("equity_begin_is_derived").is_null()

    replay_codes = (
        ordered.filter(needs_replay).select("ts_code").unique()["ts_code"].to_list()
    )
    if not replay_codes:
        visible = _vectorized_visible_snapshots(ordered)
    elif len(replay_codes) == ordered["ts_code"].n_unique():
        visible = _replay_visible_snapshots(ordered)
    else:
        replay_set = pl.col("ts_code").is_in(replay_codes)
        fast_visible = _vectorized_visible_snapshots(ordered.filter(~replay_set))
        replay_visible = _replay_visible_snapshots(ordered.filter(replay_set))
        visible = pl.concat([fast_visible, replay_visible])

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
