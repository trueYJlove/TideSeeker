"""Only the exact reviewed, unreferenced market versions can be retired."""

import json
import os
from datetime import date
from pathlib import Path
from time import time
from uuid import uuid4

import polars as pl
import pytest

from quant_engine.config import WorkspaceConfig
from quant_engine.data.generations import GenerationBusyError, prune_generations
from quant_engine.data.market_versions import (
    cleanup_market_versions,
    list_market_versions,
)
from quant_engine.data.store import ParquetStore
from quant_engine.data.sync_state import SyncModes, sync_writer
from quant_engine.db.sqlite import initialize_database, transaction


def _publish(config: WorkspaceConfig, day: int) -> Path:
    data = config.data_dir
    store = ParquetStore(data)
    store.write(
        "daily_bars",
        pl.DataFrame(
            [{"ts_code": "600000.SH", "trade_date": date(2025, 1, day)}],
            schema=store.schema("daily_bars"),
        ),
        year=2025,
    )
    return data / ".generations" / (data / "CURRENT").read_text(encoding="ascii")


def _age(paths: list[Path]) -> None:
    for index, path in enumerate(paths):
        old = time() - 9 * 86_400 + index
        os.utime(path, (old, old))


@pytest.fixture
def workspace(tmp_path: Path) -> tuple[WorkspaceConfig, list[Path]]:
    config = WorkspaceConfig(tmp_path, {}, None)
    initialize_database(config.database_path)
    lineage = [_publish(config, day) for day in range(1, 7)]
    _age(lineage)
    return config, lineage


def _token(config: WorkspaceConfig) -> str:
    token = list_market_versions(config).preview_token
    assert token and len(token) == 64
    return token


def test_only_reviewed_old_lineage_is_removed(
    workspace: tuple[WorkspaceConfig, list[Path]],
) -> None:
    config, lineage = workspace
    run = str(uuid4())
    with transaction(config.database_path) as db:
        db.execute(
            """INSERT INTO data_sync_runs(id,provider,sync_scope,status)
            VALUES (?, 'baostock','all','DONE')""",
            (run,),
        )
    SyncModes("NATIVE").record(lineage[-1], run)
    os.utime(lineage[2])
    orphan = lineage[0].parent / uuid4().hex
    orphan.mkdir()
    _age([orphan])
    plan = list_market_versions(config)
    assert str(config.root) not in plan.model_dump_json()
    assert plan.versions[0].id == lineage[-1].name
    assert plan.versions[0].source == "baostock"
    assert plan.versions[0].start_date == plan.versions[0].end_date == "2025-01-06"
    protection = {version.id: version.protection for version in plan.versions}
    assert [protection[path.name] for path in lineage] == [
        None,
        None,
        "recent",
        "rollback",
        "rollback",
        "current",
    ]
    assert protection[orphan.name] == "unknown"
    assert all(path.is_dir() for path in lineage)
    expected = sum(
        f.stat().st_size for p in lineage[:2] for f in p.rglob("*") if f.is_file()
    )
    assert plan.reclaimable_bytes == expected > 0
    assert plan.preview_token
    outcome = cleanup_market_versions(config, preview_token=plan.preview_token)
    assert outcome.removed == [p.name for p in lineage[:2]]
    assert outcome.reclaimed_bytes == expected
    assert all(not path.exists() for path in lineage[:2])
    assert all(path.exists() for path in lineage[2:] + [orphan])
    assert list_market_versions(config).preview_token is None
    with pytest.raises(ValueError, match="refresh"):
        cleanup_market_versions(config, preview_token=plan.preview_token)
    assert ParquetStore(config.data_dir).read("daily_bars")[
        "trade_date"
    ].item() == date(2025, 1, 6)


def test_apparent_bytes_are_not_bytes_reclaimed(
    workspace: tuple[WorkspaceConfig, list[Path]],
) -> None:
    config, lineage = workspace
    # One inode wholly covered by the approved set, one also linked outside.
    first, second, third = [next(p.rglob("part.parquet")) for p in lineage[:3]]
    second.unlink()
    second.hardlink_to(first)
    preserved = config.root / "other.parquet"
    preserved.hardlink_to(third)
    plan = list_market_versions(config)
    apparent = sum(v.size_bytes for v in plan.versions if v.protection is None)
    assert (
        plan.reclaimable_bytes == apparent - first.stat().st_size - third.stat().st_size
    )
    cleanup_market_versions(config, preview_token=_token(config))
    assert preserved.read_bytes()


@pytest.mark.parametrize("change", ["publish", "newer", "file", "extra", "cycle"])
def test_stale_preview_never_removes_even_the_first_candidate(
    workspace: tuple[WorkspaceConfig, list[Path]],
    change: str,
) -> None:
    config, lineage = workspace
    token = _token(config)
    if change == "publish":
        _publish(config, 7)
    elif change == "newer":
        os.utime(lineage[1])
    elif change == "file":
        os.utime(next(lineage[2].rglob("part.parquet")), (1000, 1000))
    elif change == "cycle":
        (lineage[1] / ".parent").write_text(lineage[2].name, encoding="ascii")
    else:
        (lineage[2] / "notes").write_text("keep", encoding="ascii")
    with pytest.raises(ValueError, match="refresh"):
        cleanup_market_versions(config, preview_token=token)
    assert all(path.is_dir() for path in lineage)


