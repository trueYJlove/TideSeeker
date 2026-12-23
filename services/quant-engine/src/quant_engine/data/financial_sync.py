"""AKShare EastMoney quasi-PIT quarterly financial sync and normalization."""

import time
from collections import defaultdict
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from math import isfinite
from pathlib import Path
from typing import Any, Protocol

import polars as pl

from quant_engine.data.base import Row, Value, as_date, number
from quant_engine.data.pit import build_financial_pit
from quant_engine.data.providers._worker import AdapterWorker
from quant_engine.data.store import (
    FINANCIAL_SOURCE_AKSHARE_QUASI_PIT,
    FINANCIAL_SOURCE_KEY,
    ParquetStore,
)
from quant_engine.data.sync_state import sync_writer
from quant_engine.db.sqlite import transaction

_QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))
_QUARTER_NUM = {3: 1, 6: 2, 9: 3, 12: 4}
_MAX_DISCLOSURE_LAG_DAYS = 240
_MAX_OCF_TO_EPS = 5.0


def quarter_ends_between(start: date, end: date) -> list[date]:
    """Return all fiscal quarter-end dates within [start, end] in ascending order."""
    if end < start:
        raise ValueError("end date precedes start date")
    result: list[date] = []
    for year in range(start.year, end.year + 1):
        for month, day in _QUARTER_ENDS:
            period = date(year, month, day)
            if start <= period <= end:
                result.append(period)
    return result


