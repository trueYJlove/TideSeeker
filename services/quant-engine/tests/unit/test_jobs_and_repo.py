import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import pytest

from quant_engine.api.errors import ApiError
from quant_engine.api.jobs import JobManager
from quant_engine.config import initialize_workspace
from quant_engine.data.base import (
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCapabilities,
)
from quant_engine.data.etl import IncrementalETL, SyncCancelled
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import _MIGRATIONS, initialize_database, transaction


def test_v0_and_v1_migrations_backfill_idempotently(workspace: Path) -> None:
    path = workspace / "workspace.db"
    initialize_database(path)
    initialize_database(path)
    with transaction(path) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (10,)
        assert db.execute(
            "SELECT name FROM sqlite_schema WHERE name='background_jobs'"
        ).fetchone() == ("background_jobs",)

    legacy = workspace / "legacy-v1.db"
    with transaction(legacy, immediate=True) as db:
        for statement in _MIGRATIONS[0]:
            db.execute(statement)
        db.execute("PRAGMA user_version = 1")
        db.execute(
            """INSERT INTO backtest_runs
            (id, strategy_hash, summary_metrics_json, artifact_dir)
            VALUES (?, ?, ?, ?)""",
            (
                "old-run",
                "hash",
                json.dumps(
                    {
                        "strategy": "a_share_mf_focus_v3",
                        "start_date": "2025-01-01",
                        "end_date": "2025-03-01",
                    }
                ),
                "artifact",
            ),
        )
    initialize_database(legacy)
    initialize_database(legacy)
    with transaction(legacy) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (10,)
        assert db.execute(
            "SELECT strategy_id, start_date, end_date, created_at FROM backtest_runs"
        ).fetchone() == ("a_share_mf_focus_v3", "2025-01-01", "2025-03-01", None)


def test_v3_migration_preserves_annotated_members(workspace: Path) -> None:
    path = workspace / "upgrade.db"
    with transaction(path, immediate=True) as db:
        for migration in _MIGRATIONS[:3]:
            for statement in migration:
                db.execute(statement)
        db.execute("PRAGMA user_version=3")
        db.execute("""INSERT INTO strategies
            (id, version, yaml_content, content_hash, is_builtin, is_active)
            VALUES ('demo','1','{}','hash',0,1)""")
        db.execute("""INSERT INTO daily_screening_snapshots
            (id,trade_date,strategy_id,auto_regime,effective_regime,is_manual_override,universe_size)
            VALUES (1,'2025-06-03','demo','OSC_LARGE','OSC_LARGE',0,1)""")
        db.execute("""INSERT INTO screening_candidates VALUES
            (1,'000001.SZ',1,70,'{}','[]','WATCH','old note')""")
        db.execute("""INSERT INTO trade_journal
            (ts_code, entry_date, entry_price, entry_shares, realized_return_pct,
             benchmark_topk_return_pct)
            VALUES ('000001.SZ', '2025-06-03', 10, 100, -0.5, 0.1)""")
    initialize_database(path)
    initialize_database(path)
    with transaction(path) as db:
        assert (
            db.execute("""SELECT realized_return_pct, benchmark_topk_return_pct,
            realized_return_source, benchmark_source FROM trade_journal""").fetchone()
            == (-0.5, 0.1, "UNKNOWN", "UNKNOWN")
        )
        assert db.execute("SELECT * FROM screening_annotations").fetchall() == [
            (1, "000001.SZ", "WATCH", "old note")
        ]
        assert db.execute("SELECT ts_code FROM screening_candidates").fetchall() == [
            ("000001.SZ",)
        ]


