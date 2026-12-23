"""Tie sync acknowledgements to the generation that actually reached CURRENT."""

import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import UUID

from quant_engine.config import WorkspaceConfig
from quant_engine.data.generations import pin_publication
from quant_engine.data.sync_staging import remove_staged_run
from quant_engine.db.sqlite import transaction

RECEIPT = ".sync.json"
_LOG = logging.getLogger(__name__)


@dataclass
class SyncModes:
    supplied: str
    has_delisted: bool = False
    pit: str | None = None
    st: str | None = None
    valuation: str | None = None
    legacy_valuation: str | None = None
    skipped_stock_count: int = 0

    def record(self, directory: Path, run_id: str) -> None:
        # A failed candidate is never inspected. Only CURRENT is authoritative.
        with (directory / RECEIPT).open("x", encoding="ascii") as stream:
            json.dump({"run_id": run_id, "modes": asdict(self)}, stream)


def read_skipped_stock_count(directory: Path) -> int:
    """Return how many failed stock partitions the published generation skipped."""
    try:
        with (directory / RECEIPT).open("rb") as stream:
            raw = stream.read(2049)
        if len(raw) > 2048:
            return 0
        record = json.loads(raw)
        count = record.get("modes", {}).get("skipped_stock_count", 0)
    except (FileNotFoundError, OSError, ValueError, TypeError, AttributeError):
        return 0
    if isinstance(count, int) and not isinstance(count, bool) and count > 0:
        return count
    return 0


@contextmanager
def sync_writer(root: Path) -> Iterator[bool]:
    """One ETL owner across desktop and CLI; process exit releases its lease.

    Only this empty lock file spans provider I/O. No workspace DB transaction
    is held while taking a market/storage lock or waiting for the provider.
    """
    with closing(sqlite3.connect(root / ".sync-writer.sqlite", timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            yield False
        else:
            yield True


def acknowledge(config: WorkspaceConfig, run_id: str, modes: SyncModes) -> None:
    """Idempotent even after deleting history; never replay an old trigger."""
    with transaction(config.database_path, immediate=True) as db:
        changed = db.execute(
            """UPDATE data_sync_runs SET status='DONE', has_delisted=?,
            pit_mode=?, st_mode=?, mv_mode=? WHERE id=?
            AND status IN ('RUNNING','PARTIAL')""",
            (modes.has_delisted, modes.pit, modes.st, modes.legacy_valuation, run_id),
        )
        if changed.rowcount:
            db.execute(
                """UPDATE sync_checkpoints SET status='DONE', error_message=NULL
                WHERE run_id=? AND sync_scope='publish'""",
                (run_id,),
            )
            if modes.valuation != modes.legacy_valuation:
                # Extend only the singleton display value populated by the v7 trigger.
                db.execute(
                    "UPDATE sync_provenance SET mv_mode=? WHERE singleton=1",
                    (modes.valuation,),
                )
    cleanup_completed(config, run_id)


def cleanup_completed(config: WorkspaceConfig, run_id: str) -> None:
    # A concurrent history deletion or an antivirus lock must not undo DONE.
    try:
        remove_staged_run(config.data_dir, run_id)
    except OSError:
        _LOG.warning("Completed sync staging cleanup deferred")


def reconcile_publication(config: WorkspaceConfig) -> Path:
    """Under sync_writer, recover after a switch and capture the next baseline."""
    root = config.data_dir.resolve()
    with pin_publication(root) as baseline:
        if baseline == root:
            return baseline
        try:
            with (baseline / RECEIPT).open("rb") as stream:
                raw = stream.read(2049)
        except FileNotFoundError:
            return baseline  # Publication from a pre-receipt engine.
    try:
        if len(raw) > 2048:
            raise ValueError
        record = json.loads(raw)
        run_id = str(UUID(record["run_id"]))
        modes = SyncModes(**record["modes"])
    except (AttributeError, TypeError, KeyError, ValueError) as error:
        raise ValueError("Invalid sync publication receipt") from error
    acknowledge(config, run_id, modes)
    return baseline


def recover_sync(config: WorkspaceConfig) -> None:
    """Restart without racing an active CLI or inspecting old generations."""
    with sync_writer(config.data_dir) as acquired:
        if not acquired:
            return
        try:
            reconcile_publication(config)
        except (ValueError, OSError, sqlite3.Error):
            # Preserve read access. New syncs still require successful recovery.
            _LOG.warning("Sync acknowledgement recovery deferred")
            return
        # This owner has excluded concurrent new-version writers. An orphaned
        # pre-switch attempt has no publication to acknowledge, but is resumable.
        with transaction(config.database_path, immediate=True) as db:
            db.execute(
                "UPDATE data_sync_runs SET status='PARTIAL' WHERE status='RUNNING'"
            )
