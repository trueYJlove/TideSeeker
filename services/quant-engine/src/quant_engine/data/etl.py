"""Checkpointed daily ingestion and atomic workspace publication."""

import json
import sqlite3
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from hashlib import sha256
from itertools import islice
from math import isfinite
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Literal
from uuid import UUID, uuid4

import polars as pl

from quant_engine.concurrency import JobCancellation
from quant_engine.config import WorkspaceConfig
from quant_engine.data.ashare_rules import (
    complete_daily_bars,
    validate_adjustment_continuity,
    validate_index_bar,
)
from quant_engine.data.base import (
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCancelled,
    ProviderError,
    Row,
    as_date,
    number,
    required_date,
)
from quant_engine.data.market_caps import reconcile_caps, valid_cap, write_mode
from quant_engine.data.pit import build_financial_pit, join_financial_asof
from quant_engine.data.providers._rows import portable_row
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.store import ParquetStore, SnapshotReader, replace_staged_file
from quant_engine.data.sync_errors import sync_failure
from quant_engine.data.sync_staging import staged_run
from quant_engine.data.sync_state import (
    SyncModes,
    acknowledge,
    cleanup_completed,
    reconcile_publication,
    sync_writer,
)
from quant_engine.db.sqlite import initialize_database, transaction
from quant_engine.db.sync_history import check_sync_run_id
from quant_engine.regime.classifier import build_market_regime

_SYNC_LOCK = Lock()
_STAGED_SCHEMA = {
    "scope": pl.String,
    "key": pl.String,
    "table": pl.String,
    "payload": pl.String,
}
Update = tuple[str, pl.DataFrame, int | None]


@dataclass(frozen=True)
class SyncResult:
    run_id: str
    status: Literal["DONE", "PARTIAL"]
    failures: tuple[tuple[Partition, str], ...] = ()


class SyncCancelled(Exception):
    """Raised after completed partition checkpoints have been persisted."""


@dataclass(frozen=True)
class _Fetched:
    partition: Partition
    data: Batch | None
    retries: int
    error: str | None = None
    cancelled: bool = False

    @property
    def rows(self) -> int:
        return sum(map(len, self.data.values())) if self.data is not None else 0


def _portable(frame: pl.DataFrame) -> Iterator[Row]:
    return (portable_row(row) for row in frame.iter_rows(named=True))


def _merge(old: pl.DataFrame, new: pl.DataFrame, keys: list[str]) -> pl.DataFrame:
    return pl.concat([old, new]).unique(subset=keys, keep="last")


