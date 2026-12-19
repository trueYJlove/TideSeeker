"""Read a local data drop laid out like a TideSeeker data directory."""

from contextlib import ExitStack
from datetime import date
from pathlib import Path
from threading import Lock

import polars as pl

from quant_engine.data.ashare_rules import normalize_code
from quant_engine.data.base import (
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCapabilities,
    ProviderError,
    as_date,
    required_date,
)
from quant_engine.data.generations import pin_publication
from quant_engine.data.providers._rows import portable_row, stock_row

_STOCK_TYPES = {"1", "A", "A_SHARE", "A股", "股票", "STOCK", "EQUITY"}
_EXCHANGES = {
    "SH": "SH",
    "SSE": "SH",
    "SZ": "SZ",
    "SZSE": "SZ",
    "BJ": "BJ",
    "BSE": "BJ",
}

_FILES = {
    "stock_basic": "reference/stock_basic.parquet",
    "index_daily": "market/index_daily/part.parquet",
    "financial_reports": "fundamental/financial_reports.parquet",
    "financial_pit": "fundamental/financial_pit.parquet",
    "risk_events": "events/risk_events.parquet",
    "st_intervals": "reference/st_intervals.parquet",
    "industry_history": "reference/industry_history.parquet",
    "industry_snapshots": "reference/industry_snapshots.parquet",
    "valuation_daily": "market/valuation_daily/part.parquet",
}


class LocalParquetProvider(BaseDataProvider):
    name = "local_parquet"
    capabilities = ProviderCapabilities("bulk_file", 1, 60)

    def __init__(self, directory: Path) -> None:
        super().__init__()
        self._directory = directory.resolve()
        self._lease_lock = Lock()
        self._lease = ExitStack()
        self._pinned: Path | None = None

    @property
    def _root(self) -> Path:
        with self._lease_lock:
            if self._pinned is None:
                self._pinned = self._lease.enter_context(
                    pin_publication(self._directory)
                )
            return self._pinned

    def abort(self) -> None:
        # A Polars read cannot be interrupted here. Keep the source pinned
        # until ETL has joined its workers and calls close().
        self._abort_event.set()

    def close(self) -> None:
        with self._lease_lock:
            self._lease.close()
            self._pinned = None

    @property
    def identity(self) -> str:
        return f"{self.name}:{self._root}"

    def calendar(self, window: DateRange) -> tuple[date, ...]:
        path = self._root / "reference/trade_calendar.parquet"
        if not path.is_file():
            raise ProviderError(f"Missing local trading calendar: {path}")
        frame = pl.read_parquet(path)
        if "is_open" in frame.columns:
            frame = frame.filter(pl.col("is_open").cast(pl.Boolean))
        return tuple(
            sorted(
                {
                    required_date(value)
                    for value in frame["trade_date"].to_list()
                    if window.history_start
                    <= required_date(value)
                    <= window.calendar_end
                }
            )
        )

    def _partition(self, table: str, relative: Path) -> Partition:
        stat = (self._root / relative).stat()
        return Partition(
            table, f"{relative.as_posix()}|{stat.st_size}|{stat.st_mtime_ns}"
        )

    def partitions(
        self, window: DateRange, calendar: tuple[date, ...]
    ) -> list[Partition]:
        if not (self._root / _FILES["stock_basic"]).is_file():
            raise ProviderError("Local provider requires reference/stock_basic.parquet")
        files = [
            self._partition(table, Path(relative))
            for table, relative in _FILES.items()
            if (self._root / relative).is_file()
        ]
        if any(item.scope == "financial_reports" for item in files):
            files = [item for item in files if item.scope != "financial_pit"]
        for year in range(window.warmup_start.year, window.end.year + 1):
            relative = Path(f"market/daily_bars/year={year:04d}/part.parquet")
            if (self._root / relative).is_file():
                files.append(self._partition("daily_bars", relative))
            elif any(
                day.year == year and window.start <= day <= window.end
                for day in calendar
            ):
                raise ProviderError(f"Missing local daily-bars partition for {year}")
        return files

    def fetch(self, partition: Partition, window: DateRange) -> Batch:
        relative = Path(partition.key.rsplit("|", 2)[0])
        file = (self._root / relative).resolve()
        if (
            not file.is_relative_to(self._root)
            or self._partition(partition.scope, relative) != partition
        ):
            raise ProviderError(f"Local data changed while syncing: {relative}")
        rows = [
            portable_row(row) for row in pl.read_parquet(file).iter_rows(named=True)
        ]
        if self._partition(partition.scope, relative) != partition:
            raise ProviderError(f"Local data changed while reading: {relative}")
        for row in rows:
            if "ts_code" not in row or partition.scope == "index_daily":
                continue
            fields = (
                ("type", "security_type")
                if partition.scope == "stock_basic"
                else ("security_type",)
            )
            if any(
                field in row and str(row[field]).strip().upper() not in _STOCK_TYPES
                for field in fields
            ):
                raise ProviderError("Unsupported security type in local stock data")
            normalized = normalize_code(str(row["ts_code"]))
            exchange = row.get("exchange")
            if (
                exchange is not None
                and _EXCHANGES.get(str(exchange).strip().upper()) != normalized[-2:]
            ):
                raise ProviderError("Local security exchange conflicts with stock code")
            row["ts_code"] = normalized
        if partition.scope == "stock_basic":
            return {
                "stock_basic": [
                    stock_row(
                        str(row["ts_code"]),
                        row["name"],
                        row["list_date"],
                        row.get("delist_date"),
                        row.get("industry_l1"),
                    )
                    for row in rows
                ]
            }
        if partition.scope in ("daily_bars", "index_daily", "valuation_daily"):
            start = (
                window.warmup_start if partition.scope == "daily_bars" else window.start
            )
            rows = [
                row
                for row in rows
                if start <= required_date(row["trade_date"]) <= window.end
            ]
            if partition.scope == "daily_bars":
                for row in rows:
                    row.pop("up_limit", None)
                    row.pop("down_limit", None)
        if partition.scope == "financial_pit":
            for row in rows:
                row.setdefault("equity_begin_is_derived", None)
        if partition.scope in ("financial_pit", "financial_reports"):
            return {
                "financial_reports": [
                    row
                    for row in rows
                    if (as_date(row.get("ann_date")) or date.min) <= window.end
                ]
            }
        return {partition.scope: rows}