def test_job_repository_restart_and_sync_slot(workspace: Path) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    repository = WorkspaceRepository(config.database_path)
    manager = JobManager(config, ParquetStore(config.data_dir), repository)
    started, release = Event(), Event()

    def operation(
        cancel_event: Event,
        _progress: Callable[[float, str, str], None],
        _register: Callable[[object], None],
    ) -> dict[str, object]:
        started.set()
        release.wait(2)
        return {"ok": True}

    first = manager.submit("SYNC", {"start": "2025-01-01"}, operation)
    job_id = str(first["id"])
    assert started.wait(2)
    with pytest.raises(ApiError) as duplicate:
        manager.submit("SYNC", {}, operation)
    assert duplicate.value.status_code == 409
    cancelled = manager.cancel(job_id)
    assert cancelled is not None and cancelled["status"] == "RUNNING"
    release.set()
    deadline = monotonic() + 2
    while True:
        finished = repository.get_job(job_id)
        assert finished is not None
        if finished["status"] in ("CANCELLED", "FAILED"):
            break
        assert monotonic() < deadline
        sleep(0.01)
    manager.shutdown()

    repository.create_job("legacy-sync", "SYNC", {})
    repository.update_job(
        "legacy-sync",
        status="SUCCEEDED",
        result={
            "failures": [
                {
                    "scope": "plan",
                    "key": "metadata",
                    "message": "synthetic credential inside /example/private",
                }
            ]
        },
    )
    legacy = repository.get_job("legacy-sync")
    assert legacy and legacy["result"] == {
        "failures": [{"scope": "plan", "key": "metadata", "message": "SYNC_FAILED"}]
    }

    repository.create_job("orphan", "SYNC", {})
    repository.update_job("orphan", status="RUNNING")
    assert repository.fail_orphaned_jobs("ENGINE_RESTARTED") == 1
    orphan = repository.get_job("orphan")
    assert orphan is not None and orphan["status"] == "FAILED"
    assert orphan["error_message"] == "ENGINE_RESTARTED"


