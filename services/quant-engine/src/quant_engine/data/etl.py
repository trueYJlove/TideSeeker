"""Checkpointed daily ingestion and atomic workspace publication."""

import json
import logging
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
    validate_stock_bar,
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
from quant_engine.data.industry_history import (
    merge_industry_history,
    merge_industry_snapshots,
)
from quant_engine.data.market_caps import reconcile_caps, valid_cap, write_mode
from quant_engine.data.market_repair import RepairUnavailable
from quant_engine.data.pit import build_financial_pit, join_financial_asof
from quant_engine.data.providers._bao_units import FactorContext
from quant_engine.data.providers._rows import portable_row
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.store import ParquetStore, SnapshotReader, replace_staged_file
from quant_engine.data.sync_errors import (
    MarketValidationError,
    ValidationCode,
    persisted_sync_error,
    public_sync_diagnostic,
    public_sync_error,
    sync_failure,
)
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
_STOCK_ERRORS = {
    ValidationCode.ADJUSTMENT,
    ValidationCode.PRICE,
    ValidationCode.UNITS,
    ValidationCode.REPAIR_MISMATCH,
}
_MAX_SKIP_FAILED_STOCKS = 20
_MAX_SKIP_FAILED_RATIO = 0.01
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
    status: Literal["DONE", "PARTIAL", "REVIEW_REQUIRED"]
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
    error_date: str | None = None
    error_check: str | None = None

    @property
    def rows(self) -> int:
        return sum(map(len, self.data.values())) if self.data is not None else 0


def _portable(frame: pl.DataFrame) -> Iterator[Row]:
    return (portable_row(row) for row in frame.iter_rows(named=True))


