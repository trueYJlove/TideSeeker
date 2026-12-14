"""Explicit, revision-checked deletion of archived research records."""

import json
import os
import re
import sqlite3
import stat
from pathlib import Path
from time import sleep
from uuid import uuid4

from quant_engine.api.archive_service import check_idle, stale_record
from quant_engine.api.errors import ApiError
from quant_engine.api.response_schemas import PurgeResponse
from quant_engine.config import WorkspaceConfig
from quant_engine.db.sqlite import transaction
from quant_engine.strategy.schema import BUILTIN_STRATEGIES

_ARTIFACTS = frozenset(
    {
        "daily_nav.parquet",
        "quantile_stats.parquet",
        "trades.parquet",
        "audit_summary.json",
    }
)


def _conflict(reason: str, message: str) -> ApiError:
    return ApiError(409, "CONFLICT", message, {"reason": reason})


def _unsafe() -> ApiError:
    return _conflict("ARTIFACT_CONFLICT", "Check the saved backtest files first")


def _reparse_point(info: os.stat_result) -> bool:
    # Includes directory junctions on Windows, not just symbolic links.
    return bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _directory_exists(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(info.st_mode) or _reparse_point(info) or os.path.ismount(path):
        raise _unsafe()
    return True


def _check_artifacts(
    directory: Path, run_id: str, strategy_hash: str, summary: str | None
) -> list[Path]:
    """Never recursively remove unknown data, even inside a managed directory."""
    entries = []
    manifest = directory / "audit_summary.json"
    for entry in directory.iterdir():
        info = entry.lstat()
        if (
            entry.name not in _ARTIFACTS
            or not stat.S_ISREG(info.st_mode)
            or _reparse_point(info)
            or info.st_nlink != 1
        ):
            raise _unsafe()
        if entry.name == "audit_summary.json":
            try:
                audit = json.loads(entry.read_text(encoding="utf-8"))
                # Older exports did not always include run_id. Only accept
                # those when the entire audit matches the persisted summary.
                if isinstance(audit, dict) and "run_id" not in audit:
                    if audit != json.loads(summary or "null"):
                        raise _unsafe()
            except (UnicodeError, json.JSONDecodeError) as error:
                raise _unsafe() from error
            if (
                not isinstance(audit, dict)
                or audit.get("run_id", run_id) != run_id
                or audit.get("strategy_hash") != strategy_hash
            ):
                raise _unsafe()
        entries.append(entry)
    # Delete the audit last so every nonempty retry still has proof of ownership.
    if entries:
        if manifest not in entries:
            raise _unsafe()
        entries.remove(manifest)
        entries.append(manifest)
    return entries


def _purge_step(config: WorkspaceConfig, run_id: str, expected_revision: int) -> bool:
    # First commit the durable intent; only a second transaction may move files.
    # A crash at any later point leaves an explicit retry target in the recycle bin.
    with transaction(config.database_path, immediate=True) as db:
        db.row_factory = sqlite3.Row
        row = db.execute(
            """SELECT archived_at, record_revision, strategy_id, artifact_dir,
                      strategy_hash, staging_name, summary_metrics_json
               FROM backtest_runs LEFT JOIN pending_backtest_purges
               ON run_id=backtest_runs.id WHERE backtest_runs.id=?""",
            (run_id,),
        ).fetchone()
        if row is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "Saved backtest not found")
        if row["archived_at"] is None or row["record_revision"] != expected_revision:
            raise stale_record()
        check_idle(db, row["strategy_id"])
        base = config.root / "backtest_artifacts"
        source = base / run_id
        if (
            not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", run_id)
            or Path(row["artifact_dir"]) != source
        ):
            raise _unsafe()
        # Missing is different from an unsafe root (symlink, junction, mount).
        base_exists = _directory_exists(base)
        staging_name = row["staging_name"]
        if staging_name is None:
            staging_name = f".purge-{run_id}-{uuid4().hex}"
        if not re.fullmatch(rf"\.purge-{run_id}-[a-f0-9]{{32}}", staging_name):
            raise _unsafe()
        stage = base / staging_name
        if any(
            Path(os.path.abspath(other)) in (source, stage)
            for (other,) in db.execute(
                "SELECT artifact_dir FROM backtest_runs WHERE id<>?", (run_id,)
            )
        ):
            raise _unsafe()
        if base_exists and _directory_exists(source):
            if _directory_exists(stage):
                raise _unsafe()
            _check_artifacts(
                source, run_id, row["strategy_hash"], row["summary_metrics_json"]
            )
            if row["staging_name"] is None:
                db.execute(
                    """INSERT INTO pending_backtest_purges (run_id, staging_name)
                       VALUES (?, ?)""",
                    (run_id, staging_name),
                )
                return False
            source.rename(stage)
        if base_exists and row["staging_name"] is not None and _directory_exists(stage):
            for entry in _check_artifacts(
                stage, run_id, row["strategy_hash"], row["summary_metrics_json"]
            ):
                entry.unlink()
            stage.rmdir()
        db.execute("DELETE FROM pending_backtest_purges WHERE run_id=?", (run_id,))
        db.execute("DELETE FROM backtest_runs WHERE id=?", (run_id,))
        return True


