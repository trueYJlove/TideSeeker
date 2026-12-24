"""BaoStock adapter using a serial session in the isolated SDK runtime."""

import logging
from bisect import bisect_right
from datetime import date
from pathlib import Path

import polars as pl

from quant_engine.data.ashare_rules import (
    is_a_share_code,
    normalize_code,
    validate_adjustment_continuity,
    validate_stock_bar,
)
from quant_engine.data.base import (
    DEFAULT_ETF_SYNC_CODES,
    INDICES,
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCapabilities,
    ProviderError,
    Row,
    as_date,
    date_text,
    number,
    required_date,
)
from quant_engine.data.industry_history import build_baostock_industry_snapshot
from quant_engine.data.market_repair import (
    MarketCorrection,
    repair_adjustments,
    repair_suspensions,
    repair_trade_totals,
)
from quant_engine.data.providers._bao_units import (
    FactorContext,
    reconcile_ex_discontinuities,
)
from quant_engine.data.providers._rows import portable_row, stock_row
from quant_engine.data.providers._worker import AdapterWorker
from quant_engine.data.providers.akshare import AKShareIndexProvider
from quant_engine.data.sync_errors import MarketValidationError, ValidationCode

_DAILY_FIELDS = (
    "date,open,high,low,close,preclose,volume,amount,turn,tradestatus,isST,peTTM"
)
_ETF_FIELDS = "date,open,high,low,close,preclose,volume,amount"
_INDEX_FIELDS = "date,open,high,low,close,pctChg,amount"


def reconcile_etf_splits(rows: list[Row]) -> None:
    """Detect and repair ETF share splits missing from BaoStock adjust factors.

    BaoStock includes cash-dividend adjust factors for bond/dividend ETFs, but
    omits unit splits (e.g., 513100.SH 1-for-5 on 2022-01-14). The exchange
    pre_close on the ex-date accurately reflects the split reference price.
    """
    extra_scale = 1.0
    prev_close: float | None = None
    prev_raw_af: float | None = None
    for row in rows:
        raw_af = number(row.get("adj_factor")) or 1.0
        pre_close = number(row.get("pre_close"))
        vol = number(row.get("volume")) or 0.0
        close = number(row.get("close"))
        if (
            prev_close is not None
            and prev_raw_af is not None
            and prev_raw_af > 0
            and pre_close is not None
            and pre_close > 0
            and vol > 0
            and close is not None
            and close > 0
        ):
            ex_ratio = prev_close / pre_close
            af_step = raw_af / prev_raw_af
            gap = ex_ratio / af_step if af_step > 0 else 1.0
            if abs(gap - 1.0) > 0.02:
                nearest = round(gap)
                if nearest >= 2 and abs(gap - nearest) / nearest < 0.01:
                    step_scale = float(nearest)
                else:
                    step_scale = gap
                extra_scale *= step_scale
        row["adj_factor"] = raw_af * extra_scale
        if vol > 0 and close is not None and close > 0:
            prev_close = close
            prev_raw_af = raw_af


def _st_only_factor_break(rows: list[Row], split: int, start: date) -> bool:
    """Prove this break cannot feed a published return or suspension fill.

    complete_daily_bars uses pre-window trades only for raw ST observations
    and a possible opening suspension. Keep all observations, but require a
    later traded anchor and a traded opening with an unbroken raw price chain
    and stable factor. ETL still checks against any previously published bar.
    """
    boundary = rows[split]
    if required_date(boundary["trade_date"]) >= start:
        return False
    prior_day: date | None = None
    previous: Row | None = None
    anchor = opened = False
    for pos, row in enumerate(rows):
        day = required_date(row["trade_date"])
        if day > start:
            break
        if prior_day is not None and day <= prior_day:
            return False
        prior_day = day
        if row["is_suspended"]:
            continue
        validate_stock_bar(row)
        if pos >= split:
            if (
                previous is None
                or row["pre_close"] != previous["close"]
                or row["adj_factor"] != boundary["adj_factor"]
            ):
                return False
            if day == start:
                opened = True
            elif pos > split:
                anchor = True
        previous = row
    return anchor and opened


