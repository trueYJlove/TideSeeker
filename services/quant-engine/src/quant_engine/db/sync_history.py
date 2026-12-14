"""Protect retired run IDs at both asynchronous submission and ETL admission."""

import sqlite3


class RetiredSyncRunError(ValueError):
    """An explicit retry referenced a permanently deleted run."""


def check_sync_run_id(db: sqlite3.Connection, run_id: object) -> None:
    # _run also accepts caller-supplied IDs for new jobs. Without a tombstone
    # a late retry could resurrect a deleted run or reuse its staged payloads.
    if (
        run_id is not None
        and db.execute(
            "SELECT 1 FROM retired_sync_runs WHERE id=?", (run_id,)
        ).fetchone()
    ):
        raise RetiredSyncRunError("The sync record was deleted")
