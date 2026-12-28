"""Only confirmed, inactive sync attempts may lose their private resume state."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

import polars as pl
import pytest
from fastapi.testclient import TestClient
from polars.testing import assert_frame_equal

from quant_engine.api.sync_history import delete_sync_run
from quant_engine.config import WorkspaceConfig, initialize_workspace
from quant_engine.data.base import (
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCapabilities,
    ProviderError,
)
from quant_engine.data.etl import IncrementalETL
from quant_engine.data.store import ParquetStore
from quant_engine.data.sync_errors import MarketValidationError, ValidationCode
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import _MIGRATIONS, initialize_database, transaction
from quant_engine.db.sync_history import RetiredSyncRunError
from quant_engine.local_api import create_app

_RUNS = "/api/v1/data/sync-runs"
_COVERAGE = "/api/v1/data/coverage"
_WINDOW = DateRange(date(2025, 6, 3), date(2025, 6, 5))


def _client(config: WorkspaceConfig) -> TestClient:
    return TestClient(
        create_app(8765, "sync-test", config),
        base_url="http://127.0.0.1:8765",
        headers={"X-Session-Token": "sync-test"},
    )


def _insert(db: sqlite3.Connection, status: str, mode: str | None = None) -> str:
    run_id = str(uuid4())
    db.execute(
        """INSERT INTO data_sync_runs (id, provider, sync_scope, status, pit_mode)
        VALUES (?, 'baostock', '2025-06-03:2025-06-05:baostock', ?, ?)""",
        (run_id, status, mode),
    )
    db.execute(
        """INSERT INTO sync_checkpoints (run_id, sync_scope, partition_key, status)
        VALUES (?, 'index', 'sample', 'FAILED')""",
        (run_id,),
    )
    return run_id


@pytest.mark.parametrize("completed", [False, True])
def test_upgrade_and_deletion_keep_publication_not_attempt_metadata(
    workspace: Path,
    daily_bars: pl.DataFrame,
    financial_pit: pl.DataFrame,
    completed: bool,
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    store.write("financial_pit", financial_pit)
    store.write("trade_calendar", daily_bars.select("trade_date"))
    publication = (config.data_dir / "CURRENT").read_bytes()
    with transaction(config.database_path, immediate=True) as db:
        for migration in _MIGRATIONS[:6]:
            for sql in migration:
                db.execute(sql)
        db.execute("PRAGMA user_version=6")
        ids = [_insert(db, "PARTIAL", "STATUTORY_FALLBACK")]
        if completed:
            ids.append(_insert(db, "SUCCEEDED"))
            db.execute(
                "UPDATE data_sync_runs SET provider='akshare' WHERE id=?", (ids[-1],)
            )
    with _client(config) as client:
        previous = client.get(_COVERAGE).json()
        assert previous["financial_pit"]["pit_mode"] == "STATUTORY_FALLBACK"
        if completed:
            assert previous["latest_sync"]["provider"] == "akshare"
            assert previous["latest_sync"]["pit_mode"] is None
        else:
            assert previous["latest_sync"] is None
        for run_id in ids:
            assert (
                client.delete(f"{_RUNS}/{run_id}?expected_revision=0").status_code
                == 200
            )
        assert client.get(_RUNS).json()["total"] == 0
    with _client(config) as client:
        assert client.get(_COVERAGE).json() == previous
        with transaction(config.database_path) as db:
            assert db.execute("PRAGMA user_version").fetchone() == (10,)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            latest = _insert(db, "RUNNING")
            db.execute(
                """UPDATE data_sync_runs SET status='DONE', pit_mode='EXACT_ANN_DATE',
                st_mode='EXACT', mv_mode='NATIVE' WHERE id=?""",
                (latest,),
            )
            _insert(db, "FAILED")
        refreshed = client.get(_COVERAGE).json()
        assert refreshed["latest_sync"] == {
            "provider": "baostock",
            "status": "DONE",
            "pit_mode": "EXACT_ANN_DATE",
            "st_mode": "EXACT",
            "mv_mode": "NATIVE",
        }
        assert refreshed["financial_pit"]["pit_mode"] == "EXACT_ANN_DATE"
        assert client.delete(f"{_RUNS}/{latest}?expected_revision=1").status_code == 200
        assert client.get(_COVERAGE).json() == refreshed
    assert (config.data_dir / "CURRENT").read_bytes() == publication
    assert_frame_equal(store.read("daily_bars"), daily_bars)
    assert_frame_equal(
        store.read("financial_pit"),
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


class _InterruptedProvider(BaseDataProvider):
    name = "baostock"
    capabilities = ProviderCapabilities("by_stock", 1, 20)

    def calendar(self, window: DateRange) -> tuple[date, ...]:
        return (window.start, window.end)

    def partitions(
        self, window: DateRange, calendar: tuple[date, ...]
    ) -> list[Partition]:
        return [Partition("quotes", "1"), Partition("quotes", "2")]

    def fetch(self, partition: Partition, window: DateRange) -> Batch:
        if partition.key == "2":
            raise ProviderError("fixture interruption")
        return {"daily_bars": []}


@pytest.mark.parametrize("status", ["PARTIAL", "FAILED"])
def test_resume_by_id_preserves_newer_attempt_and_reports_partial_job(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    target = etl.sync(_WINDOW, _InterruptedProvider()).run_id
    newer = etl.sync(_WINDOW, _InterruptedProvider(), run_id=str(uuid4())).run_id
    with transaction(config.database_path) as db:
        db.execute("UPDATE data_sync_runs SET status=? WHERE id=?", (status, target))
    fetched: list[str] = []

    class RetryProvider(_InterruptedProvider):
        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            fetched.append(partition.key)
            raise MarketValidationError(ValidationCode.ADJUSTMENT, "raw provider text")

    monkeypatch.setattr(
        "quant_engine.api.routes.data._provider", lambda *_: RetryProvider()
    )
    with _client(config) as client:
        untouched = client.get(f"{_RUNS}/{newer}").json()
        submit = client.post(
            "/api/v1/data/sync",
            json={
                "provider": "baostock",
                "start": "2025-06-03",
                "end": "2025-06-05",
                "run_id": target,
            },
        )
        assert submit.status_code == 202
        job = submit.json()["job"]
        deadline = monotonic() + 5
        while job["status"] in ("QUEUED", "RUNNING"):
            assert monotonic() < deadline
            sleep(0.01)
            job = client.get(f"/api/v1/jobs/{job['id']}").json()
        assert job["status"] == "SUCCEEDED"
        assert job["result"] == {
            "run_id": target,
            "status": "PARTIAL",
            "failures": [
                {
                    "scope": "quotes",
                    "key": "2",
                    "message": "SYNC_ADJUSTMENT_DISCONTINUITY",
                }
            ],
        }
        assert fetched == ["2"]
        assert client.get(_RUNS).json()["total"] == 2
        assert client.get(f"{_RUNS}/{newer}").json() == untouched
        detail = client.get(f"{_RUNS}/{target}").json()
        assert detail["status"] == "PARTIAL"
        assert detail["checkpoints"][0]["error_message"] == ValidationCode.ADJUSTMENT


def test_discard_partially_downloaded_run_no_stale_retry(workspace: Path) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    result = etl.sync(_WINDOW, _InterruptedProvider())
    assert result.status == "PARTIAL"
    run = result.run_id
    path = config.data_dir / ".staging" / f"run_{run}"
    assert (path / "manifest.json").is_file() and list(path.glob("batch_*.parquet"))
    with _client(config) as client:
        url = f"{_RUNS}/{run}"
        item = client.get(_RUNS).json()["items"][0]
        assert item["checkpoints"]["done"] == item["checkpoints"]["failed"] == 1
        assert client.get(url).json()["record_revision"] == item["record_revision"]
        assert client.delete(url).status_code == 422
        assert client.delete(f"{url}?expected_revision=-1").status_code == 422
        delete = f"{url}?expected_revision={item['record_revision']}"
        assert (
            client.delete(delete, headers={"X-Session-Token": "bad"}).status_code == 401
        )
        # A retry returned to PARTIAL. The original confirmation is now stale.
        assert etl.sync(_WINDOW, _InterruptedProvider()).run_id == run
        assert (
            client.delete(delete).json()["error"]["details"]["reason"] == "SYNC_CHANGED"
        )
        revision = client.get(url).json()["record_revision"]
        delete = f"{url}?expected_revision={revision}"
        assert client.delete(delete).json() == {
            "id": run,
            "deleted": True,
            "cleanup_pending": False,
        }
        assert client.get(url).status_code == client.delete(delete).status_code == 404
        assert not path.exists()
        with transaction(config.database_path) as db:
            assert db.execute("SELECT COUNT(*) FROM sync_checkpoints").fetchone() == (
                0,
            )
        retry = client.post(
            "/api/v1/data/sync",
            json={
                "provider": "baostock",
                "start": "2025-06-03",
                "end": "2025-06-05",
                "run_id": run,
            },
        )
        assert retry.status_code == 404
        with pytest.raises(RetiredSyncRunError):
            etl.sync(_WINDOW, _InterruptedProvider(), run_id=run)
        assert etl.sync(_WINDOW, _InterruptedProvider()).run_id != run


def test_active_sync_and_racing_queue_entry_protect_resume(workspace: Path) -> None:
    config = initialize_workspace()
    repo = WorkspaceRepository(config.database_path)
    with _client(config) as client:
        with transaction(config.database_path) as db:
            active = _insert(db, "RUNNING")
            unknown = _insert(db, "PENDING")
            run = _insert(db, "FAILED")
        for run_id, reason in ((active, "SYNC_BUSY"), (unknown, "SYNC_STATUS")):
            conflict = client.delete(f"{_RUNS}/{run_id}?expected_revision=0")
            assert conflict.status_code == 409
            assert conflict.json()["error"]["details"]["reason"] == reason
        repo.create_job("implicit", "SYNC", {"run_id": None})
        url = f"{_RUNS}/{run}?expected_revision=0"
        assert client.delete(url).status_code == 409
        repo.update_job("implicit", status="RUNNING")
        assert client.delete(url).status_code == 409
        repo.update_job("implicit", status="CANCELLED")
        with transaction(config.database_path) as db:
            other = _insert(db, "FAILED")
        assert client.delete(f"{_RUNS}/{other}?expected_revision=0").status_code == 200
        assert repo.sync_run(run) is not None
        ready = Barrier(2)

        def enqueue() -> bool:
            ready.wait(5)
            try:
                repo.create_job("retry", "SYNC", {"run_id": run})
            except RetiredSyncRunError:
                return False
            return True

        with ThreadPoolExecutor(1) as pool:
            retry = pool.submit(enqueue)
            ready.wait(5)
            status = client.delete(url).status_code
            assert (retry.result(timeout=5), status) in {(True, 409), (False, 200)}
        assert (repo.sync_run(run) is None) == (status == 200)
        assert repo.sync_run(active) is not None and repo.sync_run(unknown) is not None


def test_staging_failure_modes_never_touch_other_files(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    with transaction(config.database_path) as db:
        run = _insert(db, "CANCELLED")
    directory = config.data_dir / ".staging" / f"run_{run}"
    directory.mkdir()
    manifest = directory / "manifest.json"
    manifest.write_bytes(b"payload")
    other = directory / "notes.txt"
    other.write_bytes(b"unrelated")
    url = f"{_RUNS}/{run}?expected_revision=0"
    with _client(config) as client:
        assert client.delete(url).json()["error"]["details"]["reason"] == "SYNC_STAGING"
        assert other.read_bytes() == b"unrelated"
        other.rename(workspace / "notes.txt")
        with transaction(config.database_path) as db:
            db.execute("""CREATE TRIGGER fail_delete BEFORE DELETE ON data_sync_runs
            BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
        with pytest.raises(sqlite3.IntegrityError):
            delete_sync_run(config, run, 0)
        assert client.get(f"{_RUNS}/{run}").json()["total"] == 1
        assert manifest.read_bytes() == b"payload"
        with transaction(config.database_path) as db:
            db.execute("DROP TRIGGER fail_delete")
        original = Path.unlink

        def locked(path: Path, missing_ok: bool = False) -> None:
            if path == manifest:
                raise PermissionError
            original(path, missing_ok=missing_ok)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", locked)
            assert client.delete(url).json()["cleanup_pending"] is True
        assert manifest.is_file()
        assert client.get(f"{_RUNS}/{run}").status_code == 404
    with _client(config) as client:
        assert client.get(_RUNS).json()["total"] == 0
        assert not directory.exists()
    assert (workspace / "notes.txt").read_bytes() == b"unrelated"


