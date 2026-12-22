"""Exercise the authenticated picker endpoints against disposable workspaces."""

import hashlib
import json
import os
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.backtest.run import run_backtest
from quant_engine.config import WorkspaceConfig, initialize_workspace
from quant_engine.data.generations import generation_access
from quant_engine.data.store import ParquetStore
from quant_engine.data.sync_state import sync_writer
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import initialize_database, transaction
from quant_engine.factors.registry import FactorRegistry
from quant_engine.local_api import create_app
from quant_engine.strategy.schema import BUILTIN_STRATEGIES, load_strategy
from quant_engine.workspace import bundle

_URL = "/api/v1/workspace/"
_BASE = _URL + "backup/"
_TOKEN = "disposable-api-token"
_SECRET = "synthetic-not-for-export"


@pytest.fixture
def config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> WorkspaceConfig:
    root = tmp_path / "本机 工作区"
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(root))
    monkeypatch.setenv("TUSHARE_TOKEN", _SECRET)
    config = initialize_workspace()
    initialize_database(config.database_path)
    return config


def _client(config: WorkspaceConfig) -> TestClient:
    return TestClient(
        create_app(8733, _TOKEN, config),
        base_url="http://127.0.0.1:8733",
        headers={"X-Session-Token": _TOKEN},
    )


