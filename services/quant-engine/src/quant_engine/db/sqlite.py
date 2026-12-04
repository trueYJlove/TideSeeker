"""Transactional access to a local SQLite database."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic, sleep

_BUSY_TIMEOUT_SECONDS = 5.0

_MIGRATIONS = (
    (
        """CREATE TABLE data_sync_runs (
            id TEXT PRIMARY KEY NOT NULL,
            provider TEXT NOT NULL,
            sync_scope TEXT NOT NULL,
            status TEXT NOT NULL,
            has_delisted INTEGER CHECK (has_delisted IN (0, 1)),
            pit_mode TEXT CHECK (pit_mode IN ('EXACT_ANN_DATE', 'STATUTORY_FALLBACK')),
            st_mode TEXT CHECK (st_mode IN ('EXACT', 'INFERRED')),
            mv_mode TEXT CHECK (mv_mode IN ('NATIVE', 'DERIVED_PE_TTM'))
        )""",
        """CREATE TABLE sync_checkpoints (
            run_id TEXT NOT NULL REFERENCES data_sync_runs(id),
            sync_scope TEXT NOT NULL,
            partition_key TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('PENDING', 'DONE', 'FAILED')),
            rows_fetched INTEGER NOT NULL DEFAULT 0,
            retry_count INTEGER NOT NULL DEFAULT 0,
            error_message TEXT,
            PRIMARY KEY (run_id, sync_scope, partition_key)
        )""",
        """CREATE TABLE strategies (
            id TEXT PRIMARY KEY NOT NULL,
            version TEXT NOT NULL,
            yaml_content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            is_builtin INTEGER NOT NULL CHECK (is_builtin IN (0, 1)),
            is_active INTEGER NOT NULL CHECK (is_active IN (0, 1))
        )""",
        """CREATE TABLE daily_screening_snapshots (
            id INTEGER PRIMARY KEY,
            trade_date TEXT NOT NULL,
            strategy_id TEXT NOT NULL REFERENCES strategies(id),
            auto_regime TEXT NOT NULL,
            effective_regime TEXT NOT NULL,
            is_manual_override INTEGER NOT NULL CHECK (is_manual_override IN (0, 1)),
            active_sub_strategy TEXT,
            universe_size INTEGER NOT NULL,
            UNIQUE (trade_date, strategy_id, effective_regime)
        )""",
        """CREATE TABLE screening_candidates (
            snapshot_id INTEGER NOT NULL REFERENCES daily_screening_snapshots(id),
            ts_code TEXT NOT NULL,
            rank_no INTEGER NOT NULL,
            total_score REAL NOT NULL,
            factor_breakdown_json TEXT NOT NULL,
            risk_tags_json TEXT NOT NULL,
            user_action TEXT,
            user_note TEXT,
            PRIMARY KEY (snapshot_id, ts_code)
        )""",
        """CREATE TABLE trade_journal (
            id INTEGER PRIMARY KEY,
            ts_code TEXT NOT NULL,
            entry_date TEXT NOT NULL,
            entry_price REAL NOT NULL,
            entry_shares INTEGER NOT NULL,
            exit_date TEXT,
            exit_price REAL,
            exit_shares INTEGER,
            model_rank_at_entry INTEGER,
            regime_at_entry TEXT,
            realized_return_pct REAL,
            benchmark_topk_return_pct REAL
        )""",
        """CREATE TABLE backtest_runs (
            id TEXT PRIMARY KEY NOT NULL,
            strategy_hash TEXT NOT NULL,
            pit_mode TEXT CHECK (pit_mode IN ('EXACT_ANN_DATE', 'STATUTORY_FALLBACK')),
            has_delisted_data INTEGER CHECK (has_delisted_data IN (0, 1)),
            summary_metrics_json TEXT,
            artifact_dir TEXT NOT NULL
        )""",
    ),
)


def _enable_wal(connection: sqlite3.Connection, database_path: Path) -> None:
    deadline = monotonic() + _BUSY_TIMEOUT_SECONDS
    while True:
        try:
            journal_mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
        except sqlite3.OperationalError as error:
            # Concurrent first opens can see SQLITE_BUSY while switching journal modes.
            if error.sqlite_errorcode != sqlite3.SQLITE_BUSY or monotonic() >= deadline:
                raise
            sleep(0.025)
        else:
            if journal_mode != ("wal",):
                raise RuntimeError(f"Could not enable WAL for {database_path}")
            return


@contextmanager
def transaction(
    database_path: Path, *, immediate: bool = False
) -> Iterator[sqlite3.Connection]:
    """Open one WAL transaction and close the connection on exit."""
    with closing(
        sqlite3.connect(database_path, timeout=_BUSY_TIMEOUT_SECONDS)
    ) as connection:
        _enable_wal(connection, database_path)
        connection.execute("PRAGMA foreign_keys = ON")

        with connection:
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield connection


def initialize_database(database_path: Path) -> None:
    """Apply pending migrations in a single serialized transaction."""
    with transaction(database_path, immediate=True) as connection:
        first_row = connection.execute("PRAGMA user_version").fetchone()
        assert first_row is not None
        version = int(first_row[0])
        if not 0 <= version <= len(_MIGRATIONS):
            raise ValueError(f"Unsupported database schema version {version}")

        for next_version, statements in enumerate(
            _MIGRATIONS[version:], start=version + 1
        ):
            for statement in statements:
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {next_version}")