def test_linked_staging_is_never_followed(workspace: Path) -> None:
    config = initialize_workspace()
    with _client(config) as client:
        with transaction(config.database_path) as db:
            run = _insert(db, "PARTIAL")
        directory = config.data_dir / ".staging" / f"run_{run}"
        outside = workspace / "private"
        outside.mkdir()
        (outside / "manifest.json").write_bytes(b"private")
        try:
            directory.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("Creating directory symlinks is unavailable")
        denied = client.delete(f"{_RUNS}/{run}?expected_revision=0")
        assert denied.status_code == 409
        assert (outside / "manifest.json").read_bytes() == b"private"
        assert client.get(f"{_RUNS}/{run}").json()["total"] == 1


def test_discard_held_review_run_requires_explicit_opt_in_and_preserves_data(
    workspace: Path, daily_bars: pl.DataFrame
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    store.write("trade_calendar", daily_bars.select("trade_date"))
    publication = (config.data_dir / "CURRENT").read_bytes()
    issue_json = (
        '[{"partition_key":"300892.SZ","error_date":"2020-12-09",'
        '"error_message":"SYNC_INVALID_UNITS","error_check":"amount_volume"}]'
    )
    with _client(config) as client:
        with transaction(config.database_path, immediate=True) as db:
            partial_id = _insert(db, "PARTIAL")
            review_id = _insert(db, "REVIEW_REQUIRED")
            running_id = _insert(db, "RUNNING")
            for rid in (partial_id, review_id, running_id):
                db.execute(
                    "UPDATE data_sync_runs SET review_issues_json=? WHERE id=?",
                    (issue_json, rid),
                )
        for rid in (partial_id, review_id):
            staged = config.data_dir / ".staging" / f"run_{rid}"
            staged.mkdir(parents=True)
            (staged / "manifest.json").write_bytes(b"staged")
            denied = client.delete(f"{_RUNS}/{rid}?expected_revision=0")
            assert denied.status_code == 409
            assert denied.json()["error"]["details"]["reason"] == "SYNC_REVIEW_REQUIRED"
            assert staged.exists()

        busy = client.delete(
            f"{_RUNS}/{running_id}?expected_revision=0&discard_review=true"
        )
        assert busy.status_code == 409
        assert busy.json()["error"]["details"]["reason"] == "SYNC_BUSY"

        for rid in (partial_id, review_id):
            ok = client.delete(
                f"{_RUNS}/{rid}?expected_revision=0&discard_review=true"
            )
            assert ok.status_code == 200
            assert ok.json() == {
                "id": rid,
                "deleted": True,
                "cleanup_pending": False,
            }
            assert not (config.data_dir / ".staging" / f"run_{rid}").exists()
            assert client.get(f"{_RUNS}/{rid}").status_code == 404
            with transaction(config.database_path) as db:
                assert db.execute(
                    "SELECT cleanup_pending FROM retired_sync_runs WHERE id=?", (rid,)
                ).fetchone() == (0,)
                assert db.execute(
                    "SELECT COUNT(*) FROM sync_checkpoints WHERE run_id=?", (rid,)
                ).fetchone() == (0,)

    assert (config.data_dir / "CURRENT").read_bytes() == publication
    assert_frame_equal(store.read("daily_bars"), daily_bars)