def test_roundtrip(
    config: WorkspaceConfig,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = config.root
    for name in (
        "logs/example",
        "plugins/ignore.py",
        "data/.staging/temp",
        "config.json",
    ):
        (root / name).write_text(json.dumps({"ignore": _SECRET}), encoding="utf-8")
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    old = (config.data_dir / "CURRENT").read_text()
    store.write("stock_basic", stock_basic)
    store.write("trade_calendar", daily_bars.select("trade_date"))
    current = (config.data_dir / "CURRENT").read_text()
    strategy_file = BUILTIN_STRATEGIES / "a_share_mf_focus_v3.yaml"
    registry = FactorRegistry()
    strategy = load_strategy(strategy_file, registry)
    run = run_backtest(config, strategy, registry, date(2025, 6, 3), date(2025, 6, 5))
    audit = json.loads(
        (run.artifact_dir / "audit_summary.json").read_text(encoding="utf-8")
    )
    WorkspaceRepository(config.database_path).save_backtest(
        run.run_id, run.artifact_dir, audit
    )
    source = strategy_file.read_text(encoding="utf-8").replace(
        strategy.id, "local_sample"
    )
    (root / "strategies/local_sample.yaml").write_text(source, encoding="utf-8")
    target = tmp_path / "我的 备份.tidebackup"
    payload = {"file": str(target)}
    with _client(config) as client, sqlite3.connect(config.database_path) as writer:
        assert (
            client.post(
                _BASE + "export", json=payload, headers={"X-Session-Token": "other"}
            ).status_code
            == 401
        )
        assert client.get(_URL + "versions").status_code == 200
        assert (
            client.post(
                _URL + "versions/cleanup", json={"preview_token": "bad"}
            ).status_code
            == 422
        )
        assert (
            client.post(
                _URL + "versions/cleanup", json={"preview_token": "f" * 64}
            ).status_code
            == 409
        )
        assert (
            client.post(
                "/api/v1/strategies",
                json={
                    "id": "db_sample",
                    "yaml_content": source.replace("local_sample", "db_sample"),
                },
            ).status_code
            == 201
        )
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("UPDATE backtest_runs SET archived_at='2025-06-05'")
        writer.execute("""INSERT INTO daily_screening_snapshots
            (id,trade_date,strategy_id,auto_regime,effective_regime,
            is_manual_override,universe_size)
            VALUES (1,'2025-06-03','db_sample','OSC_LARGE','OSC_LARGE',0,2)""")
        writer.execute("""INSERT INTO screening_annotations
                         (snapshot_id,ts_code,user_note)
                         VALUES (1,'000001.SZ','复盘标记')""")
        writer.execute("""INSERT INTO trade_journal
                        (ts_code, entry_date,entry_price,entry_shares,note,snapshot_id)
                         VALUES ('000001.SZ','2025-06-03',10.0,100,'已提交',1)""")
        writer.execute("""INSERT INTO data_sync_runs(id,provider,sync_scope,status)
                          VALUES ('test','baostock','test','DONE')""")
        writer.execute(
            """INSERT INTO sync_checkpoints
                (run_id,sync_scope,partition_key,status,error_message)
                          VALUES ('test','test','test','FAILED',?)""",
            (_SECRET,),
        )
        writer.commit()
        assert Path(str(config.database_path) + "-wal").stat().st_size > 0
        exported = client.post(_BASE + "export", json=payload)
        assert exported.status_code == 200, exported.text
        preview = client.post(_BASE + "preview", json=payload)
        assert preview.json() == exported.json()
        data = preview.json()
        assert data["file_name"] == target.name and str(root) not in preview.text
        assert [data["start_date"], data["end_date"]] == ["2025-06-03", "2025-06-05"]
        assert [data["backtests"], data["strategies"], data["journal_trades"]] == [
            1,
            2,
            1,
        ]
        raw = target.read_bytes()
        for forbidden in (
            _SECRET,
            _TOKEN,
            str(root),
            old,
            ".staging",
            "background_jobs",
        ):
            assert forbidden.encode() not in raw
        writer.execute("UPDATE trade_journal SET note='导出后修改'")
        writer.commit()
        request = {
            **payload,
            "parent": str(tmp_path),
            "preview_token": data["preview_token"],
        }
        restored = client.post(_BASE + "restore", json=request)
        assert restored.status_code == 200, restored.text
        assert writer.execute("SELECT note FROM trade_journal").fetchone() == (
            "导出后修改",
        )
        assert (config.data_dir / "CURRENT").read_text() == current
    other = tmp_path / restored.json()["folder_name"]
    assert (other / "config.json").read_text().strip() == "{}"
    assert not list((other / "plugins").iterdir())
    assert not list((other / "data/.staging").iterdir())
    assert [p.name for p in (other / "data/.generations").iterdir()] == [current]
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(other))
    dest = initialize_workspace()
    with _client(dest) as client, transaction(dest.database_path) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT note FROM trade_journal").fetchone() == ("已提交",)
        assert db.execute("SELECT user_note FROM screening_annotations").fetchone() == (
            "复盘标记",
        )
        assert db.execute("SELECT provider FROM sync_provenance").fetchone() == (
            "baostock",
        )
        assert db.execute("SELECT count(*) FROM data_sync_runs").fetchone() == (0,)
        assert db.execute("SELECT artifact_dir FROM backtest_runs").fetchone() == (
            str(other / "backtest_artifacts" / run.run_id),
        )
        assert db.execute("SELECT archived_at FROM backtest_runs").fetchone() == (
            "2025-06-05",
        )
        assert client.get("/api/v1/backtests/" + run.run_id).json()["audit"] == audit
        assert client.get("/api/v1/strategies/local_sample").status_code == 200
        assert client.get("/api/v1/strategies/db_sample").status_code == 200
        assert client.get("/api/v1/data/coverage").status_code == 200
        with ParquetStore(dest.data_dir).read_snapshot() as read:
            assert read("daily_bars").equals(daily_bars)


