import os
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from stat import S_IMODE
from threading import Barrier, Event

import duckdb
import polars as pl
import pytest
from polars.testing import assert_frame_equal

from quant_engine.concurrency import StorageRWLock
from quant_engine.config import initialize_workspace, workspace_dir
from quant_engine.data import store
from quant_engine.db.sqlite import initialize_database, transaction


def test_workspace_override(workspace: Path) -> None:
    assert workspace_dir() == workspace.resolve()


def test_workspace_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUANT_WORKSPACE_DIR", raising=False)
    assert workspace_dir() == Path.home() / ".a-share-quant-workbench"


def test_initialize_workspace(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TUSHARE_TOKEN", "test-token")
    config = initialize_workspace()
    config_path = workspace / "config.json"
    if os.name != "nt":
        assert S_IMODE(config_path.stat().st_mode) == 0o600
    assert config.database_path == workspace / "workspace.db"
    assert (config.data_dir / ".staging").is_dir()
    assert config.tushare_token == "test-token"
    assert "test-token" not in repr(config)
    assert "test-token" not in config_path.read_text(encoding="utf-8")

    config_path.write_text('{"profile": "local"}', encoding="utf-8")
    assert initialize_workspace().settings == {"profile": "local"}


def test_database_wal_and_rollback(workspace: Path) -> None:
    path = workspace / "review.sqlite3"
    with transaction(path) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert connection.execute("PRAGMA synchronous").fetchone() == (1,)
        assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
        connection.execute("CREATE TABLE review (id INTEGER PRIMARY KEY)")
        connection.execute("INSERT INTO review VALUES (1)")

    with pytest.raises(ValueError), transaction(path) as connection:
        connection.execute("INSERT INTO review VALUES (2)")
        raise ValueError("rollback")

    with transaction(path) as connection:
        assert connection.execute("SELECT id FROM review").fetchall() == [(1,)]


def test_database_migration_creates_v3_tables(workspace: Path) -> None:
    path = workspace / "workspace.db"
    initialize_database(path)
    with transaction(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (10,)
        names = connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")
        assert {name for (name,) in names} == {
            "data_sync_runs",
            "sync_provenance",
            "retired_sync_runs",
            "pending_backtest_purges",
            "purged_strategies",
            "sync_checkpoints",
            "strategies",
            "daily_screening_snapshots",
            "screening_candidates",
            "screening_annotations",
            "trading_accounts",
            "account_cash_flows",
            "trade_journal",
            "backtest_runs",
            "background_jobs",
        }
        journal_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(trade_journal)")
        }
        assert {"snapshot_id", "note", "created_at", "updated_at"} <= journal_columns
        strategy_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(strategies)")
        }
        assert "updated_at" in strategy_columns
        index_names = {
            row[1] for row in connection.execute("PRAGMA index_list(trade_journal)")
        }
        assert {
            "idx_trade_journal_entry_date",
            "idx_trade_journal_ts_code",
            "idx_trade_journal_snapshot_id",
        } <= index_names
        snapshot_fk = connection.execute(
            "PRAGMA foreign_key_list(trade_journal)"
        ).fetchall()
        assert any(
            row[2] == "daily_screening_snapshots"
            and row[3] == "snapshot_id"
            and row[6].upper() == "SET NULL"
            for row in snapshot_fk
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """INSERT INTO sync_checkpoints
                (run_id, sync_scope, partition_key, status) VALUES (?, ?, ?, ?)""",
                ("unknown", "bars", "1", "DONE"),
            )
        connection.execute(
            "INSERT INTO data_sync_runs (id, provider, sync_scope, status) "
            "VALUES (?, ?, ?, ?)",
            ("run", "local", "bars", "PENDING"),
        )

    initialize_database(path)
    with transaction(path) as connection:
        runs = connection.execute("SELECT id FROM data_sync_runs").fetchall()
        assert runs == [("run",)]


