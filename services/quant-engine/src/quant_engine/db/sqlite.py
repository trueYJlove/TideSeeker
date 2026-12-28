"""Transactional access to a local SQLite database."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Lock
from time import monotonic, sleep

_BUSY_TIMEOUT_SECONDS = 5.0
_WAL_CACHE_LIMIT = 64
_WAL_READY: set[tuple[Path, int, int]] = set()
_WAL_LOCK = Lock()


# Persist only the source metadata needed by the coverage view. A non-financial
# publication must not erase the most recently known financial disclosure mode.
def _provenance_trigger(event: str) -> str:
    action = "UPDATE OF status" if event == "UPDATE" else "INSERT"
    return f"""CREATE TRIGGER sync_provenance_{event.lower()}
        AFTER {action} ON data_sync_runs
        WHEN NEW.status IN ('DONE', 'SUCCEEDED')
        BEGIN
          UPDATE sync_provenance SET
            provider=NEW.provider, status=NEW.status, pit_mode=NEW.pit_mode,
            st_mode=NEW.st_mode, mv_mode=NEW.mv_mode,
            financial_pit_mode=COALESCE(NEW.pit_mode, financial_pit_mode);
        END"""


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
    (
        """CREATE TABLE background_jobs (
            id TEXT PRIMARY KEY NOT NULL,
            job_type TEXT NOT NULL CHECK (job_type IN ('SYNC', 'BACKTEST')),
            status TEXT NOT NULL CHECK (
                status IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED')
            ),
            progress_pct REAL NOT NULL DEFAULT 0.0,
            stage TEXT NOT NULL DEFAULT 'QUEUED',
            message TEXT,
            params_json TEXT NOT NULL,
            result_json TEXT,
            error_message TEXT,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT
        )""",
        "CREATE INDEX idx_background_jobs_created_at "
        "ON background_jobs (created_at DESC)",
        "ALTER TABLE data_sync_runs ADD COLUMN created_at TEXT",
        "ALTER TABLE backtest_runs ADD COLUMN strategy_id TEXT",
        "ALTER TABLE backtest_runs ADD COLUMN start_date TEXT",
        "ALTER TABLE backtest_runs ADD COLUMN end_date TEXT",
        "ALTER TABLE backtest_runs ADD COLUMN created_at TEXT",
        "CREATE INDEX idx_data_sync_runs_created_at "
        "ON data_sync_runs (created_at DESC)",
        "CREATE INDEX idx_backtest_runs_strategy_created "
        "ON backtest_runs (strategy_id, created_at DESC)",
    ),
    (
        "ALTER TABLE trade_journal ADD COLUMN snapshot_id INTEGER "
        "REFERENCES daily_screening_snapshots(id) ON DELETE SET NULL",
        "ALTER TABLE trade_journal ADD COLUMN note TEXT",
        "ALTER TABLE trade_journal ADD COLUMN created_at TEXT",
        "ALTER TABLE trade_journal ADD COLUMN updated_at TEXT",
        "CREATE INDEX idx_trade_journal_entry_date "
        "ON trade_journal (entry_date DESC, id DESC)",
        "CREATE INDEX idx_trade_journal_ts_code "
        "ON trade_journal (ts_code, entry_date DESC)",
        "CREATE INDEX idx_trade_journal_snapshot_id ON trade_journal (snapshot_id)",
        "ALTER TABLE strategies ADD COLUMN updated_at TEXT",
    ),
    (
        """CREATE TABLE screening_annotations (
            snapshot_id INTEGER NOT NULL REFERENCES daily_screening_snapshots(id),
            ts_code TEXT NOT NULL,
            user_action TEXT,
            user_note TEXT,
            PRIMARY KEY (snapshot_id, ts_code)
        )""",
        """INSERT INTO screening_annotations
        SELECT snapshot_id, ts_code, user_action, user_note FROM screening_candidates
        WHERE user_action IS NOT NULL OR user_note IS NOT NULL""",
        "ALTER TABLE screening_candidates DROP COLUMN user_note",
        "ALTER TABLE screening_candidates DROP COLUMN user_action",
    ),
    (
        "ALTER TABLE daily_screening_snapshots ADD COLUMN strategy_version TEXT",
        "ALTER TABLE daily_screening_snapshots ADD COLUMN strategy_hash TEXT",
        "ALTER TABLE daily_screening_snapshots ADD COLUMN factor_weights_json TEXT",
        """ALTER TABLE trade_journal ADD COLUMN realized_return_source TEXT
        NOT NULL DEFAULT 'UNKNOWN' CHECK (realized_return_source IN
            ('UNKNOWN', 'PENDING', 'RAW', 'ADJUSTED'))""",
        """ALTER TABLE trade_journal ADD COLUMN benchmark_source TEXT
        NOT NULL DEFAULT 'UNKNOWN' CHECK (benchmark_source IN
            ('UNKNOWN', 'AUTO', 'MANUAL'))""",
    ),
    (
        "ALTER TABLE strategies ADD COLUMN archived_at TEXT",
        "ALTER TABLE strategies ADD COLUMN record_revision INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE backtest_runs ADD COLUMN archived_at TEXT",
        "ALTER TABLE backtest_runs ADD COLUMN record_revision INTEGER "
        "NOT NULL DEFAULT 0",
        "CREATE INDEX idx_backtest_archive_created "
        "ON backtest_runs ((archived_at IS NOT NULL), created_at DESC)",
    ),
    (
        """CREATE TABLE purged_strategies (
            id TEXT PRIMARY KEY NOT NULL,
            last_revision INTEGER NOT NULL
        )""",
        """CREATE TABLE pending_backtest_purges (
            run_id TEXT PRIMARY KEY NOT NULL,
            staging_name TEXT NOT NULL
        )""",
        "ALTER TABLE data_sync_runs ADD COLUMN record_revision INTEGER "
        "NOT NULL DEFAULT 0",
        """CREATE TRIGGER sync_run_status_revision AFTER UPDATE OF status
        ON data_sync_runs WHEN NEW.status <> OLD.status
        BEGIN
            UPDATE data_sync_runs SET record_revision=OLD.record_revision+1
            WHERE id=NEW.id;
        END""",
        """CREATE TABLE retired_sync_runs (
            id TEXT PRIMARY KEY NOT NULL,
            cleanup_pending INTEGER NOT NULL CHECK (cleanup_pending IN (0, 1))
        ) WITHOUT ROWID""",
        """CREATE TABLE sync_provenance (
            singleton INTEGER PRIMARY KEY CHECK (singleton=1),
            provider TEXT, status TEXT, pit_mode TEXT, st_mode TEXT,
            mv_mode TEXT, financial_pit_mode TEXT
        )""",
        """INSERT INTO sync_provenance (singleton, financial_pit_mode)
        VALUES (1, (SELECT pit_mode FROM data_sync_runs
            WHERE pit_mode IS NOT NULL AND status IN ('DONE', 'SUCCEEDED', 'PARTIAL')
            ORDER BY created_at DESC, rowid DESC LIMIT 1))""",
        """UPDATE sync_provenance SET (provider, status, pit_mode, st_mode, mv_mode) =
            (SELECT provider, status, pit_mode, st_mode, mv_mode
             FROM data_sync_runs WHERE status IN ('DONE', 'SUCCEEDED')
             ORDER BY created_at DESC, rowid DESC LIMIT 1)""",
        _provenance_trigger("INSERT"),
        _provenance_trigger("UPDATE"),
    ),
    (
        "ALTER TABLE data_sync_runs ADD COLUMN review_issues_json TEXT",
        """UPDATE data_sync_runs SET review_issues_json='[]'
        WHERE provider='baostock' AND status IN ('RUNNING','PARTIAL','FAILED')
          AND EXISTS (
            SELECT 1 FROM sync_checkpoints c
            WHERE c.run_id=data_sync_runs.id AND c.status='FAILED'
              AND c.sync_scope='stock'
              AND (c.error_message GLOB 'SYNC_INVALID_PRICE*'
                OR c.error_message GLOB 'SYNC_INVALID_UNITS*'
                OR c.error_message GLOB 'SYNC_ADJUSTMENT_DISCONTINUITY*'
                OR c.error_message GLOB 'SYNC_REPAIR_EVIDENCE_MISMATCH*')
          )""",
    ),
    (
        "ALTER TABLE daily_screening_snapshots ADD COLUMN guidance_json TEXT",
    ),
    (
        """CREATE TABLE trading_accounts (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            initial_capital REAL NOT NULL CHECK (initial_capital > 0),
            strategy_id TEXT,
            include_fees INTEGER NOT NULL DEFAULT 1 CHECK (include_fees IN (0, 1)),
            is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
            note TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE account_cash_flows (
            id INTEGER PRIMARY KEY,
            account_id INTEGER NOT NULL
                REFERENCES trading_accounts(id) ON DELETE CASCADE,
            flow_date TEXT NOT NULL,
            flow_type TEXT NOT NULL
                CHECK (flow_type IN ('DEPOSIT', 'WITHDRAW', 'CALIBRATION')),
            amount REAL NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL
        )""",
        "CREATE INDEX idx_account_cash_flows_account_date "
        "ON account_cash_flows (account_id, flow_date ASC, id ASC)",
        "ALTER TABLE trade_journal ADD COLUMN account_id INTEGER "
        "REFERENCES trading_accounts(id) ON DELETE SET NULL",
        "CREATE INDEX idx_trade_journal_account_id "
        "ON trade_journal (account_id, entry_date DESC, id DESC)",
    ),
)


DB_SCHEMA_VERSION = len(_MIGRATIONS)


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


def _ensure_wal(connection: sqlite3.Connection, database_path: Path) -> None:
    resolved = database_path.resolve()
    key: tuple[Path, int, int] | None = None
    try:
        info = resolved.stat()
        key = (resolved, info.st_dev, info.st_ino)
    except OSError:
        key = None
    if key is not None:
        with _WAL_LOCK:
            if key in _WAL_READY:
                return
    _enable_wal(connection, database_path)
    try:
        info = resolved.stat()
        key = (resolved, info.st_dev, info.st_ino)
    except OSError:
        return
    with _WAL_LOCK:
        if len(_WAL_READY) >= _WAL_CACHE_LIMIT:
            _WAL_READY.clear()
        _WAL_READY.add(key)


@contextmanager
def transaction(
    database_path: Path, *, immediate: bool = False
) -> Iterator[sqlite3.Connection]:
    """Open one WAL transaction and close the connection on exit."""
    with closing(
        sqlite3.connect(database_path, timeout=_BUSY_TIMEOUT_SECONDS)
    ) as connection:
        _ensure_wal(connection, database_path)
        connection.execute("PRAGMA synchronous = NORMAL")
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
            if next_version == 2:
                rows = connection.execute(
                    "SELECT id, summary_metrics_json FROM backtest_runs"
                ).fetchall()
                for run_id, summary in rows:
                    try:
                        metrics = json.loads(summary) if summary else {}
                    except (TypeError, json.JSONDecodeError):
                        metrics = {}
                    if not isinstance(metrics, dict):
                        metrics = {}
                    connection.execute(
                        """UPDATE backtest_runs SET strategy_id=?, start_date=?,
                        end_date=? WHERE id=?""",
                        (
                            metrics.get("strategy"),
                            metrics.get("start_date"),
                            metrics.get("end_date"),
                            run_id,
                        ),
                    )
            connection.execute(f"PRAGMA user_version = {next_version}")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_screening_candidates_code "
            "ON screening_candidates(ts_code)"
        )