def test_cancel_or_stale_never_replaces(
    config: WorkspaceConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "first.tidebackup"
    preview = bundle.export_backup(config, target)
    original = target.read_bytes()
    with pytest.raises(FileExistsError):
        bundle.export_backup(config, target)
    assert target.read_bytes() == original
    with pytest.raises(ValueError):
        bundle.restore_backup(config, target, tmp_path, "0" * 64)
    with pytest.raises(ValueError):
        bundle.restore_backup(config, target, config.root, preview.preview_token)
    with pytest.raises(ValueError):
        bundle.export_backup(config, config.root / "self.tidebackup")
    monkeypatch.setattr(bundle, "uuid4", lambda: UUID(int=1))
    dest = tmp_path / ("TideSeeker-" + UUID(int=1).hex)
    dest.mkdir()
    (dest / "keep").write_text("original")
    with pytest.raises(FileExistsError):
        bundle.restore_backup(config, target, tmp_path, preview.preview_token)
    assert (dest / "keep").read_text() == "original"
    assert not list(tmp_path.glob(".tide-*"))


@pytest.mark.parametrize(
    "case",
    ["short", "hash", "payload", "path", "duplicate", "version", "huge", "unexpected"],
)
def test_incompatible_or_corrupt(
    config: WorkspaceConfig, tmp_path: Path, case: str
) -> None:
    target = tmp_path / "test.tidebackup"
    preview = bundle.export_backup(config, target)
    raw = bytearray(target.read_bytes())
    length = int.from_bytes(raw[-4:], "big")
    header = json.loads(raw[-36 - length : -36])
    if case == "short":
        raw = raw[:-7]
    elif case == "hash":
        raw[-5] ^= 1
    elif case == "payload":
        raw[len(b"TideSeeker\x00")] ^= 1
    else:
        files = header["files"]
        if case == "version":
            header["database_version"] = 99
        elif case == "duplicate":
            files.append(files[0])
        else:
            item = dict(files[0])
            item["path"] = {
                "path": "../outside",
                "unexpected": "plugins/x.py",
                "huge": "strategies/valid.yaml",
            }[case]
            if case == "huge":
                item["size"] = 2**34
            files.append(item)
        new = json.dumps(header, separators=(",", ":")).encode()
        raw[-36 - length :] = (
            new + hashlib.sha256(new).digest() + len(new).to_bytes(4, "big")
        )
    target.write_bytes(raw)
    with _client(config) as client:
        res = client.post(_BASE + "preview", json={"file": str(target)})
        assert res.status_code == 409
        assert str(tmp_path) not in res.text and _SECRET not in res.text
        res = client.post(
            _BASE + "restore",
            json={
                "file": str(target),
                "parent": str(tmp_path),
                "preview_token": preview.preview_token,
            },
        )
        assert res.status_code == 409
    assert set(tmp_path.iterdir()) == {target, config.root}


def test_transfer_refuses_in_flight_or_incomplete(
    config: WorkspaceConfig,
    tmp_path: Path,
) -> None:
    out = tmp_path / "busy.tidebackup"
    with _client(config) as client:

        def reject() -> None:
            response = client.post(_BASE + "export", json={"file": str(out)})
            assert response.status_code == 409
            assert not out.exists() and not list(tmp_path.glob(".tide-*"))

        with generation_access(config.data_dir):
            reject()
        with sync_writer(config.data_dir) as held:
            assert held
            reject()
        with transaction(config.database_path) as db:
            db.execute(
                "INSERT INTO data_sync_runs(id,provider,sync_scope,status) "
                "VALUES ('id','src','all','RUNNING')"
            )
        reject()
        with transaction(config.database_path) as db:
            db.execute("UPDATE data_sync_runs SET status='PARTIAL'")
        WorkspaceRepository(config.database_path).save_backtest(
            "run", config.root / "backtest_artifacts" / "run", {"strategy_hash": "test"}
        )
        reject()


def test_unsafe_source_link_never_exported(
    config: WorkspaceConfig, tmp_path: Path
) -> None:
    outside = tmp_path / "private.yaml"
    outside.write_bytes((BUILTIN_STRATEGIES / "a_share_mf_focus_v3.yaml").read_bytes())
    source = config.root / "strategies" / "a_share_mf_focus_v3.yaml"
    out = tmp_path / "file.tidebackup"
    try:
        source.symlink_to(outside)
    except OSError:
        pytest.skip("Symlink creation not enabled")
    with pytest.raises(ValueError):
        bundle.export_backup(config, out)
    assert not out.exists()
    assert outside.is_file()


def test_only_reviewed_versions_cleaned_via_api(
    config: WorkspaceConfig, daily_bars: pl.DataFrame
) -> None:
    store = ParquetStore(config.data_dir)
    old: list[str] = []
    for _ in range(4):
        store.write("daily_bars", daily_bars, year=2025)
        name = (config.data_dir / "CURRENT").read_text(encoding="ascii")
        old.append(name)
        os.utime(config.data_dir / ".generations" / name, (1000000000, 1000000000))
    with _client(config) as client:
        versions = client.get(_URL + "versions").json()
        token = versions["preview_token"]
        assert token and len(versions["versions"]) == 4
        res = client.post(_URL + "versions/cleanup", json={"preview_token": token})
        assert res.json()["removed"] == old[:1]
        assert (
            client.post(
                _URL + "versions/cleanup", json={"preview_token": token}
            ).status_code
            == 409
        )
        assert (config.data_dir / "CURRENT").read_text() == old[-1]
        assert {p.name for p in (config.data_dir / ".generations").iterdir()} == set(
            old[1:]
        )


def test_credential_in_note_fails_closed(
    config: WorkspaceConfig, tmp_path: Path
) -> None:
    with transaction(config.database_path) as db:
        db.execute(
            """INSERT INTO trade_journal
               (ts_code,entry_date,entry_price,entry_shares,note)
               VALUES('000001.SZ','2025-06-03',10,100,?)""",
            (_SECRET,),
        )
    target = tmp_path / "private.tidebackup"
    with _client(config) as client:
        result = client.post(_BASE + "export", json={"file": str(target)})
        assert result.status_code == 409
        assert _SECRET not in result.text
        assert not target.exists()


@pytest.mark.parametrize("failure", ["enumeration", "file-stat", "missing-part"])
def test_export_rejects_inaccessible_current_market_data(
    failure: str,
    config: WorkspaceConfig,
    tmp_path: Path,
    daily_bars: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = ParquetStore(config.data_dir)
    store.write("daily_bars", daily_bars, year=2025)
    store.write("trade_calendar", daily_bars.select("trade_date"))
    current_pointer = config.data_dir / "CURRENT"
    active = current_pointer.read_text(encoding="ascii")
    active_dir = config.data_dir / ".generations" / active
    part = active_dir / "market/daily_bars/year=2025/part.parquet"
    target = tmp_path / "unreadable.tidebackup"

    with _client(config) as client:
        if failure == "missing-part":
            part.unlink()
        with monkeypatch.context() as patch:
            if failure == "enumeration":
                scandir = os.scandir

                def denied_scan(path: Any) -> Any:
                    if path == part.parent.parent or path == str(part.parent.parent):
                        raise PermissionError("synthetic I/O denial")
                    return scandir(path)

                patch.setattr(os, "scandir", denied_scan)
            if failure == "file-stat":
                lstat = Path.lstat

                def denied_stat(path: Path) -> os.stat_result:
                    if path == active_dir / "reference/trade_calendar.parquet":
                        raise PermissionError("synthetic I/O denial")
                    return lstat(path)

                patch.setattr(Path, "lstat", denied_stat)
            response = client.post(_BASE + "export", json={"file": str(target)})

        assert response.status_code == 409
        assert not target.exists()
        assert not list(tmp_path.glob(".tide-export-*"))
        assert current_pointer.read_text(encoding="ascii") == active


def test_backup_accepts_missing_optional_tables_in_empty_workspace(
    config: WorkspaceConfig, tmp_path: Path
) -> None:
    with _client(config) as client:
        file = tmp_path / "empty.tidebackup"
        response = client.post(_BASE + "export", json={"file": str(file)})
        assert response.status_code == 200, response.text
        assert (
            response.json()["start_date"] is None
            and response.json()["end_date"] is None
        )
        assert file.is_file()