def merge_etf_bars(existing: pl.DataFrame, incoming: pl.DataFrame) -> pl.DataFrame:
    """Merge ETF bars while keeping adj_factor continuous across sync seams."""
    if existing.is_empty():
        return (
            incoming.unique(subset=["ts_code", "trade_date"], keep="last").sort(
                "ts_code", "trade_date"
            )
            if not incoming.is_empty()
            else existing
        )
    if incoming.is_empty():
        return existing
    scaled_chunks: list[pl.DataFrame] = []
    for code in incoming["ts_code"].unique().sort().to_list():
        inc = incoming.filter(pl.col("ts_code") == code).sort("trade_date")
        old = existing.filter(pl.col("ts_code") == code).sort("trade_date")
        scale = 1.0
        if not old.is_empty() and not inc.is_empty():
            overlap = old.select(
                "trade_date", pl.col("adj_factor").alias("old_af")
            ).join(
                inc.select("trade_date", pl.col("adj_factor").alias("new_af")),
                on="trade_date",
                how="inner",
            )
            if not overlap.is_empty():
                first = overlap.sort("trade_date").row(0, named=True)
                old_af = float(first["old_af"])
                new_af = float(first["new_af"])
                if old_af > 0 and new_af > 0:
                    scale = old_af / new_af
            else:
                old_last = old.row(-1, named=True)
                inc_first = inc.row(0, named=True)
                if inc_first["trade_date"] > old_last["trade_date"]:
                    old_close = old_last["close"]
                    old_af = old_last["adj_factor"]
                    new_pre = inc_first["pre_close"]
                    new_af = inc_first["adj_factor"]
                    if (
                        old_close
                        and old_af
                        and new_pre
                        and new_af
                        and old_close > 0
                        and old_af > 0
                        and new_pre > 0
                        and new_af > 0
                    ):
                        ex_ratio = float(old_close) / float(new_pre)
                        af_step = float(new_af) / float(old_af)
                        gap = ex_ratio / af_step if af_step > 0 else 1.0
                        if abs(gap - 1.0) > 0.02:
                            nearest = round(gap)
                            scale = (
                                float(nearest)
                                if nearest >= 2
                                and abs(gap - nearest) / nearest < 0.01
                                else gap
                            )
        if abs(scale - 1.0) > 1e-9:
            inc = inc.with_columns(
                (pl.col("adj_factor") * scale).alias("adj_factor")
            )
        scaled_chunks.append(inc)
    combined = pl.concat([existing, *scaled_chunks], how="vertical")
    return combined.unique(subset=["ts_code", "trade_date"], keep="last").sort(
        "ts_code", "trade_date"
    )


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
                pl.col("list_date").is_not_null() & (pl.col("list_date") < window.start)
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
                rule_history = pl.concat([older, rule_history]).unique(
                    subset=["ts_code", "trade_date"], keep="last"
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
        repair_revision: int | None = None,
        skip_failed_stocks: bool = False,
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
                        source,
                        window,
                        run_id,
                        cancel_event,
                        progress_callback,
                        repair_revision,
                        skip_failed_stocks=skip_failed_stocks,
                    )
            finally:
                source.close()

    def _run(
        self,
        source: BaseDataProvider,
        window: DateRange,
        run_id: str | None,
        *,
        repairing: bool,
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
            held = db.execute(
                """SELECT id FROM data_sync_runs WHERE provider=? AND sync_scope=?
                AND review_issues_json IS NOT NULL
                AND status NOT IN ('DONE','SUCCEEDED')
                ORDER BY rowid DESC LIMIT 1""",
                (source.name, scope),
            ).fetchone()
            if held is not None and run_id is not None and str(UUID(run_id)) != held[0]:
                raise RepairUnavailable("This window already has a held sync")
            if held is not None:
                run_id = str(held[0])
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
            if source.name == "baostock":
                self._hold_review(db, run_id, force=repairing)
            if row[2] == "REVIEW_REQUIRED":
                return run_id, False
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
                rows = [
                    row
                    for row in data["index_daily"]
                    if required_date(row["trade_date"]) in sessions
                ]
                dates = {required_date(row["trade_date"]) for row in rows}
                if missing := sessions - dates:
                    fallback = source.fetch_index_fallback(part, window)
                    if fallback is not None:
                        rows = [
                            row
                            for row in fallback["index_daily"]
                            if required_date(row["trade_date"]) in sessions
                        ]
                        dates = {required_date(row["trade_date"]) for row in rows}
                        missing = sessions - dates
                if missing:
                    raise ProviderError(f"Missing {part.key} history on {min(missing)}")
                data = {**data, "index_daily": rows}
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
            diagnostic = error if isinstance(error, MarketValidationError) else None
            return _Fetched(
                part,
                None,
                source.retry_count - previous,
                sync_failure("fetch", error),
                error_date=diagnostic.trade_date.isoformat()
                if diagnostic and diagnostic.trade_date
                else None,
                error_check=diagnostic.check if diagnostic else None,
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
                        persisted_sync_error(
                            item.error, item.error_date, item.error_check
                        ),
                    )
                    for item in fetched
                ],
            )
            if any(item.error in _STOCK_ERRORS for item in fetched):
                self._hold_review(db, run_id)

    @staticmethod
    def _hold_review(
        db: sqlite3.Connection, run_id: str, *, force: bool = False
    ) -> None:
        row = db.execute(
            "SELECT provider, review_issues_json FROM data_sync_runs WHERE id=?",
            (run_id,),
        ).fetchone()
        if row is None or row[0] != "baostock":
            return
        previous = [] if row[1] is None else json.loads(row[1])
        issues = {
            (item["partition_key"], item["error_message"], item["error_date"]): item
            for item in previous
        }
        for key, error in db.execute(
            """SELECT partition_key, error_message FROM sync_checkpoints
            WHERE run_id=? AND status='FAILED' AND sync_scope='stock'""",
            (run_id,),
        ):
            code = public_sync_error(error)
            if code not in _STOCK_ERRORS:
                continue
            diagnostic = public_sync_diagnostic(error)
            issues[(key, code, diagnostic["error_date"])] = {
                "partition_key": key,
                "error_message": code,
                **diagnostic,
            }
        if force or issues:
            db.execute(
                "UPDATE data_sync_runs SET review_issues_json=? WHERE id=?",
                (json.dumps(list(issues.values())), run_id),
            )

    def _awaiting_review(self, run_id: str) -> bool:
        with transaction(self._db) as db:
            return (
                db.execute(
                    """SELECT 1 FROM data_sync_runs WHERE id=?
                AND review_issues_json IS NOT NULL""",
                    (run_id,),
                ).fetchone()
                is not None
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
                stop_after_group = False
                for task in tasks:
                    item = task.result()
                    if item.cancelled:
                        cancelled = True
                        continue
                    buffer.append(item)
                    row_count += item.rows
                    if item.error is not None:
                        failures.append((item.partition, item.error))
                        # Isolate only stock data defects. They still block publication,
                        # but not unrelated downloads. Shared failures stop the run.
                        if (
                            item.partition.scope != "stock"
                            or item.error not in _STOCK_ERRORS
                        ):
                            stop_after_group = True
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
                if stop_after_group:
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
        *,
        skipped_codes: frozenset[str] = frozenset(),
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
        if incoming.get("industry_history"):
            merge_mode: Literal["snapshot", "intervals"] = (
                "intervals" if modes.supplied == "UNKNOWN" else "snapshot"
            )
            merged_industry = merge_industry_history(
                read("industry_history"),
                self._frame("industry_history", incoming["industry_history"]),
                mode=merge_mode,
            )
            yield "industry_history", merged_industry, None
        if incoming.get("industry_snapshots"):
            merged_snapshots = merge_industry_snapshots(
                read("industry_snapshots"),
                self._frame("industry_snapshots", incoming["industry_snapshots"]),
            )
            yield "industry_snapshots", merged_snapshots, None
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
            if skipped_codes:
                active = active.filter(~pl.col("ts_code").is_in(sorted(skipped_codes)))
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

        if incoming.get("etf_bars"):
            yield (
                "etf_bars",
                merge_etf_bars(
                    read("etf_bars"), self._frame("etf_bars", incoming["etf_bars"])
                ),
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

    def repair_candidates(
        self,
        window: DateRange,
        run_id: str,
        revision: int,
        baseline: Path,
        corrected_codes: set[str],
        *,
        skip_failed_stocks: bool = False,
    ) -> set[Partition]:
        """Reject stale staging instead of falling back to a full download."""
        root = self._config.data_dir
        generation = baseline.name if baseline != root.resolve() else "flat"
        result = staged_run(root, run_id)
        if result is None:
            raise RepairUnavailable("Original staging is missing")
        directory, files = result
        try:
            manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
            if manifest["generation"] != generation:
                raise RepairUnavailable("Published data has changed since this sync")
            parts = {Partition(*entry) for entry in manifest["partitions"]}
        except (OSError, ValueError, TypeError, KeyError) as error:
            if isinstance(error, RepairUnavailable):
                raise
            raise RepairUnavailable("Original staging manifest is invalid") from error
        with transaction(self._db) as db:
            row = db.execute(
                """SELECT provider, sync_scope, status, record_revision
                FROM data_sync_runs WHERE id=?""",
                (run_id,),
            ).fetchone()
            if (
                row is None
                or row[0] != "baostock"
                or row[1] != f"{window.start}:{window.end}:baostock"
                or row[2] not in {"PARTIAL", "FAILED"}
                or row[3] != revision
            ):
                raise RepairUnavailable("Original sync record changed")
            records = {
                Partition(scope, key): (state, rows, error_msg)
                for scope, key, state, rows, error_msg in db.execute(
                    """SELECT sync_scope, partition_key, status, rows_fetched,
                    error_message FROM sync_checkpoints WHERE run_id=?""",
                    (run_id,),
                )
                if scope not in {"plan", "publish"}
            }
        pending = {
            part for part, (state, _, _) in records.items() if state == "PENDING"
        }
        failed = {part for part, (state, _, _) in records.items() if state == "FAILED"}
        parquet = [file for file in files if file.suffix == ".parquet"]
        if (
            records.keys() != parts
            or pending
            or not failed
            or not all(part.scope == "stock" for part in failed)
            or not parquet
        ):
            raise RepairUnavailable(
                "Repair requires a finished download with failed stocks only"
            )
        if skip_failed_stocks:
            stock_total = sum(1 for part in parts if part.scope == "stock")
            if (
                corrected_codes
                or stock_total == 0
                or len(failed) > _MAX_SKIP_FAILED_STOCKS
                or len(failed) / stock_total > _MAX_SKIP_FAILED_RATIO
                or any(
                    public_sync_error(records[part][2]) not in _STOCK_ERRORS
                    for part in failed
                )
            ):
                raise RepairUnavailable(
                    "Skip-failed publish requires <=20 and <=1% bad stock partitions"
                )
        elif not corrected_codes.issubset({part.key for part in failed}):
            raise RepairUnavailable(
                "Repair requires a finished download with failed stocks only"
            )
        try:
            staged_counts = (
                pl.scan_parquet(sorted(parquet), include_file_paths="batch_path")
                .with_columns(
                    pl.col("batch_path")
                    .str.extract(r"batch_(\d{8})_")
                    .alias("sequence")
                )
                .group_by("scope", "key", "sequence")
                .agg(
                    pl.col("payload").count().alias("rows"),
                    (pl.col("table") == "").sum().alias("markers"),
                )
                .sort("sequence")
                .unique(subset=["scope", "key"], keep="last")
                .select("scope", "key", "rows", "markers")
                .collect()
            )
        except (OSError, pl.exceptions.PolarsError) as error:
            raise RepairUnavailable(
                "Original staging fragments cannot be read"
            ) from error
        stats = {
            Partition(scope, key): (rows, markers)
            for scope, key, rows, markers in staged_counts.iter_rows()
        }
        if any(
            stats.get(part) != (rows, 1)
            for part, (state, rows, _) in records.items()
            if state == "DONE"
        ):
            raise RepairUnavailable("Completed staging fragments are incomplete")
        return failed

    def _sync(  # noqa: C901
        self,
        source: BaseDataProvider,
        window: DateRange,
        run_id: str | None,
        cancel_event: Event | None,
        progress_callback: Callable[[float, str, str], None] | None,
        repair_revision: int | None,
        *,
        skip_failed_stocks: bool = False,
    ) -> SyncResult:
        initialize_database(self._db)
        if cancel_event is not None and cancel_event.is_set():
            raise SyncCancelled
        baseline = reconcile_publication(self._config)
        repair_parts = None
        if skip_failed_stocks and repair_revision is None:
            raise RepairUnavailable(
                "Skipping failed stocks requires the original BaoStock run"
            )
        if repair_revision is not None:
            if run_id is None or not isinstance(source, BaoStockProvider):
                raise RepairUnavailable("Repair requires the original BaoStock run")
            repair_parts = self.repair_candidates(
                window,
                run_id,
                repair_revision,
                baseline,
                set(source.market_corrections),
                skip_failed_stocks=skip_failed_stocks,
            )
        run_id, done = self._run(
            source, window, run_id, repairing=repair_parts is not None
        )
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
        with transaction(self._db) as db:
            if db.execute(
                "SELECT status FROM data_sync_runs WHERE id=?", (run_id,)
            ).fetchone() == ("REVIEW_REQUIRED",):
                return SyncResult(run_id, "REVIEW_REQUIRED")
        directory.mkdir(parents=True, exist_ok=True)
        with self._bridge_cancel(source, cancel_event):
            try:
                calendar, parts = self._plan(
                    directory, source, window, run_id, baseline
                )
                if isinstance(source, BaoStockProvider):
                    with transaction(self._db) as db:
                        trusted = (
                            db.execute(
                                """SELECT 1 FROM sync_provenance
                                WHERE singleton=1 AND provider='baostock'
                                AND NOT EXISTS (
                                    SELECT 1 FROM data_sync_runs
                                    WHERE status IN ('DONE', 'SUCCEEDED')
                                    AND provider!='baostock'
                                )"""
                            ).fetchone()
                            is not None
                        )
                    with self.store.read_snapshot() as read:
                        source.factor_context = FactorContext.load(
                            read, window, calendar, trusted=trusted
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
            failures: tuple[tuple[Partition, str], ...]
            if skip_failed_stocks and repair_parts is not None:
                failures = ()
            else:
                try:
                    failures = self._download(
                        source,
                        window,
                        run_id,
                        directory,
                        (
                            part
                            for part in parts
                            if (
                                part in repair_parts
                                if repair_parts is not None
                                else part not in done_parts
                            )
                        ),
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

        skipped_parts = (
            repair_parts if (skip_failed_stocks and repair_parts is not None) else set()
        )
        skipped_codes = frozenset(part.key for part in skipped_parts)
        load_parts = (
            [part for part in parts if part not in skipped_parts]
            if skipped_parts
            else parts
        )
        incoming = self._load(directory, load_parts)
        if skip_failed_stocks and skipped_parts:
            bad = self._late_stock_issues(incoming, load_parts, window)
            if bad:
                self._stage(run_id, directory, 0, bad)
                return self._partial(
                    run_id,
                    tuple(
                        (record.partition, record.error or ValidationCode.UNITS)
                        for record in bad
                    ),
                )
            logging.getLogger(__name__).warning(
                "SYNC_PUBLISH_SKIPPING_FAILED_STOCKS run_id=%s skipped=%s",
                run_id,
                sorted(skipped_codes),
            )
        elif self._awaiting_review(run_id):
            # Download completion is not market approval. Local validation can
            # find more errors, but cannot clear a hold or switch CURRENT.
            bad = self._late_stock_issues(incoming, parts, window)
            if bad:
                self._stage(run_id, directory, 0, bad)
                return self._partial(
                    run_id,
                    tuple(
                        (record.partition, record.error or ValidationCode.UNITS)
                        for record in bad
                    ),
                )
            with transaction(self._db, immediate=True) as db:
                db.execute(
                    "UPDATE data_sync_runs SET status='REVIEW_REQUIRED' WHERE id=?",
                    (run_id,),
                )
            return SyncResult(run_id, "REVIEW_REQUIRED")
        modes = SyncModes(
            supplied="UNKNOWN" if source.name == "local_parquet" else "NATIVE",
            skipped_stock_count=len(skipped_codes),
        )

        def check_cancel() -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise SyncCancelled

        def build(read: SnapshotReader) -> Iterator[Update]:
            check_cancel()
            if isinstance(source, BaoStockProvider):
                for converted in source.factor_context.updates(
                    read, incoming.get("daily_bars", [])
                ):
                    check_cancel()
                    yield converted
            for update in self._updates(
                read,
                incoming,
                calendar,
                window,
                modes,
                skipped_codes=skipped_codes,
            ):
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
            if isinstance(source, BaoStockProvider) and message in {
                ValidationCode.PRICE,
                ValidationCode.UNITS,
            }:
                bad = self._late_stock_issues(incoming, parts, window)
                if bad:
                    self._stage(run_id, directory, 0, bad)
                    with transaction(self._db, immediate=True) as db:
                        db.execute(
                            "DELETE FROM sync_checkpoints WHERE run_id=? "
                            "AND sync_scope='publish' AND status='FAILED'",
                            (run_id,),
                        )
                    return self._partial(
                        run_id,
                        tuple(
                            (record.partition, record.error or message)
                            for record in bad
                        ),
                    )
            publication = Partition("publish", "workspace")
            self._stage(run_id, directory, 0, [_Fetched(publication, None, 0, message)])
            return self._partial(run_id, ((publication, message),))
        if self._market_updated is not None and "daily_bars" in incoming:
            self._market_updated(window)
        acknowledge(self._config, run_id, modes)
        return SyncResult(run_id, "DONE")

    @staticmethod
    def _late_stock_issues(
        incoming: Batch,
        parts: list[Partition],
        window: DateRange,
    ) -> list[_Fetched]:
        """Localize late price/quantity errors before offering a scoped retry."""
        known = {part.key: part for part in parts if part.scope == "stock"}
        bad: dict[str, _Fetched] = {}
        first, last = window.start.isoformat(), window.end.isoformat()
        for row in incoming.get("daily_bars", ()):
            code = str(row.get("ts_code"))
            day = str(row.get("trade_date"))
            if (
                code not in known
                or code in bad
                or not first <= day <= last
                or row.get("is_suspended")
                or number(row.get("volume")) == 0
            ):
                continue
            try:
                validate_stock_bar(row)
            except MarketValidationError as error:
                bad[code] = _Fetched(
                    known[code],
                    None,
                    0,
                    error.code.value,
                    error_date=day,
                    error_check=error.check,
                )
        return list(bad.values())

    def _partial(
        self, run_id: str, failures: tuple[tuple[Partition, str], ...]
    ) -> SyncResult:
        with transaction(self._db, immediate=True) as db:
            db.execute(
                "UPDATE data_sync_runs SET status='PARTIAL' WHERE id=?", (run_id,)
            )
        return SyncResult(run_id, "PARTIAL", failures)
