"""Forget a sync run without modifying its published market data."""

import logging
import sqlite3

from quant_engine.api.errors import ApiError
from quant_engine.api.response_schemas import DataSyncRunDeleteResponse
from quant_engine.config import WorkspaceConfig
from quant_engine.data.sync_staging import remove_staged_run, staged_run
from quant_engine.db.sqlite import transaction

_DELETABLE = frozenset({"PARTIAL", "FAILED", "CANCELLED", "DONE", "SUCCEEDED"})
_DELETABLE_WITH_REVIEW = _DELETABLE | frozenset({"REVIEW_REQUIRED"})


def _finish_cleanup(config: WorkspaceConfig, run_id: str) -> bool:
    # Never delete a byte until SQLite commits. A locked file or process exit
    # leaves an idempotent cleanup marker, never a broken resumable checkpoint.
    try:
        remove_staged_run(config.data_dir, run_id)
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
    config: WorkspaceConfig,
    run_id: str,
    expected_revision: int,
    *,
    discard_review: bool = False,
) -> DataSyncRunDeleteResponse:
    with transaction(config.database_path, immediate=True) as db:
        row = db.execute(
            "SELECT status, record_revision, review_issues_json "
            "FROM data_sync_runs WHERE id=?", (run_id,)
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
        if (
            not discard_review
            and row[2] is not None
            and row[0] not in {"DONE", "SUCCEEDED"}
        ):
            raise ApiError(
                409, "CONFLICT", "Cannot delete a run awaiting market review",
                {"reason": "SYNC_REVIEW_REQUIRED"},
            )
        allowed = _DELETABLE_WITH_REVIEW if discard_review else _DELETABLE
        if row[0] not in allowed:
            raise ApiError(
                409, "CONFLICT", "Run is not deletable", {"reason": "SYNC_STATUS"}
            )
        if row[1] != expected_revision:
            raise ApiError(
                409, "CONFLICT", "Run has changed", {"reason": "SYNC_CHANGED"}
            )
        try:
            staged = staged_run(config.data_dir, run_id) is not None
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
