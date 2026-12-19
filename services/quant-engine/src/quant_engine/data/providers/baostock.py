"""BaoStock adapter using a serial session in the isolated SDK runtime."""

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
from quant_engine.data.providers._rows import portable_row, stock_row
from quant_engine.data.providers._worker import AdapterWorker
from quant_engine.data.providers.akshare import AKShareIndexProvider

_DAILY_FIELDS = (
    "date,open,high,low,close,preclose,volume,amount,turn,tradestatus,isST,peTTM"
)
_INDEX_FIELDS = "date,open,high,low,close,pctChg,amount"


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
        self._reference: list[Row] | None = None

    @property
    def retry_count(self) -> int:
        return super().retry_count + self._index_source.retry_count

    def _query(self, api: str, **params: str | int) -> list[Row]:
        return self.request(lambda: self._worker.query(api, **params))

    def calendar(self, window: DateRange) -> tuple[date, ...]:
        self._reference = None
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
            industries = {
                str(row["code"]): row["industry"]
                for row in self._query("query_stock_industry")
            }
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
                raise ProviderError(
                    f"Invalid BaoStock backAdjustFactor for {symbol}"
                )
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
        previous: Row | None = None
        for bar in result:
            if bar["is_suspended"]:
                # BaoStock can flag a day with actual trades as halted. A full-day
                # suspension has no volume or amount; never discard conflicting
                # evidence or advance the reference price on an invalid bar.
                if not bar["volume"] and not bar["amount"]:
                    continue
                validate_stock_bar(bar)
                bar["is_suspended"] = False
            elif not bar["volume"] and not bar["amount"] and not bar["close"]:
                continue
            if previous is not None:
                validate_adjustment_continuity(previous, bar)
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

    def fetch(self, partition: Partition, window: DateRange) -> Batch:
        if partition.scope == "reference":
            return {"stock_basic": self._stocks()}
        symbol = partition.key
        digits, market = symbol.split(".")
        code = f"{'sh' if market == 'CSI' else market.lower()}.{digits}"
        if partition.scope == "stock":
            return {"daily_bars": self._bars(symbol, code, window)}
        if partition.scope == "index":
            rows = self._history(code, _INDEX_FIELDS, window)
            if not rows:
                if symbol == "000985.CSI":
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