def test_failed_database_migration_leaves_previous_schema(workspace: Path) -> None:
    path = workspace / "workspace.db"
    with transaction(path) as connection:
        connection.execute("CREATE TABLE strategies (legacy TEXT)")

    with pytest.raises(sqlite3.OperationalError, match="strategies"):
        initialize_database(path)

    with transaction(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (0,)
        names = connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")
        assert names.fetchall() == [("strategies",)]


def test_concurrent_workspace_and_database_initialization(workspace: Path) -> None:
    path = workspace / "workspace.db"
    ready = Barrier(4)

    def migrate() -> None:
        ready.wait(timeout=5)
        assert initialize_workspace().settings == {}
        ready.wait(timeout=5)
        initialize_database(path)

    with ThreadPoolExecutor(max_workers=4) as executor:
        tasks = [executor.submit(migrate) for _ in range(4)]
        for task in tasks:
            task.result(timeout=15)

    with transaction(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (10,)


def test_writer_waits_for_all_readers() -> None:
    lock = StorageRWLock()
    reading = Event()
    release_reader = Event()
    writer_started = Event()
    writing = Event()

    def read() -> None:
        with lock.read_lock():
            reading.set()
            assert release_reader.wait(5)

    def write() -> None:
        writer_started.set()
        with lock.write_lock():
            writing.set()

    with ThreadPoolExecutor(max_workers=2) as executor:
        with lock.read_lock():
            reader = executor.submit(read)
            try:
                assert reading.wait(5)
                writer = executor.submit(write)
                assert writer_started.wait(5)
                assert not writing.is_set()
                release_reader.set()
                reader.result(timeout=5)
                assert not writing.is_set()
            finally:
                release_reader.set()
        writer.result(timeout=5)
    assert writing.is_set()


def test_publish_replaces_existing_file(workspace: Path) -> None:
    staged = workspace / "staged"
    destination = workspace / "published"
    lock = StorageRWLock()
    staged.write_bytes(b"new data")
    destination.write_bytes(b"previous data")

    store.publish_staged_file(staged, destination, lock)

    with lock.read_lock():
        assert destination.read_bytes() == b"new data"
    assert not staged.exists()


def test_windows_publish_retries_permission_error(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = workspace / "staged"
    destination = workspace / "published"
    staged.write_bytes(b"data")
    delays: list[float] = []

    def replace_after_retry(source: Path, target: Path) -> None:
        if not delays:
            raise PermissionError("temporary file lock")
        os.replace(source, target)

    monkeypatch.setattr(store, "_IS_WINDOWS", True)
    monkeypatch.setattr(store, "atomic_replace", replace_after_retry)
    monkeypatch.setattr(store, "sleep", delays.append)

    store.publish_staged_file(staged, destination, StorageRWLock())

    assert delays == [0.2]
    assert destination.read_bytes() == b"data"


def test_failed_publish_preserves_existing_file(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    staged = workspace / "staged"
    destination = workspace / "published"
    lock = StorageRWLock()
    staged.write_bytes(b"new data")
    destination.write_bytes(b"previous data")
    delays: list[float] = []

    def locked_file(source: Path, target: Path) -> None:
        raise PermissionError("persistent file lock")

    monkeypatch.setattr(store, "_IS_WINDOWS", True)
    monkeypatch.setattr(store, "atomic_replace", locked_file)
    monkeypatch.setattr(store, "sleep", delays.append)

    with pytest.raises(PermissionError):
        store.publish_staged_file(staged, destination, lock)

    assert delays == [0.2] * 5
    with lock.read_lock():
        assert destination.read_bytes() == b"previous data"
    assert staged.read_bytes() == b"new data"


def test_parquet_partition_and_views(
    workspace: Path,
    daily_bars: pl.DataFrame,
    financial_pit: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    data = workspace / "data"
    parquet = store.ParquetStore(data)
    parquet.write("daily_bars", daily_bars.reverse(), year=2025)
    next_year = daily_bars.head(1).with_columns(trade_date=pl.lit(date(2026, 6, 3)))
    parquet.write("daily_bars", next_year, year=2026)
    parquet.write("financial_pit", financial_pit)
    parquet.write("stock_basic", stock_basic)

    path = store.published_directory(data) / "market/daily_bars/year=2025/part.parquet"
    assert pl.read_parquet_metadata(path)["schema_version"] == "1"
    assert_frame_equal(parquet.read("daily_bars"), pl.concat([daily_bars, next_year]))
    assert_frame_equal(
        parquet.read("financial_pit"),
        financial_pit.with_columns(
            pl.lit(None, dtype=pl.Float64).alias(col)
            for col in (
                "roe_ann",
                "ocf_to_bv",
                "ocf_to_eps",
                "revenue_yoy",
                "profit_yoy_reported",
                "gross_margin",
            )
        ),
    )
    assert_frame_equal(parquet.read("stock_basic"), stock_basic)
    assert list((data / ".staging").iterdir()) == []

    with parquet.duckdb_views() as db:
        assert db.execute("SELECT count(*) FROM daily_bars").fetchone() == (4,)
        assert db.execute("SELECT count(*) FROM index_daily").fetchone() == (0,)
        delisted = db.execute("SELECT ts_code FROM stock_basic WHERE is_delisted")
        assert delisted.fetchall() == [("000002.SZ",)]
        with pytest.raises(duckdb.Error):
            db.execute("DELETE FROM daily_bars")


def test_generation_preparation_allows_readers_and_detects_racing_writer(
    workspace: Path, stock_basic: pl.DataFrame
) -> None:
    market = store.ParquetStore(workspace / "data")
    market.write("stock_basic", stock_basic)
    staged = Event()
    release = Event()
    calendar = pl.DataFrame({"trade_date": [date(2025, 1, 2)]})

    def build(
        read: Callable[[str], pl.DataFrame],
    ) -> Iterator[tuple[str, pl.DataFrame, int | None]]:
        assert_frame_equal(read("stock_basic"), stock_basic)
        yield "trade_calendar", calendar, None
        staged.set()
        assert release.wait(10)

    with ThreadPoolExecutor(max_workers=2) as pool:
        delayed = pool.submit(market.apply_updates, build)
        try:
            assert staged.wait(5)
            observed = pool.submit(market.read, "trade_calendar")
            assert observed.result(timeout=2).is_empty()
            changed = stock_basic.with_columns(name=pl.lit("updated"))
            market.write("stock_basic", changed)
        finally:
            release.set()
        with pytest.raises(ValueError, match="generation changed"):
            delayed.result(timeout=5)
    assert market.read("trade_calendar").is_empty()
    assert_frame_equal(market.read("stock_basic"), changed)
    market.write("trade_calendar", calendar)
    assert_frame_equal(market.read("trade_calendar"), calendar)
    assert_frame_equal(market.read("stock_basic"), changed)


def test_parquet_schema_and_version_are_checked(
    workspace: Path, daily_bars: pl.DataFrame
) -> None:
    data = workspace / "data"
    parquet = store.ParquetStore(data)
    with pytest.raises(ValueError, match="schema"):
        parquet.write("daily_bars", daily_bars.drop("adj_factor"), year=2025)
    with pytest.raises(ValueError, match="partition year"):
        parquet.write("daily_bars", daily_bars, year=2026)

    path = data / "market" / "daily_bars" / "year=2025" / "part.parquet"
    path.parent.mkdir(parents=True)
    daily_bars.write_parquet(path, metadata={"schema_version": "2"})
    with pytest.raises(ValueError, match="schema_version '2'"):
        parquet.read("daily_bars")


def test_streaming_backup_preview_roundtrip_and_no_leftover_parquet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, daily_bars: pl.DataFrame
) -> None:
    from quant_engine.config import initialize_workspace
    from quant_engine.db.sqlite import initialize_database
    from quant_engine.workspace import bundle

    root = tmp_path / "ws"
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(root))
    config = initialize_workspace()
    initialize_database(config.database_path)
    parquet = store.ParquetStore(config.data_dir)
    parquet.write("daily_bars", daily_bars, year=2025)
    target = tmp_path / "stream.tidebackup"
    exported = bundle.export_backup(config, target)
    preview = bundle.preview_backup(target)
    assert preview.preview_token == exported.preview_token
    assert preview.start_date == exported.start_date
    assert preview.end_date == exported.end_date
    assert preview.file_count == exported.file_count
    assert not list(tmp_path.glob(".tide-preview-*"))