def _normalize_sh_sz_code(raw: object) -> tuple[str, str] | None:
    """Return (code6, ts_code) for SH/SZ equities, dropping BSE/NEEQ codes."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if "." in text:
        digits = text.split(".", 1)[0].strip()
    else:
        digits = text
    if not digits.isdigit() or len(digits) > 6:
        return None
    code6 = digits.zfill(6)
    if code6.startswith("6"):
        return code6, f"{code6}.SH"
    if code6.startswith(("0", "3")):
        return code6, f"{code6}.SZ"
    return None


class _QueryWorker(Protocol):
    def query(self, api: str, **params: str | int) -> list[Row]: ...
    def close(self) -> None: ...


def _finite(value: Value) -> float | None:
    parsed = number(value)
    if parsed is None or not isfinite(parsed):
        return None
    return parsed


def _parse_exact_ann_date(raw: Value, report_period: date) -> date | None:
    ann = as_date(raw)
    if ann is None:
        return None
    if ann < report_period:
        return None
    if ann > report_period + timedelta(days=_MAX_DISCLOSURE_LAG_DAYS):
        return None
    return ann


def _safe_disclosure_lookup(yysj_rows: Iterable[Row]) -> dict[str, Value]:
    lookup: dict[str, Value] = {}
    for row in yysj_rows:
        norm = _normalize_sh_sz_code(row.get("股票代码"))
        if norm is None:
            continue
        code6, _ = norm
        actual = row.get("实际披露时间")
        if actual is not None and str(actual).strip():
            lookup[code6] = actual
    return lookup


def normalize_akshare_financial_quarter(
    yjbb_rows: Iterable[Row],
    yysj_rows: Iterable[Row],
    report_period: date,
) -> tuple[list[Row], int, int]:
    """Normalize one quarter of AKShare EastMoney reports into quasi-PIT rows.

    Returns (rows, exact_ann_count, statutory_fallback_count).
    All derived quality/cash-flow ratios are strictly same-period split-invariant.
    """
    qnum = _QUARTER_NUM.get(report_period.month)
    if qnum is None or report_period.day != _QUARTER_ENDS[qnum - 1][1]:
        raise ValueError(f"report_period must be a fiscal quarter end: {report_period}")
    disclosure_map = _safe_disclosure_lookup(yysj_rows)

    dedup: dict[str, Row] = {}
    exact_flags: dict[str, bool] = {}

    for raw in yjbb_rows:
        norm = _normalize_sh_sz_code(raw.get("股票代码"))
        if norm is None:
            continue
        code6, ts_code = norm
        ann_date = _parse_exact_ann_date(disclosure_map.get(code6), report_period)
        is_exact = ann_date is not None

        roe_raw = _finite(raw.get("净资产收益率"))
        ocfps = _finite(raw.get("每股经营现金流量"))
        bvps = _finite(raw.get("每股净资产"))
        eps = _finite(raw.get("每股收益"))

        roe_ann = roe_raw * (4.0 / qnum) if roe_raw is not None else None
        ocf_to_bv = (
            ocfps / bvps
            if ocfps is not None and bvps is not None and bvps > 0
            else None
        )
        ocf_to_eps = (
            max(-_MAX_OCF_TO_EPS, min(_MAX_OCF_TO_EPS, ocfps / eps))
            if ocfps is not None and eps is not None and eps > 0.01
            else None
        )
        dedup[ts_code] = {
            "ts_code": ts_code,
            "report_period": report_period.isoformat(),
            "ann_date": ann_date.isoformat() if ann_date is not None else None,
            "net_profit_cum": _finite(raw.get("净利润-净利润")),
            "equity_begin": None,
            "equity_end": None,
            "equity_begin_is_derived": True,
            "revision_seq": 0,
            "roe_ann": roe_ann,
            "ocf_to_bv": ocf_to_bv,
            "ocf_to_eps": ocf_to_eps,
            "revenue_yoy": _finite(raw.get("营业总收入-同比增长")),
            "profit_yoy_reported": _finite(raw.get("净利润-同比增长")),
            "gross_margin": _finite(raw.get("销售毛利率")),
        }
        exact_flags[ts_code] = is_exact

    rows = [dedup[code] for code in sorted(dedup)]
    exact_count = sum(1 for flag in exact_flags.values() if flag)
    fallback_count = len(rows) - exact_count
    return rows, exact_count, fallback_count


def _load_yjbb_csv(path: Path) -> dict[date, list[Row]]:
    frame = pl.read_csv(
        path,
        schema_overrides={"股票代码": pl.String, "report_period": pl.String},
        infer_schema_length=10_000,
    )
    grouped: dict[date, list[Row]] = defaultdict(list)
    for row in frame.iter_rows(named=True):
        period = as_date(row.get("report_period"))
        if period is None:
            continue
        grouped[period].append(row)
    return grouped


def _existing_history_rows(store: ParquetStore) -> list[Row]:
    frame = store.read("financial_pit")
    if frame.is_empty():
        return []
    rows: list[Row] = []
    for raw in frame.iter_rows(named=True):
        item: Row = {}
        for key, value in raw.items():
            if isinstance(value, date):
                item[key] = value.isoformat()
            else:
                item[key] = value
        rows.append(item)
    return rows


def _fetch_quarter_with_retry(
    period: date,
    yjbb_rows: list[Row] | None,
    worker: _QueryWorker | None,
) -> tuple[date, list[Row], list[Row]]:
    tag = period.strftime("%Y%m%d")
    own = worker is None
    active = worker or AdapterWorker("akshare")
    try:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                q_yjbb = (
                    yjbb_rows
                    if yjbb_rows is not None
                    else active.query("stock_yjbb_em", date=tag)
                )
                if not q_yjbb:
                    return period, [], []
                q_yysj = active.query("stock_yysj_em", symbol="沪深A股", date=tag)
                return period, q_yjbb, q_yysj
            except Exception as error:
                last_error = error
                if attempt < 2:
                    time.sleep(2.0)
        assert last_error is not None
        raise last_error
    finally:
        if own:
            active.close()


def sync_akshare_financials(
    store: ParquetStore,
    *,
    start: date,
    end: date,
    yjbb_csv: Path | None = None,
    worker: _QueryWorker | None = None,
    workers: int = 1,
    database_path: Path | None = None,
) -> dict[str, object]:
    """Sync AKShare quarterly quasi-PIT financials into financial_pit atomically."""
    if workers < 1:
        raise ValueError("workers must be >= 1")
    periods = quarter_ends_between(start, end)
    if not periods:
        raise ValueError("No fiscal quarter ends in requested date range")

    store._data_dir.mkdir(parents=True, exist_ok=True)
    with sync_writer(store._data_dir) as acquired:
        if not acquired:
            raise RuntimeError(
                "Another sync writer is currently active for this workspace"
            )
        return _sync_akshare_financials_locked(
            store,
            periods=periods,
            yjbb_csv=yjbb_csv,
            worker=worker,
            workers=workers,
            database_path=database_path,
        )


def _sync_akshare_financials_locked(
    store: ParquetStore,
    *,
    periods: list[date],
    yjbb_csv: Path | None,
    worker: _QueryWorker | None,
    workers: int,
    database_path: Path | None,
) -> dict[str, object]:
    calendar_frame = store.read("trade_calendar")
    if calendar_frame.is_empty():
        raise ValueError("trade_calendar is empty; sync market data first")
    calendar = tuple(sorted(calendar_frame["trade_date"].to_list()))

    csv_quarters = _load_yjbb_csv(yjbb_csv) if yjbb_csv is not None else None
    incoming: list[Row] = []
    total_exact = 0
    total_fallback = 0
    synced_quarters: list[str] = []
    skipped_quarters: list[str] = []

    fetched: dict[date, tuple[list[Row], list[Row]]] = {}
    if worker is not None or workers == 1:
        own_worker = worker is None
        active_worker = worker or AdapterWorker("akshare")
        try:
            for period in periods:
                preset = (
                    csv_quarters.get(period, []) if csv_quarters is not None else None
                )
                _, q_yjbb, q_yysj = _fetch_quarter_with_retry(
                    period, preset, active_worker
                )
                fetched[period] = (q_yjbb, q_yysj)
        finally:
            if own_worker:
                active_worker.close()
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(
                    _fetch_quarter_with_retry,
                    period,
                    csv_quarters.get(period, []) if csv_quarters is not None else None,
                    None,
                ): period
                for period in periods
            }
            for future in as_completed(futures):
                period, q_yjbb, q_yysj = future.result()
                fetched[period] = (q_yjbb, q_yysj)

    for period in periods:
        q_yjbb, q_yysj = fetched[period]
        if not q_yjbb:
            skipped_quarters.append(period.isoformat())
            continue
        q_rows, exact_n, fallback_n = normalize_akshare_financial_quarter(
            q_yjbb, q_yysj, period
        )
        if not q_rows:
            skipped_quarters.append(period.isoformat())
            continue
        incoming.extend(q_rows)
        total_exact += exact_n
        total_fallback += fallback_n
        synced_quarters.append(period.isoformat())

    if not incoming:
        raise ValueError("No AKShare financial rows available for requested range")

    # Merge with any existing rows from earlier/other quarters; replace matching
    # (ts_code, report_period, revision_seq=0) entries from the newly synced quarters.
    synced_set = set(synced_quarters)
    existing = [
        row
        for row in _existing_history_rows(store)
        if not (
            str(row.get("report_period")) in synced_set
            and (row.get("revision_seq") is None or int(str(row["revision_seq"])) == 0)
        )
    ]
    pit_rows = build_financial_pit(incoming, existing, calendar)

    schema = store.schema("financial_pit")
    coerced: list[dict[str, Any]] = []
    for row in pit_rows:
        entry: dict[str, Any] = {}
        for col, dtype in schema.items():
            val = row.get(col)
            if dtype == pl.Date and isinstance(val, str):
                entry[col] = date.fromisoformat(val)
            else:
                entry[col] = val
        coerced.append(entry)

    out_frame = pl.DataFrame(coerced, schema=schema, orient="row").sort(
        ["ts_code", "effective_date", "report_period"]
    )
    store.write(
        "financial_pit",
        out_frame,
        metadata={FINANCIAL_SOURCE_KEY: FINANCIAL_SOURCE_AKSHARE_QUASI_PIT},
    )
    pit_mode = (
        "STATUTORY_FALLBACK"
        if bool(out_frame["is_statutory_fallback"].fill_null(False).any())
        else "EXACT_ANN_DATE"
    )
    if database_path is not None:
        with transaction(database_path, immediate=True) as db:
            db.execute(
                "UPDATE sync_provenance SET financial_pit_mode=? WHERE singleton=1",
                (pit_mode,),
            )

    eff_min = out_frame["effective_date"].min()
    eff_max = out_frame["effective_date"].max()
    return {
        "source": "akshare_em",
        "pit_mode": pit_mode,
        "quasi_pit": True,
        "quarters": synced_quarters,
        "skipped_quarters": skipped_quarters,
        "incoming_rows": len(incoming),
        "rows_written": out_frame.height,
        "exact_ann_rows": total_exact,
        "statutory_fallback_rows": total_fallback,
        "effective_start": eff_min.isoformat() if isinstance(eff_min, date) else None,
        "effective_end": eff_max.isoformat() if isinstance(eff_max, date) else None,
    }