def test_repository_snapshot_and_backtest_pages_have_stable_sorting(
    workspace: Path,
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    repository = WorkspaceRepository(config.database_path)
    with transaction(config.database_path, immediate=True) as db:
        db.execute(
            """INSERT INTO strategies
            (id, version, yaml_content, content_hash, is_builtin, is_active)
            VALUES ('sample', '1.0', '{}', 'hash', 0, 1)"""
        )
        for day in ("2025-01-01", "2025-01-02", "2025-01-03"):
            db.execute(
                """INSERT INTO daily_screening_snapshots
                (trade_date, strategy_id, auto_regime, effective_regime,
                 is_manual_override, active_sub_strategy, universe_size)
                VALUES (?, 'sample', 'OSC_LARGE', 'OSC_LARGE', 0, 'test', 0)""",
                (day,),
            )
        for run_id, created_at in (
            ("first", "2025-01-01T00:00:00Z"),
            ("second", "2025-01-02T00:00:00Z"),
            ("third", "2025-01-02T00:00:00Z"),
        ):
            db.execute(
                """INSERT INTO backtest_runs
                (id, strategy_hash, summary_metrics_json, artifact_dir,
                 strategy_id, created_at)
                VALUES (?, 'hash', '{}', 'artifact', 'sample', ?)""",
                (run_id, created_at),
            )

    snapshots = repository.list_screening_snapshots(
        "sample", date(2025, 1, 2), date(2025, 1, 3), 1, 1
    )
    assert snapshots["total"] == 2
    snapshot_items = snapshots["items"]
    assert isinstance(snapshot_items, list)
    assert snapshot_items[0]["trade_date"] == "2025-01-02"
    runs = repository.list_backtest_runs("sample", 2, 0)
    assert runs["total"] == 3
    run_items = runs["items"]
    assert isinstance(run_items, list)
    assert [item["run_id"] for item in run_items] == ["third", "second"]
    assert any(item["id"] == "sample" for item in repository.list_strategies())


class _PartitionProvider(BaseDataProvider):
    name = "test"
    capabilities = ProviderCapabilities("by_stock", 1, 120)

    def calendar(self, window: DateRange) -> tuple[date, ...]:
        return (window.start,)

    def partitions(
        self, window: DateRange, calendar: tuple[date, ...]
    ) -> list[Partition]:
        return [Partition("aaa", "stocks"), Partition("index", "000300.SH")]

    def fetch(self, partition: Partition, window: DateRange) -> Batch:
        return {"stock_basic": []} if partition.scope == "aaa" else {"index_daily": []}


def test_etl_cancellation_keeps_completed_partition_checkpoint(
    workspace: Path,
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    cancel = Event()
    provider = _PartitionProvider()

    def progress(_percent: float, stage: str, _message: str) -> None:
        if stage == "SYNC_DOWNLOAD":
            cancel.set()

    with pytest.raises(SyncCancelled):
        IncrementalETL(config, batch_parts=1).sync(
            DateRange(date(2025, 1, 2), date(2025, 1, 2)),
            provider,
            cancel_event=cancel,
            progress_callback=progress,
        )
    with transaction(config.database_path) as db:
        statuses = dict(
            db.execute("SELECT partition_key, status FROM sync_checkpoints")
        )
        assert statuses["stocks"] == "DONE"
        assert statuses["000300.SH"] == "PENDING"
        assert db.execute("SELECT status FROM data_sync_runs").fetchone() == (
            "PARTIAL",
        )


def test_job_manager_releases_controls_on_sqlite_busy_and_progress_survives(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3
    from threading import Event

    from quant_engine.api.jobs import JobManager, ProgressCallback, ProviderRegistrar
    from quant_engine.data.store import ParquetStore
    from quant_engine.db.repositories import WorkspaceRepository

    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    repo = WorkspaceRepository(config.database_path)
    manager = JobManager(config, store, repo)
    real_update = repo.update_job
    monkeypatch.setattr("quant_engine.api.jobs._BUSY_RETRY_DELAYS", ())

    def flaky_update(job_id: str, **kwargs: object) -> None:
        if kwargs.get("stage") == "PROGRESS_BUSY":
            raise sqlite3.OperationalError("database is locked")
        if kwargs.get("status") == "SUCCEEDED":
            raise sqlite3.OperationalError("database is locked")
        real_update(job_id, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(repo, "update_job", flaky_update)
    try:
        done = Event()

        def op(
            _cancel: Event,
            progress: ProgressCallback,
            _register_provider: ProviderRegistrar,
        ) -> dict[str, object]:
            progress(50.0, "PROGRESS_BUSY", "busy tick ignored")
            done.set()
            return {"ok": True}

        submitted = manager.submit("SYNC", {"scope": "test"}, op)
        assert done.wait(5)
        manager.shutdown()
        manager._sync_executor.shutdown(wait=True)
        assert manager._controls == {}
        assert manager.get(str(submitted["id"])) is not None
    finally:
        manager.shutdown()
        manager._sync_executor.shutdown(wait=True)


def test_sqlite_locked_error_maps_to_409_conflict(workspace: Path) -> None:
    import json
    import sqlite3
    from typing import Any, cast

    from fastapi import FastAPI

    from quant_engine.api.errors import install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    handler = cast(Any, app.exception_handlers[sqlite3.OperationalError])
    coro = handler(None, sqlite3.OperationalError("database is locked"))
    try:
        coro.send(None)
    except StopIteration as done:
        response = done.value
    else:
        raise AssertionError("Expected error handler to return immediately")
    assert response.status_code == 409
    payload = json.loads(bytes(response.body))
    assert payload["error"]["code"] == "CONFLICT"
    assert payload["error"]["details"] == {"reason": "DATABASE_BUSY"}


def test_list_strategies_applies_purged_revision_floor(workspace: Path) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    strategy_dir = config.root / "strategies"
    strategy_dir.mkdir(parents=True, exist_ok=True)
    (strategy_dir / "recreated_demo.yaml").write_text(
        "id: recreated_demo\nversion: '1.0'\n", encoding="utf-8"
    )
    with transaction(config.database_path, immediate=True) as db:
        db.execute(
            "INSERT INTO purged_strategies (id, last_revision) VALUES (?, ?)",
            ("recreated_demo", 3),
        )
    repository = WorkspaceRepository(config.database_path)
    items = {str(item["id"]): item for item in repository.list_strategies()}
    assert items["recreated_demo"]["record_revision"] == 4
    assert repository.file_strategy_revision("recreated_demo") == 4