def test_archived_backtest_and_orphan_artifact_protect_input_even_for_cli(
    workspace: tuple[WorkspaceConfig, list[Path]],
) -> None:
    config, lineage = workspace
    token = _token(config)
    audit = json.dumps({"market_generation": lineage[1].name})
    with transaction(config.database_path) as db:
        db.execute(
            """INSERT INTO backtest_runs
            (id, strategy_hash, summary_metrics_json, artifact_dir, archived_at)
            VALUES ('retained', 'h', ?, 'unused', 'today')""",
            (audit,),
        )
    with pytest.raises(ValueError, match="refresh"):
        cleanup_market_versions(config, preview_token=token)
    assert prune_generations(config.data_dir)["remove"] == [lineage[0].name]
    artifact = config.root / "backtest_artifacts" / "retained"
    artifact.mkdir(parents=True)
    (artifact / "audit_summary.json").write_text(audit, encoding="utf8")
    with transaction(config.database_path) as db:
        db.execute("DELETE FROM backtest_runs")
    plan = list_market_versions(config)
    mapping = {v.id: v.protection for v in plan.versions}
    assert mapping[lineage[1].name] == "referenced"
    assert mapping[lineage[2].name] == "unknown"  # Keep the path to the pin.
    assert prune_generations(config.data_dir, apply=True)["removed"] == [
        lineage[0].name
    ]
    assert all(p.is_dir() for p in lineage[1:])
    (artifact / "audit_summary.json").unlink()
    artifact.rmdir()
    assert _token(config)


@pytest.mark.parametrize("cause", ["legacy", "invalid", "orphan", "staged", "broken"])
def test_unknown_references_or_broken_previous_version_disable_cleanup(
    workspace: tuple[WorkspaceConfig, list[Path]],
    cause: str,
) -> None:
    config, lineage = workspace
    if cause in {"legacy", "invalid"}:
        with transaction(config.database_path) as db:
            db.execute(
                """INSERT INTO backtest_runs
                (id, strategy_hash, summary_metrics_json, artifact_dir)
                VALUES ('retained', 'h', ?, 'unused')""",
                ("{}" if cause == "legacy" else "not-json",),
            )
    elif cause == "orphan":
        (config.root / "backtest_artifacts" / "orphan").mkdir(parents=True)
    elif cause == "staged":
        (config.data_dir / ".staging" / "run_unknown").mkdir()
    else:
        next(lineage[-2].rglob("part.parquet")).write_bytes(b"incomplete")
    plan = list_market_versions(config)
    assert plan.preview_token is None and plan.reclaimable_bytes == 0
    assert all(v.protection for v in plan.versions)
    with pytest.raises(ValueError):
        cleanup_market_versions(config, preview_token="")
    assert prune_generations(config.data_dir, apply=True)["removed"] == []
    assert all(p.exists() for p in lineage)


def test_resumable_sync_protects_baseline_and_preserves_staging(
    workspace: tuple[WorkspaceConfig, list[Path]],
) -> None:
    config, lineage = workspace
    run = str(uuid4())
    with transaction(config.database_path) as db:
        db.execute(
            """INSERT INTO data_sync_runs(id,provider,sync_scope,status)
            VALUES (?, 'baostock','all','PARTIAL')""",
            (run,),
        )
    assert list_market_versions(config).preview_token is None
    directory = config.data_dir / ".staging" / f"run_{run}"
    directory.mkdir()
    manifest = directory / "manifest.json"
    manifest.write_text(json.dumps({"generation": lineage[1].name}), encoding="utf8")
    assert cleanup_market_versions(config, preview_token=_token(config)).removed == [
        lineage[0].name
    ]
    assert manifest.exists() and lineage[1].exists()


def test_readers_sync_and_queued_job_block_cleanup(
    workspace: tuple[WorkspaceConfig, list[Path]],
) -> None:
    config, lineage = workspace
    token = _token(config)
    with (
        ParquetStore(config.data_dir).read_snapshot(),
        pytest.raises(GenerationBusyError),
    ):
        cleanup_market_versions(config, preview_token=token)
    with sync_writer(config.data_dir) as acquired:
        assert acquired
        with pytest.raises(GenerationBusyError):
            cleanup_market_versions(config, preview_token=token)
    with transaction(config.database_path) as db:
        db.execute("""INSERT INTO background_jobs
            (id, job_type, status, params_json, created_at)
            VALUES ('job','BACKTEST','QUEUED','{}','now')""")
    with pytest.raises(GenerationBusyError):
        cleanup_market_versions(config, preview_token=token)
    assert all(path.exists() for path in lineage)


def test_unknown_nested_link_and_unversioned_workspace_are_untouched(
    workspace: tuple[WorkspaceConfig, list[Path]],
) -> None:
    config, lineage = workspace
    outside = config.root / "notes"
    outside.write_text("not data", encoding="ascii")
    try:
        (lineage[0] / "market" / "external").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert list_market_versions(config).preview_token is None
    assert outside.read_text(encoding="ascii") == "not data"
    (config.data_dir / "CURRENT").unlink()
    assert list_market_versions(config).versions == []
    assert all(p.is_dir() for p in lineage)


def test_interrupted_deletion_can_only_resume_through_explicit_cli(
    workspace: tuple[WorkspaceConfig, list[Path]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, lineage = workspace
    token = _token(config)
    original = Path.unlink
    retired = lineage[0].with_name(".prune-" + lineage[0].name)

    def interrupt(path: Path, missing_ok: bool = False) -> None:
        if retired in path.parents:
            raise OSError("interrupted cleanup")
        original(path, missing_ok=missing_ok)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", interrupt)
        with pytest.raises(OSError, match="interrupted cleanup"):
            cleanup_market_versions(config, preview_token=token)
    assert retired.is_dir()
    assert all(p.is_dir() for p in lineage[1:])
    outcome = cleanup_market_versions(config, preview_token=_token(config))
    assert retired.is_dir() and retired.name not in outcome.removed
    assert prune_generations(config.data_dir, apply=True)["removed"] == [retired.name]
    assert not retired.exists()
    assert all(p.is_dir() for p in lineage[-3:])
