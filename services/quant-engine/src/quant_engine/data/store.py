"""Workspace Parquet contracts and read-only DuckDB views."""

import os
import shutil
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from os import replace as atomic_replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from uuid import uuid4

import duckdb
import polars as pl

from quant_engine.concurrency import StorageRWLock
from quant_engine.data.generations import (
    generation_access,
    pin_publication,
    record_parent,
)
from quant_engine.data.generations import (
    published_directory as published_directory,
)
from quant_engine.data.sync_state import RECEIPT
from quant_engine.db.sqlite import transaction

_IS_WINDOWS = os.name == "nt"
_SCHEMA_VERSION = "1"
FINANCIAL_SOURCE_KEY = "financial_source"
FINANCIAL_SOURCE_AKSHARE_QUASI_PIT = "akshare_em_quasi_pit"
_STORAGE_LOCK = StorageRWLock()


@dataclass(frozen=True)
class _Table:
    path: str
    schema: pl.Schema
    sort_by: tuple[str, ...]


_TABLES = {
    "daily_bars": _Table(
        "market/daily_bars",
        pl.Schema(
            {
                "ts_code": pl.String,
                "trade_date": pl.Date,
                "open": pl.Float64,
                "high": pl.Float64,
                "low": pl.Float64,
                "close": pl.Float64,
                "pre_close": pl.Float64,
                "adj_factor": pl.Float64,
                "volume": pl.Float64,
                "amount": pl.Float64,
                "turnover_rate": pl.Float64,
                "total_mv": pl.Float64,
                "circ_mv": pl.Float64,
                "up_limit": pl.Float64,
                "down_limit": pl.Float64,
                "is_suspended": pl.Boolean,
                "is_st": pl.Boolean,
            }
        ),
        ("ts_code", "trade_date"),
    ),
    "market_cap_sources": _Table(
        "market/market_cap_sources",
        pl.Schema(
            {
                "ts_code": pl.String,
                "trade_date": pl.Date,
                "total_source": pl.String,
                "circ_source": pl.String,
            }
        ),
        ("ts_code", "trade_date"),
    ),
    "index_daily": _Table(
        "market/index_daily/part.parquet",
        pl.Schema(
            {
                "index_code": pl.String,
                "trade_date": pl.Date,
                "open": pl.Float64,
                "high": pl.Float64,
                "low": pl.Float64,
                "close": pl.Float64,
                "pct_chg": pl.Float64,
                "amount": pl.Float64,
            }
        ),
        ("index_code", "trade_date"),
    ),
    "etf_bars": _Table(
        "market/etf_bars/part.parquet",
        pl.Schema(
            {
                "ts_code": pl.String,
                "trade_date": pl.Date,
                "open": pl.Float64,
                "high": pl.Float64,
                "low": pl.Float64,
                "close": pl.Float64,
                "pre_close": pl.Float64,
                "adj_factor": pl.Float64,
                "volume": pl.Float64,
                "amount": pl.Float64,
            }
        ),
        ("ts_code", "trade_date"),
    ),
    "stock_basic": _Table(
        "reference/stock_basic.parquet",
        pl.Schema(
            {
                "ts_code": pl.String,
                "name": pl.String,
                "exchange": pl.String,
                "board": pl.String,
                "industry_l1": pl.String,
                "list_date": pl.Date,
                "delist_date": pl.Date,
                "is_delisted": pl.Boolean,
            }
        ),
        ("ts_code",),
    ),
    "financial_pit": _Table(
        "fundamental/financial_pit.parquet",
        pl.Schema(
            {
                "ts_code": pl.String,
                "report_type": pl.String,
                "report_period": pl.Date,
                "ann_date": pl.Date,
                "effective_date": pl.Date,
                "is_statutory_fallback": pl.Boolean,
                "net_profit_ttm": pl.Float64,
                "net_profit_cum": pl.Float64,
                "net_profit_cum_ly": pl.Float64,
                "equity_begin": pl.Float64,
                "equity_end": pl.Float64,
                "equity_begin_is_derived": pl.Boolean,
                "revision_seq": pl.Int64,
                "roe_ann": pl.Float64,
                "ocf_to_bv": pl.Float64,
                "ocf_to_eps": pl.Float64,
                "revenue_yoy": pl.Float64,
                "profit_yoy_reported": pl.Float64,
                "gross_margin": pl.Float64,
            }
        ),
        ("ts_code", "effective_date", "report_period"),
    ),
    "risk_events": _Table(
        "events/risk_events.parquet",
        pl.Schema(
            {
                "ts_code": pl.String,
                "event_type": pl.String,
                "severity": pl.String,
                "summary": pl.String,
                "ann_date": pl.Date,
                "event_date": pl.Date,
                "impact_ratio": pl.Float64,
            }
        ),
        ("ts_code", "event_date"),
    ),
    "market_regime_daily": _Table(
        "derived/market_regime_daily.parquet",
        pl.Schema(
            {
                "trade_date": pl.Date,
                "raw_regime": pl.String,
                "confirmed_regime": pl.String,
                "is_circuit_breaker": pl.Boolean,
                "days_in_regime": pl.Int32,
                "cooldown_remaining": pl.Int32,
                "confidence_score": pl.Float64,
                "breadth_ma20": pl.Float64,
                "comp_idx_dev": pl.Float64,
                "comp_ma20_slope": pl.Float64,
                "style_spread_20d": pl.Float64,
                "mkt_amt_ratio": pl.Float64,
                "panic_drop_ratio": pl.Float64,
            }
        ),
        ("trade_date",),
    ),
    "valuation_daily": _Table(
        "market/valuation_daily/part.parquet",
        pl.Schema({"ts_code": pl.String, "trade_date": pl.Date, "pe_ttm": pl.Float64}),
        ("ts_code", "trade_date"),
    ),
    "trade_calendar": _Table(
        "reference/trade_calendar.parquet",
        pl.Schema({"trade_date": pl.Date}),
        ("trade_date",),
    ),
    "st_intervals": _Table(
        "reference/st_intervals.parquet",
        pl.Schema(
            {
                "ts_code": pl.String,
                "start_date": pl.Date,
                "end_date": pl.Date,
                "is_st": pl.Boolean,
            }
        ),
        ("ts_code", "start_date"),
    ),
    "industry_history": _Table(
        "reference/industry_history.parquet",
        pl.Schema(
            {
                "ts_code": pl.String,
                "classification": pl.String,
                "industry_code": pl.String,
                "industry_name": pl.String,
                "source": pl.String,
                "known_at": pl.String,
                "evidence_date": pl.Date,
                "effective_start": pl.Date,
                "effective_end": pl.Date,
                "snapshot_version": pl.String,
            }
        ),
        ("ts_code", "classification", "effective_start", "snapshot_version"),
    ),
    "industry_snapshots": _Table(
        "reference/industry_snapshots.parquet",
        pl.Schema(
            {
                "snapshot_version": pl.String,
                "source": pl.String,
                "classification": pl.String,
                "evidence_date": pl.Date,
                "effective_start": pl.Date,
                "known_at": pl.String,
                "row_count": pl.Int64,
                "non_empty_count": pl.Int64,
                "duplicate_count": pl.Int64,
            }
        ),
        ("classification", "effective_start", "snapshot_version"),
    ),
}