class BaoStockProvider(BaseDataProvider):
    name = "baostock"
    capabilities = ProviderCapabilities("by_stock", 1, 120)

    def __init__(
        self,
        worker: AdapterWorker | None = None,
        *,
        index_source: AKShareIndexProvider | None = None,
        disclosures: Path | None = None,
    ) -> None:
        super().__init__()
        self._worker = worker or AdapterWorker(self.name)
        self._index_source = index_source or AKShareIndexProvider()
        self._disclosures = disclosures
        self.factor_context = FactorContext()
        self.market_corrections: dict[str, tuple[MarketCorrection, ...]] = {}
        self._reference: list[Row] | None = None
        self._industry_rows: list[Row] = []

    @property
    def retry_count(self) -> int:
        return super().retry_count + self._index_source.retry_count

    def _query(self, api: str, **params: str | int) -> list[Row]:
        return self.request(lambda: self._worker.query(api, **params))

    def calendar(self, window: DateRange) -> tuple[date, ...]:
        self._reference = None
        self._industry_rows = []
        rows = self._query(
            "query_trade_dates",
            start_date=window.history_start.isoformat(),
            end_date=window.calendar_end.isoformat(),
        )
        return tuple(
            sorted(
                {
                    required_date(row["calendar_date"])
                    for row in rows
                    if str(row["is_trading_day"]) == "1"
                }
            )
        )

    def _stocks(self) -> list[Row]:
        if self._reference is None:
            raw_industries = self._query("query_stock_industry")
            self._industry_rows = raw_industries
            industries = {str(row["code"]): row["industry"] for row in raw_industries}
            self._reference = [
                stock_row(
                    str(row["code"]),
                    row["code_name"],
                    row["ipoDate"],
                    row["outDate"],
                    industries.get(str(row["code"])),
                )
                for row in self._query("query_stock_basic")
                if str(row["type"]) == "1"
                and row["ipoDate"]
                and is_a_share_code(str(row["code"]))
            ]
        return self._reference

    def probe_industry_update_date(
        self, query_date: date | None = None, *, anchor_code: str = "sh.600000"
    ) -> date | None:
        """Probe updateDate for a target date via a single anchor stock."""
        params: dict[str, str] = {"code": anchor_code}
        if query_date is not None:
            params["date"] = query_date.isoformat()
        rows = self._query("query_stock_industry", **params)
        if not rows:
            return None
        return as_date(rows[0].get("updateDate"))

    def fetch_industry_snapshot(
        self, query_date: date | None = None
    ) -> tuple[list[Row], list[Row]]:
        """Fetch one full-market industry snapshot and build PIT + receipt rows."""
        params: dict[str, str] = {}
        if query_date is not None:
            params["date"] = query_date.isoformat()
        raw_rows = self._query("query_stock_industry", **params)
        return build_baostock_industry_snapshot(raw_rows)

    def partitions(
        self, window: DateRange, calendar: tuple[date, ...]
    ) -> list[Partition]:
        if not any(window.start <= day <= window.end for day in calendar):
            return [Partition("reference", "stocks")]
        stocks = [
            Partition("stock", str(row["ts_code"]))
            for row in self._stocks()
            if required_date(row["list_date"]) <= window.end
            and (as_date(row["delist_date"]) or date.max) >= window.start
        ]
        return [
            Partition("reference", "stocks"),
            *stocks,
            *(Partition("index", code) for code in INDICES),
            *(Partition("etf", code) for code in DEFAULT_ETF_SYNC_CODES),
        ]

    def _history(self, code: str, fields: str, window: DateRange) -> list[Row]:
        return self._query(
            "query_history_k_data_plus",
            code=code,
            fields=fields,
            start_date=window.start.isoformat(),
            end_date=window.end.isoformat(),
            frequency="d",
            adjustflag="3",
        )

    def _bars(self, symbol: str, code: str, window: DateRange) -> list[Row]:
        actions = self._query(
            "query_adjust_factor",
            code=code,
            start_date="1990-12-19",
            end_date=window.end.isoformat(),
        )
        factors: list[tuple[date, float]] = []
        for row in actions:
            factor_value = number(row.get("backAdjustFactor"))
            if factor_value is None or factor_value <= 0:
                raise ProviderError(f"Invalid BaoStock backAdjustFactor for {symbol}")
            factors.append((required_date(row["dividOperateDate"]), factor_value))
        factors.sort(key=lambda item: item[0])
        dates = [day for day, _ in factors]
        result: list[Row] = []
        for row in self._history(
            code, _DAILY_FIELDS, DateRange(window.warmup_start, window.end)
        ):
            day = required_date(row["date"])
            position = bisect_right(dates, day)
            st = row.get("isST")
            result.append(
                {
                    **{
                        col: number(row[col])
                        for col in ("open", "high", "low", "close", "amount", "volume")
                    },
                    "ts_code": symbol,
                    "trade_date": day.isoformat(),
                    "pre_close": number(row["preclose"]),
                    "turnover_rate": number(row.get("turn")),
                    "adj_factor": factors[position - 1][1] if position else 1.0,
                    "total_mv": None,
                    "circ_mv": None,
                    "pe_ttm": number(row.get("peTTM")),
                    "is_suspended": str(row.get("tradestatus")) == "0",
                    "is_st": str(st) == "1" if str(st) in ("0", "1") else None,
                }
            )
        result.sort(key=lambda row: required_date(row["trade_date"]))
        raw_natives = [number(bar["adj_factor"]) or 0.0 for bar in result]
        corrections = self.market_corrections.get(symbol, ())
        if corrections:
            repair_suspensions(result, corrections)
            repair_trade_totals(result, corrections)
        for bar in result:
            if bar["is_suspended"]:
                # BaoStock can flag a day with actual trades as halted. A full-day
                # suspension has no volume or amount; never discard conflicting
                # evidence or advance the reference price on an invalid bar.
                if not bar["volume"] and not bar["amount"]:
                    continue
                validate_stock_bar(bar)
                bar["is_suspended"] = False
            elif (
                not bar["volume"]
                and not bar["amount"]
                and bar["close"] is not None
                and bar["open"] == bar["high"] == bar["low"] == bar["close"]
                and bar["close"] == bar["pre_close"]
            ):
                bar["is_suspended"] = True
        self.factor_context.repair(normalize_code(symbol), result, actions, window)
        if corrections:
            native_last = result[-1].copy() if result else None
            scale = repair_adjustments(result, corrections, frozenset(dates))
            if scale != 1.0 and native_last is not None:
                self.factor_context.repair_right_seam(
                    symbol, native_last, result[-1], scale
                )
        canonical = normalize_code(symbol)
        reconcile_ex_discontinuities(
            canonical,
            result,
            actions,
            raw_natives,
            has_left_anchor=any(
                code == canonical and day < window.start
                for code, day in self.factor_context.edges
            ),
        )
        previous: Row | None = None
        for pos, bar in enumerate(result):
            if bar["is_suspended"] or (
                not bar["volume"] and not bar["amount"] and not bar["close"]
            ):
                continue
            if required_date(bar["trade_date"]) >= window.start and bar["volume"] != 0:
                validate_stock_bar(bar)
            if previous is not None:
                try:
                    validate_adjustment_continuity(previous, bar)
                except MarketValidationError as error:
                    if error.code != ValidationCode.ADJUSTMENT or not (
                        _st_only_factor_break(result, pos, window.start)
                    ):
                        raise
                    logging.getLogger(__name__).warning(
                        "BAOSTOCK_WARMUP_FACTOR_BREAK %s %s",
                        normalize_code(symbol),
                        bar["trade_date"],
                    )
            previous = bar
        return result

    def disclosure_reports(self, window: DateRange) -> list[Row]:
        """Read normalized issuer disclosures, keeping dated corrections separately."""
        if self._disclosures is None:
            return []
        reports = pl.read_parquet(self._disclosures)
        required = {
            "ts_code",
            "report_period",
            "ann_date",
            "net_profit_cum",
            "equity_end",
            "source_url",
        }
        if missing := required.difference(reports.columns):
            raise ValueError(f"Missing disclosure fields: {', '.join(sorted(missing))}")
        if "net_profit_quarter" in reports.columns:
            raise ValueError(
                "Disclosures must provide cumulative parent-company profit"
            )
        rows = []
        for item in reports.iter_rows(named=True):
            row = portable_row(item)
            period, announced = (
                required_date(row["report_period"]),
                required_date(row["ann_date"]),
            )
            if announced > window.end:
                continue
            if period > announced or not row["source_url"]:
                raise ValueError(
                    f"Invalid disclosure dates or source for {row['ts_code']}"
                )
            if (
                number(row["net_profit_cum"]) is None
                or number(row["equity_end"]) is None
            ):
                raise ValueError(
                    f"Incomplete financial disclosure for {row['ts_code']}"
                )
            row["ts_code"] = normalize_code(str(row["ts_code"]))
            rows.append(row)
        if not rows:
            raise ValueError(
                "No supplied disclosures were available by the sync end date"
            )
        return rows

    def fetch_index_fallback(
        self, partition: Partition, window: DateRange
    ) -> Batch | None:
        if partition.scope != "index" or partition.key not in INDICES:
            return None
        logging.getLogger(__name__).warning(
            "BAOSTOCK_INDEX_AKSHARE_FALLBACK %s %s..%s",
            partition.key,
            window.start,
            window.end,
        )
        return self._index_source.fetch(partition, window)

    def _etf_bars(self, symbol: str, code: str, window: DateRange) -> list[Row]:
        actions = self._query(
            "query_adjust_factor",
            code=code,
            start_date="1990-12-19",
            end_date=window.end.isoformat(),
        )
        factors: list[tuple[date, float]] = []
        for row in actions:
            factor_value = number(row.get("backAdjustFactor"))
            if factor_value is None or factor_value <= 0:
                continue
            factors.append((required_date(row["dividOperateDate"]), factor_value))
        factors.sort(key=lambda item: item[0])
        dates = [day for day, _ in factors]
        result: list[Row] = []
        for row in self._history(
            code, _ETF_FIELDS, DateRange(window.warmup_start, window.end)
        ):
            o = number(row.get("open"))
            h = number(row.get("high"))
            low_p = number(row.get("low"))
            c = number(row.get("close"))
            if (
                o is None
                or h is None
                or low_p is None
                or c is None
                or o <= 0
                or h <= 0
                or low_p <= 0
                or c <= 0
            ):
                continue
            day = required_date(row["date"])
            position = bisect_right(dates, day)
            result.append(
                {
                    "ts_code": symbol,
                    "trade_date": day.isoformat(),
                    "open": o,
                    "high": h,
                    "low": low_p,
                    "close": c,
                    "pre_close": number(row.get("preclose")),
                    "adj_factor": factors[position - 1][1] if position else 1.0,
                    "volume": number(row.get("volume")) or 0.0,
                    "amount": number(row.get("amount")) or 0.0,
                }
            )
        result.sort(key=lambda item: required_date(item["trade_date"]))
        reconcile_etf_splits(result)
        return result

    def fetch(self, partition: Partition, window: DateRange) -> Batch:
        if partition.scope == "reference":
            batch: Batch = {"stock_basic": self._stocks()}
            if self._industry_rows:
                history_rows, snapshot_rows = build_baostock_industry_snapshot(
                    self._industry_rows
                )
                if history_rows:
                    batch["industry_history"] = history_rows
                    batch["industry_snapshots"] = snapshot_rows
            return batch
        symbol = partition.key
        digits, market = symbol.split(".")
        code = f"{'sh' if market == 'CSI' else market.lower()}.{digits}"
        if partition.scope == "stock":
            return {"daily_bars": self._bars(symbol, code, window)}
        if partition.scope == "etf":
            return {"etf_bars": self._etf_bars(symbol, code, window)}
        if partition.scope == "index":
            rows = self._history(code, _INDEX_FIELDS, window)
            if not rows:
                if symbol in INDICES:
                    return self._index_source.fetch(partition, window)
                raise ProviderError(f"BaoStock returned no index history for {symbol}")
            return {
                "index_daily": [
                    {
                        **{
                            col: number(row[col])
                            for col in ("open", "high", "low", "close", "amount")
                        },
                        "index_code": symbol,
                        "trade_date": date_text(row["date"]),
                        "pct_chg": number(row["pctChg"]),
                    }
                    for row in rows
                ]
            }
        raise ProviderError(f"Unsupported BaoStock partition: {partition}")

    def close(self) -> None:
        self._worker.close()
        self._index_source.close()

    def abort(self) -> None:
        self._abort_event.set()
        self._worker.terminate()
        self._index_source.abort()