def delete_backtest(
    config: WorkspaceConfig, run_id: str, expected_revision: int
) -> PurgeResponse:
    # Windows may hold an open Parquet handle briefly after a read. Back off
    # outside the write lock. Never report success until all files are gone.
    for delay in (0.0, 0.025, 0.075):
        if delay:
            sleep(delay)
        try:
            if not _purge_step(config, run_id, expected_revision):
                _purge_step(config, run_id, expected_revision)
            return PurgeResponse(id=run_id, deleted=True)
        except PermissionError:
            continue
        except OSError:
            break
    raise _conflict(
        "ARTIFACT_BUSY", "Close any open files and retry permanent deletion"
    )


def _check_references(db: sqlite3.Connection, strategy_id: str) -> None:
    # Archived runs remain references. A content hash alone cannot rule out an
    # older version of the same strategy; check the original summary for old rows.
    in_use = _conflict(
        "STRATEGY_IN_USE",
        "A backtest or screening snapshot still refers to the strategy",
    )
    if db.execute(
        """SELECT 1 FROM daily_screening_snapshots WHERE strategy_id=?
           UNION ALL SELECT 1 FROM backtest_runs WHERE strategy_id=? LIMIT 1""",
        (strategy_id, strategy_id),
    ).fetchone():
        raise in_use
    for (raw,) in db.execute(
        "SELECT summary_metrics_json FROM backtest_runs WHERE strategy_id IS NULL"
    ):
        try:
            summary = json.loads(raw or "null")
        except (TypeError, json.JSONDecodeError):
            summary = None
        identifiers = {
            summary.get(key)
            for key in ("strategy", "strategy_id")
            if isinstance(summary, dict)
            and isinstance(summary.get(key), str)
            and summary[key].strip()
        }
        if strategy_id in identifiers:
            raise in_use
        if len(identifiers) != 1:
            raise _conflict(
                "LEGACY_REFERENCE_UNKNOWN",
                "Review legacy backtests with no strategy ID",
            )


def delete_strategy(
    config: WorkspaceConfig,
    strategy_id: str,
    expected_revision: int,
    expected_content_hash: str,
) -> PurgeResponse:
    with transaction(config.database_path, immediate=True) as db:
        row = db.execute(
            """SELECT archived_at, record_revision, is_builtin, content_hash
               FROM strategies WHERE id=?""",
            (strategy_id,),
        ).fetchone()
        if (row and row[2]) or any(
            (BUILTIN_STRATEGIES / f"{strategy_id}{suffix}").is_file()
            for suffix in (".yaml", ".yml")
        ):
            raise ApiError(
                403,
                "FORBIDDEN",
                "Built-in strategies are immutable",
                {"reason": "BUILTIN_STRATEGY_IMMUTABLE"},
            )
        if row is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "Strategy not found")
        if (
            row[0] is None
            or row[1] != expected_revision
            or row[3] != expected_content_hash
        ):
            raise stale_record()
        check_idle(db, strategy_id)
        _check_references(db, strategy_id)
        # Removing the database overlay would make the original YAML live again.
        # Never unlink independent user files during record cleanup.
        if any(
            os.path.lexists(config.root / "strategies" / f"{strategy_id}{suffix}")
            for suffix in (".yaml", ".yml")
        ):
            raise _conflict(
                "STRATEGY_SOURCE_EXISTS",
                "Move the original strategy YAML out of the workspace first",
            )
        db.execute(
            """INSERT INTO purged_strategies (id, last_revision) VALUES (?, ?)
               ON CONFLICT(id) DO UPDATE SET last_revision=excluded.last_revision""",
            (strategy_id, expected_revision),
        )
        db.execute("DELETE FROM strategies WHERE id=?", (strategy_id,))
    return PurgeResponse(id=strategy_id, deleted=True)