_YEARLY_TABLES = {"daily_bars", "market_cap_sources"}

_PIT_OPTIONAL_COLUMNS = {
    "equity_begin_is_derived": pl.Boolean,
    "revision_seq": pl.Int64,
    "roe_ann": pl.Float64,
    "ocf_to_bv": pl.Float64,
    "ocf_to_eps": pl.Float64,
    "revenue_yoy": pl.Float64,
    "profit_yoy_reported": pl.Float64,
    "gross_margin": pl.Float64,
}


def _compatible_pit_schema(schema: pl.Schema, table: _Table) -> bool:
    return table == _TABLES["financial_pit"] and schema == pl.Schema(
        {
            key: dtype
            for key, dtype in table.schema.items()
            if key not in _PIT_OPTIONAL_COLUMNS or key in schema
        }
    )


def _upgrade_pit_frame(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.with_columns(
        pl.lit(None, dtype=dtype).alias(name)
        for name, dtype in _PIT_OPTIONAL_COLUMNS.items()
        if name not in frame.columns
    )


_DUCKDB_TYPES = {
    pl.String: "VARCHAR",
    pl.Date: "DATE",
    pl.Float64: "DOUBLE",
    pl.Boolean: "BOOLEAN",
    pl.Int32: "INTEGER",
    pl.Int64: "BIGINT",
}


def publish_staged_file(staged: Path, destination: Path, lock: StorageRWLock) -> None:
    """Publish a complete file staged on the destination filesystem.

    Readers must hold the same lock from opening through closing the destination.
    A failed replace leaves disposal or reuse of the staged file to the caller.
    """
    with lock.write_lock():
        replace_staged_file(staged, destination)


def replace_staged_file(staged: Path, destination: Path) -> None:
    """Replace a file whose caller already holds any required publication lock."""
    if _IS_WINDOWS:
        for _ in range(5):
            try:
                atomic_replace(staged, destination)
            except PermissionError:
                sleep(0.2)
            else:
                return
    atomic_replace(staged, destination)


def _check_parquet(path: Path, table: _Table) -> None:
    version = pl.read_parquet_metadata(path).get("schema_version")
    if version != _SCHEMA_VERSION:
        raise ValueError(f"Unexpected schema_version {version!r} in {path}")
    schema = pl.read_parquet_schema(path)
    if _compatible_pit_schema(pl.Schema(schema), table):
        return
    if schema != table.schema:
        raise ValueError(f"Unexpected Parquet schema in {path}")


def _daily_bar_date_bounds(paths: list[Path]) -> tuple[date, date] | None:
    """Find date bounds from an already validated list of daily bar files."""
    if not paths:
        return None
    first, last = (
        pl.scan_parquet(paths, hive_partitioning=False)
        .select(
            pl.col("trade_date").min().alias("first"),
            pl.col("trade_date").max().alias("last"),
        )
        .collect()
        .row(0)
    )
    if isinstance(first, date) and isinstance(last, date):
        return first, last
    return None


class SnapshotReader:
    """Queries bound to the files of a single publication."""

    def __init__(
        self, directory: Path, start: date | None = None, *, immutable: bool = False
    ) -> None:
        self.directory = directory
        self.immutable = immutable
        self._store = ParquetStore(directory)
        self._start = start

    def scan(
        self, name: str, *, start: date | None = None, end: date | None = None
    ) -> pl.LazyFrame:
        return self._store._scan(name, start=start or self._start, end=end)

    def parquet_metadata(self, name: str) -> dict[str, str]:
        paths = self._store._files(name, _TABLES[name])
        if not paths:
            return {}
        return pl.read_parquet_metadata(paths[0])

    def factor_history(self, day: date, window: int) -> pl.DataFrame:
        """Read the trailing traded observations and today's suspension rows."""
        today = self.scan("daily_bars", start=day, end=day).collect()
        codes = today.filter(~pl.col("is_suspended"))["ts_code"].to_list()
        prior = self.prior_factor_bars(day, codes, window - 1)
        return pl.concat([today, prior]).sort("ts_code", "trade_date")

    def prior_factor_bars(
        self, day: date, codes: list[str], count: int
    ) -> pl.DataFrame:
        """Read at most count traded observations per symbol, strictly before day."""
        remaining = dict.fromkeys(codes, count)
        listed_by_code: dict[str, date] = {}
        if remaining and count > 0:
            stock_frame = (
                self.scan("stock_basic")
                .select("ts_code", "list_date")
                .filter(pl.col("list_date").is_not_null())
                .collect()
            )
            if not stock_frame.is_empty():
                listed_by_code = {
                    str(code): listed
                    for code, listed in stock_frame.iter_rows()
                    if isinstance(listed, date)
                }
        history: list[pl.DataFrame] = []
        for path in reversed(self._store._files("daily_bars", _TABLES["daily_bars"])):
            if not remaining or count == 0:
                break
            year = int(path.parent.name[5:])
            if year > day.year:
                continue
            if listed_by_code:
                year_end = date(year, 12, 31)
                remaining = {
                    code: left
                    for code, left in remaining.items()
                    if (listed := listed_by_code.get(code)) is None
                    or listed <= year_end
                }
                if not remaining:
                    break
            previous = (
                self.scan(
                    "daily_bars",
                    start=date(year, 1, 1),
                    end=min(day, date(year, 12, 31)),
                )
                .filter(
                    pl.col("trade_date") < day,
                    ~pl.col("is_suspended"),
                    pl.col("ts_code").is_in(list(remaining)),
                )
                .sort("trade_date")
                .group_by("ts_code")
                .tail(max(remaining.values()))
                .collect()
            )
            history.append(previous)
            for code, size in previous.group_by("ts_code").len().iter_rows():
                remaining[code] -= size
                if remaining[code] <= 0:
                    del remaining[code]
        schema = self._store.schema("daily_bars")
        if not history:
            return pl.DataFrame(schema=schema)
        return (
            pl.concat(history)
            .sort("trade_date")
            .group_by("ts_code")
            .tail(count)
            .select(schema.names())
        )

    def read_stock_bars(
        self,
        ts_code: str,
        *,
        start: date | None = None,
        end: date | None = None,
        limit: int | None = None,
    ) -> pl.DataFrame:
        """Read one stock's daily bars from this pinned publication."""
        if limit is not None and limit < 1:
            raise ValueError("limit must be positive")
        query = self.scan("daily_bars", start=start, end=end).filter(
            pl.col("ts_code") == ts_code
        )
        query = query.sort("trade_date", descending=True)
        if limit is not None:
            query = query.limit(limit)
        return query.collect().sort("trade_date")

    def market_date_bounds(self) -> tuple[date, date] | None:
        """Find available trading dates in this pinned publication."""
        table = _TABLES["daily_bars"]
        paths = self._store._files("daily_bars", table)
        for path in paths:
            _check_parquet(path, table)
        return _daily_bar_date_bounds(paths)

    def etf_date_bounds(self) -> tuple[date, date] | None:
        """Find available trading dates in the isolated etf_bars table."""
        table = _TABLES["etf_bars"]
        paths = self._store._files("etf_bars", table)
        if not paths:
            return None
        for path in paths:
            _check_parquet(path, table)
        return _daily_bar_date_bounds(paths)

    def __call__(self, name: str, *, start: date | None = None) -> pl.DataFrame:
        lower = start or self._start if "trade_date" in _TABLES[name].schema else None
        return (
            self._store._scan(name, start=lower).sort(_TABLES[name].sort_by).collect()
        )


class ParquetStore:
    """Read tables and publish complete partitions under the process-wide lock."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir.resolve()

    def _files(self, name: str, table: _Table) -> list[Path]:
        path = self._data_dir / table.path
        if name in _YEARLY_TABLES:
            return sorted(path.glob("year=[0-9][0-9][0-9][0-9]/part.parquet"))
        return [path] if path.is_file() else []

    def schema(self, name: str) -> pl.Schema:
        return pl.Schema(_TABLES[name].schema)

    def _stage(
        self,
        name: str,
        frame: pl.DataFrame,
        year: int | None,
        staged: Path,
        metadata: Mapping[str, str] | None = None,
    ) -> Path:
        table = _TABLES[name]
        if name == "financial_pit" and _compatible_pit_schema(frame.schema, table):
            frame = _upgrade_pit_frame(frame)
        if dict(frame.schema) != dict(table.schema):
            raise ValueError(f"Unexpected schema for {name}")
        for key in table.sort_by:
            if frame[key].null_count():
                raise ValueError(f"Null sort key {key} in {name}")

        destination = self._data_dir / table.path
        if name in _YEARLY_TABLES:
            if year is None or not 1 <= year <= 9999:
                raise ValueError(f"{name} requires a valid partition year")
            if not (frame["trade_date"].dt.year() == year).all():
                raise ValueError(f"trade_date outside partition year {year}")
            destination = destination / f"year={year:04d}" / "part.parquet"
        elif year is not None:
            raise ValueError(f"{name} has no yearly partition")

        if name == "market_regime_daily" and frame["trade_date"].is_duplicated().any():
            raise ValueError("market_regime_daily requires unique trade_date values")

        destination.parent.mkdir(parents=True, exist_ok=True)
        ordered = frame.select(table.schema.names()).sort(table.sort_by)
        file_metadata = {"schema_version": _SCHEMA_VERSION}
        if metadata:
            file_metadata.update(metadata)
        ordered.write_parquet(staged, metadata=file_metadata)
        _check_parquet(staged, table)
        return destination

    def write(
        self,
        name: str,
        frame: pl.DataFrame,
        *,
        year: int | None = None,
        metadata: Mapping[str, str] | None = None,
    ) -> None:
        """Validate and atomically replace a table or one daily-bars partition."""

        def replace(
            read: SnapshotReader,
        ) -> Iterator[tuple[str, pl.DataFrame, int | None]]:
            yield name, frame, year
            # Direct imports do not know the provenance of the replacement bars.
            if name == "daily_bars" and year is not None:
                path = read.directory / _TABLES["market_cap_sources"].path
                if (path / f"year={year:04d}" / "part.parquet").is_file():
                    yield (
                        "market_cap_sources",
                        pl.DataFrame(schema=self.schema("market_cap_sources")),
                        year,
                    )

        self.apply_updates(
            replace,
            table_metadata={name: metadata} if metadata else None,
        )

    def apply_updates(
        self,
        build: Callable[
            [SnapshotReader],
            Iterable[tuple[str, pl.DataFrame, int | None]],
        ],
        before_switch: Callable[[], None] | None = None,
        expected_baseline: Path | None = None,
        table_metadata: Mapping[str, Mapping[str, str]] | None = None,
    ) -> None:
        """Build a private generation and switch readers with one atomic rename."""
        staging = self._data_dir / ".staging"
        staging.mkdir(parents=True, exist_ok=True)
        with (
            generation_access(self._data_dir),
            TemporaryDirectory(prefix="publish_", dir=staging) as temp,
        ):
            with _STORAGE_LOCK.read_lock():
                baseline = published_directory(self._data_dir)
            if expected_baseline is not None and baseline != expected_baseline:
                raise ValueError(
                    "Market generation changed during download; retry sync"
                )
            previous = ParquetStore(baseline)
            identifier = uuid4().hex
            directory = self._data_dir / ".generations" / identifier
            directory.mkdir(parents=True)
            candidate = ParquetStore(directory)
            switch_attempted = False
            try:
                for name, table in _TABLES.items():
                    for source in previous._files(name, table):
                        target = directory / source.relative_to(previous._data_dir)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            os.link(source, target)
                        except OSError:
                            shutil.copyfile(source, target)
                # Later updates can read all previously staged partitions, including
                # unchanged years, to derive state against this exact generation.
                for sequence, (name, frame, year) in enumerate(
                    build(SnapshotReader(directory))
                ):
                    staged = Path(temp) / f"{sequence}.parquet"
                    destination = candidate._stage(
                        name,
                        frame,
                        year,
                        staged,
                        metadata=table_metadata.get(name) if table_metadata else None,
                    )
                    replace_staged_file(staged, destination)
                # Non-sync writers (e.g. regime rebuilds) must carry forward
                # the last sync receipt, including an unacknowledged switch.
                if (
                    baseline != self._data_dir
                    and not (directory / RECEIPT).exists()
                    and (baseline / RECEIPT).is_file()
                ):
                    shutil.copyfile(baseline / RECEIPT, directory / RECEIPT)
                record_parent(directory, baseline, self._data_dir)
                pointer = Path(temp) / "CURRENT"
                pointer.write_text(identifier, encoding="ascii")
                with (
                    transaction(self._data_dir / ".publication.sqlite", immediate=True),
                    _STORAGE_LOCK.write_lock(),
                ):
                    if published_directory(self._data_dir) != baseline:
                        raise ValueError(
                            "Market generation changed during preparation; "
                            "retry publication"
                        )
                    if before_switch is not None:
                        # Commit gate only: no I/O or callbacks to the job manager.
                        before_switch()
                    switch_attempted = True
                    replace_staged_file(pointer, self._data_dir / "CURRENT")
            except Exception:
                # Keep the candidate after an uncertain switch. Another process may
                # already have pinned it even if CURRENT has since advanced.
                if not switch_attempted:
                    shutil.rmtree(directory)
                raise

    def _scan(
        self, name: str, *, start: date | None = None, end: date | None = None
    ) -> pl.LazyFrame:
        table = _TABLES[name]
        paths = self._files(name, table)
        if name in _YEARLY_TABLES:
            paths = [
                path
                for path in paths
                if (start is None or int(path.parent.name[5:]) >= start.year)
                and (end is None or int(path.parent.name[5:]) <= end.year)
            ]
        for path in paths:
            _check_parquet(path, table)
        if not paths:
            return pl.DataFrame(schema=table.schema).lazy()
        query = pl.scan_parquet(paths, hive_partitioning=False)
        if name == "financial_pit":
            existing = query.collect_schema()
            query = query.with_columns(
                pl.lit(None, dtype=dtype).alias(column)
                for column, dtype in _PIT_OPTIONAL_COLUMNS.items()
                if column not in existing
            )
        date_col = "effective_date" if name == "financial_pit" else "trade_date"
        if date_col in table.schema:
            if start is not None:
                query = query.filter(pl.col(date_col) >= start)
            if end is not None:
                query = query.filter(pl.col(date_col) <= end)
        return query

    def read(self, name: str) -> pl.DataFrame:
        """Read all published partitions in the specified sort order."""
        with self.read_snapshot() as read:
            return read(name)

    def read_stock_bars(
        self,
        ts_code: str,
        *,
        start: date | None = None,
        end: date | None = None,
        limit: int | None = None,
    ) -> pl.DataFrame:
        """Read one stock's daily bars with Parquet predicate pushdown."""
        with self.read_snapshot() as read:
            return read.read_stock_bars(ts_code, start=start, end=end, limit=limit)

    def market_date_bounds(self) -> tuple[date, date] | None:
        """Find available trading dates without materializing the quote columns."""
        with self.read_snapshot() as read:
            return read.market_date_bounds()

    def etf_date_bounds(self) -> tuple[date, date] | None:
        """Return the earliest and latest published etf_bars session."""
        with self.read_snapshot() as read:
            return read.etf_date_bounds()

    @contextmanager
    def read_snapshot(self, *, start: date | None = None) -> Iterator[SnapshotReader]:
        """Read a set of tables from one consistent workspace publication."""
        with pin_publication(self._data_dir) as directory, _STORAGE_LOCK.read_lock():
            yield SnapshotReader(
                directory, start, immutable=directory != self._data_dir
            )

    @contextmanager
    def duckdb_views(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """Keep the referenced files stable for the lifetime of the view session."""
        with (
            pin_publication(self._data_dir) as directory,
            _STORAGE_LOCK.read_lock(),
            duckdb.connect() as connection,
        ):
            pinned = ParquetStore(directory)
            for name, table in _TABLES.items():
                paths = pinned._files(name, table)
                for path in paths:
                    _check_parquet(path, table)
                if paths:
                    relation = connection.from_parquet(
                        [str(path) for path in paths], hive_partitioning=False
                    )
                    if name == "financial_pit":
                        missing = [
                            f"CAST(NULL AS {_DUCKDB_TYPES[dtype]}) AS {column}"
                            for column, dtype in _PIT_OPTIONAL_COLUMNS.items()
                            if column not in relation.columns
                        ]
                        if missing:
                            relation = relation.project(", ".join(["*", *missing]))
                else:
                    columns = ", ".join(
                        f"CAST(NULL AS {_DUCKDB_TYPES[dtype.base_type()]}) AS {column}"
                        for column, dtype in table.schema.items()
                    )
                    relation = connection.sql(f"SELECT {columns} WHERE false")
                relation.create_view(name)

            yield connection