def _load_daily_context(
    read: SnapshotReader,
    calendar: tuple[date, ...],
    window: DateRange,
    stocks: pl.DataFrame,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Load only the affected years, ST warmup sessions, and suspended anchors."""
    year_start = date(window.start.year, 1, 1)
    year_end = date(window.end.year, 12, 31)
    begin = bisect_left(calendar, window.start)
    warmup_day = (
        calendar[max(0, begin - 59)] if calendar and begin > 0 else window.start
    )
    scan_start = min(year_start, warmup_day)
    recent = read.scan("daily_bars", start=scan_start, end=year_end).collect()
    yearly_prior = recent.filter(pl.col("trade_date").is_between(year_start, year_end))
    rule_history = recent.filter(pl.col("trade_date") <= window.end)

    listed_codes = (
        set(
            stocks.filter(
                pl.col("list_date").is_not_null()
                & (pl.col("list_date") < window.start)
            )["ts_code"].to_list()
        )
        if not stocks.is_empty() and "list_date" in stocks.columns
        else set()
    )
    if listed_codes:
        already_active = (
            set(
                rule_history.filter(
                    (pl.col("trade_date") < window.start)
                    & ~pl.col("is_suspended")
                    & (pl.col("volume") > 0)
                )["ts_code"].to_list()
            )
            if not rule_history.is_empty()
            else set()
        )
        missing_active = sorted(listed_codes - already_active)
        if missing_active:
            older = read.prior_factor_bars(scan_start, missing_active, 1)
            if not older.is_empty():
                rule_history = (
                    pl.concat([older, rule_history])
                    .unique(subset=["ts_code", "trade_date"], keep="last")
                )
    return yearly_prior, rule_history


def _valuation_updates(
    read: SnapshotReader,
    prior: pl.DataFrame,
    daily: pl.DataFrame,
    valuation: pl.DataFrame,
    window: DateRange,
) -> Iterator[Update]:
    """Invalidate incompatible PE without rewriting a history of untouched marks."""
    keys = ["ts_code", "trade_date"]
    context = [*keys, "close", "is_suspended"]
    # With no fresh PE, avoid loading and sorting the full valuation table
    # unless a previously marked row in this window actually changed.
    if valuation.is_empty():
        marked = (
            read.scan("valuation_daily", start=window.start, end=window.end)
            .select(keys)
            .collect()
        )
        if marked.is_empty():
            return
        unmarked = daily.select(context).join(marked, on=keys, how="semi")
    else:
        unmarked = daily.select(context).join(valuation, on=keys, how="anti")
    if not unmarked.is_empty():
        previous = prior.filter(
            pl.col("trade_date").is_between(window.start, window.end)
        )
        unmarked = unmarked.join(previous.select(context), on=context, how="anti")
    if valuation.is_empty() and unmarked.is_empty():
        return
    retained = read("valuation_daily")
    if not unmarked.is_empty():
        retained = retained.join(unmarked.select(keys), on=keys, how="anti")
    if not valuation.is_empty():
        retained = _merge(retained, valuation, keys)
    yield "valuation_daily", retained, None


def _chunks(parts: Iterable[Partition], size: int) -> Iterator[list[Partition]]:
    remaining = iter(parts)
    while chunk := list(islice(remaining, size)):
        yield chunk


class IncrementalETL:
    def __init__(
        self,
        config: WorkspaceConfig,
        *,
        batch_parts: int = 100,
        batch_rows: int = 50_000,
        market_updated: Callable[[DateRange], None] | None = None,
    ) -> None:
        if batch_parts < 1 or batch_rows < 1:
            raise ValueError("Batch thresholds must be positive")
        self._config = config
        self._db = config.database_path
        self._staging = config.data_dir / ".staging"
        self.store = ParquetStore(config.data_dir)
        self._batch_parts = batch_parts
        self._batch_rows = batch_rows
        self._market_updated = market_updated

    def sync(
        self,
        window: DateRange,
        provider: BaseDataProvider | None = None,
        *,
        run_id: str | None = None,
        cancel_event: Event | None = None,
        progress_callback: Callable[[float, str, str], None] | None = None,
    ) -> SyncResult:
        """Sync a closed date window and resume any matching unfinished run."""
        source = provider or BaoStockProvider()
        with _SYNC_LOCK:
            try:
                with sync_writer(self._config.data_dir) as acquired:
                    if not acquired:
                        raise RuntimeError("Another sync is using this workspace")
                    return self._sync(
                        source, window, run_id, cancel_event, progress_callback
                    )
            finally:
                source.close()

    def _run(
        self,
        source: BaseDataProvider,
        window: DateRange,
        run_id: str | None,
    ) -> tuple[str, bool]:
        previous_scope = f"{window.start}:{window.end}:{source.identity}"
        scope = previous_scope
        if source.name == "local_parquet":
            fingerprint = sha256(source.identity.encode("utf-8")).hexdigest()
            scope = f"{window.start}:{window.end}:local_parquet:{fingerprint}"
        with transaction(self._db, immediate=True) as db:
            if previous_scope != scope:
                # Keep old partial runs resumable while removing their stored path.
                db.execute(
                    """UPDATE data_sync_runs SET sync_scope=?
                    WHERE provider=? AND sync_scope=?""",
                    (scope, source.name, previous_scope),
                )
            if run_id is None:
                row = db.execute(
                    """SELECT id FROM data_sync_runs
                    WHERE provider=? AND sync_scope=?
                    AND status IN ('RUNNING', 'PARTIAL')
                    ORDER BY rowid DESC LIMIT 1""",
                    (source.name, scope),
                ).fetchone()
                run_id = str(row[0]) if row is not None else str(uuid4())
            else:
                run_id = str(UUID(run_id))
            check_sync_run_id(db, run_id)
            row = db.execute(
                "SELECT provider, sync_scope, status FROM data_sync_runs WHERE id=?",
                (run_id,),
            ).fetchone()
            if row is None:
                db.execute(
                    """INSERT INTO data_sync_runs
                    (id, provider, sync_scope, status, created_at)
                    VALUES (?, ?, ?, 'RUNNING', ?)""",
                    (
                        run_id,
                        source.name,
                        scope,
                        datetime.now(UTC)
                        .isoformat(timespec="seconds")
                        .replace("+00:00", "Z"),
                    ),
                )
                return run_id, False
            if row[:2] != (source.name, scope):
                raise ValueError(
                    "Run belongs to a different data source or date window"
                )
            if row[2] == "DONE":
                return run_id, True
            db.execute(
                """UPDATE data_sync_runs SET status='RUNNING',
                created_at=COALESCE(created_at, ?) WHERE id=?""",
                (
                    datetime.now(UTC)
                    .isoformat(timespec="seconds")
                    .replace("+00:00", "Z"),
                    run_id,
                ),
            )
            return run_id, False

    def _plan(
        self,
        directory: Path,
        source: BaseDataProvider,
        window: DateRange,
        run_id: str,
        baseline: Path,
    ) -> tuple[tuple[date, ...], list[Partition]]:
        root = self._config.data_dir
        generation = baseline.name if baseline != root.resolve() else "flat"
        manifest = directory / "manifest.json"
        staged_run_files = staged_run(root, run_id)
        if manifest.is_file():
            contents = json.loads(manifest.read_text(encoding="utf-8"))
            if contents.get("generation") == generation:
                return (
                    tuple(date.fromisoformat(day) for day in contents["calendar"]),
                    [Partition(*item) for item in contents["partitions"]],
                )

        # Date, stock, reference and bulk partitions are not interchangeable:
        # without proof of a common baseline, re-plan this run's window. Clear
        # SQLite first so even a crash midway cannot certify stale fragments.
        with transaction(self._db, immediate=True) as db:
            db.execute("DELETE FROM sync_checkpoints WHERE run_id=?", (run_id,))
        if staged_run_files is not None:
            for path in staged_run_files[1]:
                path.unlink(missing_ok=True)

        calendar = tuple(sorted(set(source.calendar(window))))
        if not calendar or calendar[0] > window.end:
            raise ProviderError(
                "Provider returned no calendar coverage for the requested period"
            )
        parts = sorted(set(source.partitions(window, calendar)))
        staged = directory / "manifest.tmp"
        with staged.open("w", encoding="utf-8") as stream:
            json.dump(
                {
                    "generation": generation,
                    "calendar": [day.isoformat() for day in calendar],
                    "partitions": [(part.scope, part.key) for part in parts],
                },
                stream,
            )
        replace_staged_file(staged, manifest)
        return calendar, parts

    def _checkpoints(self, run_id: str) -> set[Partition]:
        with transaction(self._db) as db:
            rows = db.execute(
                """SELECT sync_scope, partition_key FROM sync_checkpoints
                WHERE run_id=? AND status='DONE'""",
                (run_id,),
            )
            return {Partition(scope, key) for scope, key in rows}

    def _register(self, run_id: str, parts: list[Partition]) -> None:
        with transaction(self._db, immediate=True) as db:
            db.executemany(
                """INSERT INTO sync_checkpoints (
                run_id, sync_scope, partition_key, status)
                VALUES (?, ?, ?, 'PENDING')
                ON CONFLICT (run_id, sync_scope, partition_key) DO NOTHING""",
                [(run_id, part.scope, part.key) for part in parts],
            )
            db.execute(
                """UPDATE sync_checkpoints SET status='DONE', error_message=NULL
                WHERE run_id=? AND sync_scope='plan'""",
                (run_id,),
            )

    @staticmethod
    def _fetch(
        source: BaseDataProvider,
        part: Partition,
        window: DateRange,
        sessions: frozenset[date],
    ) -> _Fetched:
        previous = source.retry_count
        try:
            data = source.fetch(part, window)
            if part.scope == "index":
                dates = {
                    required_date(row["trade_date"]) for row in data["index_daily"]
                }
                if missing := sessions - dates:
                    raise ProviderError(f"Missing {part.key} history on {min(missing)}")
            return _Fetched(part, data, source.retry_count - previous)
        except ProviderCancelled:
            return _Fetched(part, None, source.retry_count - previous, cancelled=True)
        except (
            ProviderError,
            KeyError,
            ValueError,
            OSError,
            pl.exceptions.PolarsError,
        ) as error:
            return _Fetched(
                part, None, source.retry_count - previous, sync_failure("fetch", error)
            )

    def _stage(
        self,
        run_id: str,
        directory: Path,
        sequence: int,
        fetched: list[_Fetched],
    ) -> None:
        contents: list[tuple[str, str, str, str | None]] = []
        for item in fetched:
            if item.data is None:
                continue
            scope, key = item.partition.scope, item.partition.key
            contents.append((scope, key, "", None))
            for table, rows in item.data.items():
                if not rows:
                    contents.append((scope, key, table, None))
                contents.extend(
                    (scope, key, table, json.dumps(row, allow_nan=False))
                    for row in rows
                )
        for fragment, first in enumerate(range(0, len(contents), self._batch_rows)):
            staged = directory / f"batch_{sequence:08d}_{fragment:08d}.parquet.tmp"
            chunk = contents[first : first + self._batch_rows]
            pl.DataFrame(chunk, schema=_STAGED_SCHEMA, orient="row").write_parquet(
                staged
            )
            replace_staged_file(staged, staged.with_suffix(""))
        with transaction(self._db, immediate=True) as db:
            db.executemany(
                """INSERT INTO sync_checkpoints (
                run_id, sync_scope, partition_key, status, rows_fetched,
                retry_count, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (run_id, sync_scope, partition_key) DO UPDATE SET
                status=excluded.status, rows_fetched=excluded.rows_fetched,
                retry_count=sync_checkpoints.retry_count+excluded.retry_count,
                error_message=excluded.error_message""",
                [
                    (
                        run_id,
                        item.partition.scope,
                        item.partition.key,
                        "DONE" if item.data is not None else "FAILED",
                        item.rows,
                        item.retries,
                        item.error,
                    )
                    for item in fetched
                ],
            )

    def _download(
        self,
        source: BaseDataProvider,
        window: DateRange,
        run_id: str,
        directory: Path,
        pending: Iterable[Partition],
        sessions: frozenset[date],
        cancel_event: Event | None,
        progress_callback: Callable[[float, str, str], None] | None,
    ) -> tuple[tuple[Partition, str], ...]:
        sequence = (
            max(
                (
                    int(file.stem.split("_")[1])
                    for file in directory.glob("batch_*.parquet")
                ),
                default=0,
            )
            + 1
        )
        buffer: list[_Fetched] = []
        failures: list[tuple[Partition, str]] = []
        row_count = 0
        workers = source.capabilities.max_concurrency
        remaining = list(pending)
        total = len(remaining)
        completed = 0
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for group in _chunks(remaining, workers):
                if cancel_event is not None and cancel_event.is_set():
                    raise SyncCancelled
                tasks = [
                    executor.submit(self._fetch, source, part, window, sessions)
                    for part in group
                ]
                cancelled = False
                for task in tasks:
                    item = task.result()
                    if item.cancelled:
                        cancelled = True
                        continue
                    buffer.append(item)
                    row_count += item.rows
                    if item.error is not None:
                        failures.append((item.partition, item.error))
                    if (
                        len(buffer) >= self._batch_parts
                        or row_count >= self._batch_rows
                    ):
                        self._stage(run_id, directory, sequence, buffer)
                        sequence += 1
                        buffer.clear()
                        row_count = 0
                    completed += 1
                if progress_callback is not None:
                    percent = 100.0 if total == 0 else completed * 100.0 / total
                    progress_callback(
                        percent, "SYNC_DOWNLOAD", f"{completed}/{total} partitions"
                    )
                if cancelled or (cancel_event is not None and cancel_event.is_set()):
                    if buffer:
                        self._stage(run_id, directory, sequence, buffer)
                        buffer.clear()
                    raise SyncCancelled
                if failures:
                    break
        if buffer:
            self._stage(run_id, directory, sequence, buffer)
        return tuple(failures)

    @staticmethod
    def _load(directory: Path, parts: list[Partition]) -> Batch:
        batches: dict[Partition, Batch] = {}
        for batch_file in sorted(directory.glob("batch_*.parquet")):
            for scope, key, table, payload in pl.read_parquet(batch_file).iter_rows():
                part = Partition(scope, key)
                if table == "":
                    # Prefer the latest fetch after a crash before checkpoint commit.
                    batches[part] = {}
                else:
                    rows = batches[part].setdefault(table, [])
                    if payload is not None:
                        rows.append(json.loads(payload))
        if any(part not in batches for part in parts):
            raise RuntimeError("Checkpoint data missing from staging")
        combined: Batch = defaultdict(list)
        for part in parts:
            for table, rows in batches[part].items():
                combined[table].extend(rows)
        return combined

    def _frame(self, name: str, rows: Iterable[Row]) -> pl.DataFrame:
        schema = self.store.schema(name)
        return pl.DataFrame(
            [
                {
                    key: as_date(row.get(key)) if dtype == pl.Date else row.get(key)
                    for key, dtype in schema.items()
                }
                for row in rows
            ],
            schema=schema,
            strict=False,
        )

    def _daily_updates(
        self,
        read: SnapshotReader,
        prior: pl.DataFrame,
        rule_history: pl.DataFrame,
        stocks: pl.DataFrame,
        reports: pl.DataFrame,
        intervals: pl.DataFrame,
        incoming: Batch,
        calendar: tuple[date, ...],
        window: DateRange,
        modes: SyncModes,
    ) -> Iterator[Update]:
        raw = incoming.get("daily_bars", [])
        marks: dict[tuple[str, date], float] = {}
        stock_codes = set(stocks["ts_code"].to_list())
        sessions = set(calendar)
        for row in [*incoming.pop("valuation_daily", []), *raw]:
            code, day = str(row["ts_code"]), required_date(row["trade_date"])
            if code not in stock_codes or day not in sessions:
                raise ValueError(
                    f"Daily row outside stock reference or calendar: {code} {day}"
                )
            pe = number(row.get("pe_ttm"))
            if (
                pe is not None
                and pe != 0
                and isfinite(pe)
                and window.start <= day <= window.end
            ):
                marks[(code, day)] = pe

        rows, inferred = complete_daily_bars(
            _portable(stocks),
            # History feeds rule evaluation, not fresh market-cap observations.
            _portable(rule_history.drop("total_mv", "circ_mv")),
            raw,
            _portable(intervals),
            calendar,
            window,
        )
        modes.st = ("INFERRED" if inferred else "EXACT") if rows else None
        daily = self._frame("daily_bars", rows)
        if not daily.is_empty():
            prior_rows = (
                rule_history.filter(pl.col("trade_date") < window.start)
                .sort(["ts_code", "trade_date"])
                .group_by("ts_code", maintain_order=True)
                .tail(1)
                .select(
                    "ts_code",
                    "trade_date",
                    "close",
                    "adj_factor",
                    "is_suspended",
                )
            )
            latest: dict[str, Row] = {
                str(row["ts_code"]): row for row in prior_rows.iter_rows(named=True)
            }
            for row in daily.sort(["ts_code", "trade_date"]).iter_rows(named=True):
                code = str(row["ts_code"])
                if row["is_suspended"]:
                    marks.pop((code, required_date(row["trade_date"])), None)
                else:
                    previous = latest.get(code)
                    if previous is not None:
                        validate_adjustment_continuity(previous, row)
                    latest[code] = row
        valuation = self._frame(
            "valuation_daily",
            (
                {"ts_code": code, "trade_date": day.isoformat(), "pe_ttm": value}
                for (code, day), value in marks.items()
            ),
        )
        if (
            marks
            and not reports.is_empty()
            and daily.select(
                (~valid_cap(pl.col("total_mv")) & ~pl.col("is_suspended")).any()
            ).item()
        ):
            daily = join_financial_asof(daily, reports).join(
                valuation, on=["ts_code", "trade_date"], how="left"
            )
            derived = pl.col("net_profit_ttm") * pl.col("pe_ttm")
            daily = daily.with_columns(
                pl.when((derived > 0) & derived.is_finite() & ~pl.col("is_suspended"))
                .then(derived)
                .alias("_estimate")
            ).select(*self.store.schema("daily_bars").names(), "_estimate")
        else:
            daily = daily.with_columns(pl.lit(None, pl.Float64).alias("_estimate"))
        kinds: set[str] = set()
        for year in range(window.start.year, window.end.year + 1):
            new = daily.filter(pl.col("trade_date").dt.year() == year)
            if not new.is_empty():
                old = prior.filter(pl.col("trade_date").dt.year() == year)
                bars, markers, used = reconcile_caps(
                    read, year, old, new, modes.supplied
                )
                kinds.update(used)
                yield "daily_bars", _merge(old, bars, ["ts_code", "trade_date"]), year
                if markers is not None:
                    yield "market_cap_sources", markers, year

        modes.valuation = write_mode(kinds)
        # v7 run rows accept only the two historical modes. Do not report
        # reused values or unverified imports as this provider's observations.
        if kinds and kinds <= {"NATIVE", "DERIVED_PE_TTM"}:
            modes.legacy_valuation = (
                "DERIVED_PE_TTM" if "DERIVED_PE_TTM" in kinds else "NATIVE"
            )

        yield from _valuation_updates(read, prior, daily, valuation, window)

    def _updates(
        self,
        read: SnapshotReader,
        incoming: Batch,
        calendar: tuple[date, ...],
        window: DateRange,
        modes: SyncModes,
    ) -> Iterator[Update]:
        stocks = _merge(
            read("stock_basic"),
            self._frame("stock_basic", incoming.get("stock_basic", [])),
            ["ts_code"],
        )
        modes.has_delisted = bool(stocks["is_delisted"].any())
        yield "stock_basic", stocks, None
        persisted = read("trade_calendar")
        new_calendar = pl.DataFrame(
            {"trade_date": calendar}, schema=self.store.schema("trade_calendar")
        )
        merged_calendar = _merge(persisted, new_calendar, ["trade_date"])
        yield "trade_calendar", merged_calendar, None

        intervals = _merge(
            read("st_intervals"),
            self._frame("st_intervals", incoming.get("st_intervals", [])),
            ["ts_code", "start_date"],
        )
        if not intervals.is_empty():
            yield "st_intervals", intervals, None
        reports = read("financial_pit")
        if incoming.get("financial_reports"):
            published_sessions = tuple(merged_calendar["trade_date"].sort().to_list())
            index_dates = set(read("index_daily")["trade_date"].to_list())
            index_dates.update(
                required_date(row["trade_date"])
                for table in ("index_daily", "daily_bars")
                for row in incoming.get(table, ())
            )
            covered = set(published_sessions)
            missing = sorted(
                day
                for day in index_dates - covered
                if window.history_start <= day <= window.end
            )
            if missing:
                raise ValueError(
                    f"Trading calendar omits observed session {missing[0]}"
                )
            reports = self._frame(
                "financial_pit",
                build_financial_pit(
                    incoming["financial_reports"],
                    _portable(reports),
                    published_sessions,
                    history_start=window.history_start,
                    sample_end=window.end,
                ),
            )
            modes.pit = (
                "STATUTORY_FALLBACK"
                if reports["is_statutory_fallback"].any()
                else "EXACT_ANN_DATE"
            )
            yield "financial_pit", reports, None

        if "daily_bars" in incoming:
            covered = set(
                str(row["ts_code"]) for row in incoming.get("stock_basic", [])
            )
            active = (
                stocks.filter(pl.col("ts_code").is_in(sorted(covered)))
                if covered
                else stocks
            )
            yearly_prior, rule_history = _load_daily_context(
                read, calendar, window, active
            )
            yield from self._daily_updates(
                read,
                yearly_prior,
                rule_history,
                active,
                reports,
                intervals,
                incoming,
                calendar,
                window,
                modes,
            )

        if incoming.get("index_daily"):
            for row in incoming["index_daily"]:
                validate_index_bar(row)
        for name, keys in (
            ("index_daily", ["index_code", "trade_date"]),
            ("valuation_daily", ["ts_code", "trade_date"]),
            (
                "risk_events",
                ["ts_code", "event_date", "event_type", "ann_date", "summary"],
            ),
        ):
            if incoming.get(name):
                yield (
                    name,
                    _merge(read(name), self._frame(name, incoming[name]), keys),
                    None,
                )

        if (
            "daily_bars" in incoming
            or "index_daily" in incoming
            or not persisted.equals(merged_calendar)
        ):
            yield "market_regime_daily", build_market_regime(read), None

    @staticmethod
    @contextmanager
    def _bridge_cancel(
        source: BaseDataProvider, cancel_event: Event | None
    ) -> Iterator[None]:
        if cancel_event is None:
            yield
            return
        stop = Event()

        def watch() -> None:
            while not stop.is_set():
                if cancel_event.wait(0.05):
                    source.abort()
                    return

        thread = Thread(target=watch, name="etl-cancel-bridge", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=1.0)

    def _sync(
        self,
        source: BaseDataProvider,
        window: DateRange,
        run_id: str | None,
        cancel_event: Event | None,
        progress_callback: Callable[[float, str, str], None] | None,
    ) -> SyncResult:
        initialize_database(self._db)
        if cancel_event is not None and cancel_event.is_set():
            raise SyncCancelled
        baseline = reconcile_publication(self._config)
        run_id, done = self._run(source, window, run_id)
        if progress_callback is not None:
            progress_callback(0.0, "SYNC_PLAN", "Planning partitions")
        directory = self._staging / f"run_{run_id}"
        if directory.resolve().parent != self._staging.resolve():
            raise RuntimeError(
                "Run staging path escapes the workspace staging directory"
            )
        if done:
            cleanup_completed(self._config, run_id)
            return SyncResult(run_id, "DONE")
        directory.mkdir(parents=True, exist_ok=True)
        with self._bridge_cancel(source, cancel_event):
            try:
                calendar, parts = self._plan(
                    directory, source, window, run_id, baseline
                )
            except (
                ProviderError,
                OSError,
                ValueError,
                KeyError,
                pl.exceptions.PolarsError,
            ) as error:
                if isinstance(error, ProviderCancelled) or (
                    cancel_event is not None and cancel_event.is_set()
                ):
                    with transaction(self._db, immediate=True) as db:
                        db.execute(
                            "UPDATE data_sync_runs SET status='PARTIAL' WHERE id=?",
                            (run_id,),
                        )
                    raise SyncCancelled from error
                message = sync_failure("plan", error)
                plan = Partition("plan", "metadata")
                self._stage(
                    run_id,
                    directory,
                    0,
                    [_Fetched(plan, None, source.retry_count, message)],
                )
                return self._partial(run_id, ((plan, message),))
            self._register(run_id, parts)
            done_parts = self._checkpoints(run_id)
            try:
                failures = self._download(
                    source,
                    window,
                    run_id,
                    directory,
                    (part for part in parts if part not in done_parts),
                    frozenset(
                        day for day in calendar if window.start <= day <= window.end
                    ),
                    cancel_event,
                    progress_callback,
                )
            except SyncCancelled:
                with transaction(self._db, immediate=True) as db:
                    db.execute(
                        "UPDATE data_sync_runs SET status='PARTIAL' WHERE id=?",
                        (run_id,),
                    )
                raise
        if cancel_event is not None and cancel_event.is_set():
            with transaction(self._db, immediate=True) as db:
                db.execute(
                    "UPDATE data_sync_runs SET status='PARTIAL' WHERE id=?", (run_id,)
                )
            raise SyncCancelled
        if failures:
            return self._partial(run_id, failures)

        incoming = self._load(directory, parts)
        modes = SyncModes(
            supplied="UNKNOWN" if source.name == "local_parquet" else "NATIVE"
        )

        def check_cancel() -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise SyncCancelled

        def build(read: SnapshotReader) -> Iterator[Update]:
            check_cancel()
            for update in self._updates(read, incoming, calendar, window, modes):
                check_cancel()
                yield update
            modes.record(read.directory, run_id)

        def before_switch() -> None:
            if isinstance(cancel_event, JobCancellation):
                if not cancel_event.begin_publication():
                    raise SyncCancelled
            else:
                check_cancel()

        try:
            check_cancel()
            if isinstance(source, BaoStockProvider):
                # Earlier versions staged ambiguous BaoStock profit under this key.
                # Keep the downloaded market data and use only dated issuer disclosures.
                incoming.pop("financial_reports", None)
                reports = source.disclosure_reports(window)
                if reports:
                    incoming["financial_reports"] = reports
            self.store.apply_updates(build, before_switch, baseline)
        except SyncCancelled:
            self._partial(run_id, ())
            raise
        except (ValueError, OSError, sqlite3.Error, pl.exceptions.PolarsError) as error:
            message = sync_failure("publish", error)
            publication = Partition("publish", "workspace")
            self._stage(run_id, directory, 0, [_Fetched(publication, None, 0, message)])
            return self._partial(run_id, ((publication, message),))
        if self._market_updated is not None and "daily_bars" in incoming:
            self._market_updated(window)
        acknowledge(self._config, run_id, modes)
        return SyncResult(run_id, "DONE")

    def _partial(
        self, run_id: str, failures: tuple[tuple[Partition, str], ...]
    ) -> SyncResult:
        with transaction(self._db) as db:
            db.execute(
                "UPDATE data_sync_runs SET status='PARTIAL' WHERE id=?", (run_id,)
            )
        return SyncResult(run_id, "PARTIAL", failures)
