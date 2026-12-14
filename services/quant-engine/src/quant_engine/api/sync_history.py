"""Forget a sync run without modifying its published market data."""

import logging
import re
import sqlite3
import stat
from pathlib import Path
from uuid import UUID

from quant_engine.api.errors import ApiError
from quant_engine.api.response_schemas import DataSyncRunDeleteResponse
from quant_engine.config import WorkspaceConfig
from quant_engine.db.sqlite import transaction

_DELETABLE = frozenset({"PARTIAL", "FAILED", "CANCELLED", "DONE", "SUCCEEDED"})
_STAGED_FILE = re.compile(
    r"manifest\.(?:json|tmp)|batch_[0-9]{8}_[0-9]{8}\.parquet(?:\.tmp)?"
)


def _check_entry(path: Path, kind: int) -> None:
    info = path.lstat()
    if stat.S_IFMT(info.st_mode) != kind or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise OSError("Unexpected entry in sync staging")


def _staged_run(
    config: WorkspaceConfig, run_id: str
) -> tuple[Path, list[Path]] | None:
    # Only canonical ETL UUIDs own staging files; never interpret legacy
    # database IDs or provider-supplied scopes as file paths.
    try:
        if str(UUID(run_id)) != run_id:
            return None
    except ValueError:
        return None
    staging = config.data_dir / ".staging"
    directory = staging / f"run_{run_id}"
    try:
        for path in (config.data_dir, staging, directory):
            _check_entry(path, stat.S_IFDIR)
    except FileNotFoundError:
        return None
    files = list(directory.iterdir())
    for path in files:
        _check_entry(path, stat.S_IFREG)
        if not _STAGED_FILE.fullmatch(path.name):
            raise OSError("Unrecognized sync staging file")
    return directory, files


def _finish_cleanup(config: WorkspaceConfig, run_id: str) -> bool:
    # Never delete a byte until SQLite commits. A locked file or process exit
    # leaves an idempotent cleanup marker, never a broken resumable checkpoint.
    try:
        staged = _staged_run(config, run_id)
        if staged is not None:
            directory, files = staged
            for path in files:
                path.unlink(missing_ok=True)
            directory.rmdir()
        with transaction(config.database_path, immediate=True) as db:
            db.execute(
                "UPDATE retired_sync_runs SET cleanup_pending=0 WHERE id=?",
                (run_id,),
            )
    except (OSError, sqlite3.Error):
        logging.getLogger(__name__).warning(
            "Sync temporary file cleanup deferred until next engine start"
        )
        return False
    return True


def retry_sync_cleanup(config: WorkspaceConfig) -> None:
    with transaction(config.database_path) as db:
        pending = db.execute(
            "SELECT id FROM retired_sync_runs WHERE cleanup_pending=1"
        ).fetchall()
    for (run_id,) in pending:
        _finish_cleanup(config, run_id)


def delete_sync_run(
    config: WorkspaceConfig, run_id: str, expected_revision: int
) -> DataSyncRunDeleteResponse:
    with transaction(config.database_path, immediate=True) as db:
        row = db.execute(
            "SELECT status, record_revision FROM data_sync_runs WHERE id=?", (run_id,)
        ).fetchone()
        if row is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "Data sync run not found")
        # An implicit same-scope retry may not yet have resolved its run ID.
        # Check the single sync slot in the same transaction as the deletion.
        if (
            row[0] == "RUNNING"
            or db.execute(
                """SELECT 1 FROM background_jobs WHERE job_type='SYNC'
                AND status IN ('QUEUED','RUNNING') LIMIT 1"""
            ).fetchone()
        ):
            raise ApiError(
                409, "CONFLICT", "Wait for sync to finish", {"reason": "SYNC_BUSY"}
            )
        if row[0] not in _DELETABLE:
            raise ApiError(
                409, "CONFLICT", "Run is not deletable", {"reason": "SYNC_STATUS"}
            )
        if row[1] != expected_revision:
            raise ApiError(
                409, "CONFLICT", "Run has changed", {"reason": "SYNC_CHANGED"}
            )
        try:
            staged = _staged_run(config, run_id) is not None
        except OSError as error:
            raise ApiError(
                409,
                "CONFLICT",
                "Cannot verify temporary files",
                {"reason": "SYNC_STAGING"},
            ) from error
        db.execute(
            "INSERT INTO retired_sync_runs (id, cleanup_pending) VALUES (?, ?)",
            (run_id, staged),
        )
        db.execute("DELETE FROM sync_checkpoints WHERE run_id=?", (run_id,))
        db.execute("DELETE FROM data_sync_runs WHERE id=?", (run_id,))
    return DataSyncRunDeleteResponse(
        id=run_id,
        deleted=True,
        cleanup_pending=staged and not _finish_cleanup(config, run_id),
    )
