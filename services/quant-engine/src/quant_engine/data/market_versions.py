"""Review local market versions and explicitly retire only an approved inventory."""

import json
import os
import re
import sqlite3
import stat
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from time import time_ns
from typing import Literal
from uuid import UUID

import polars as pl
from pydantic import BaseModel

from quant_engine.config import WorkspaceConfig
from quant_engine.data.generations import (
    _DAY_NS,
    _PARENT,
    _TRASH,
    GenerationBusyError,
    _identifier,
    _linked,
    _parent,
    generation_access,
    published_directory,
)
from quant_engine.data.store import (
    _TABLES,
    _YEARLY_TABLES,
    SnapshotReader,
    _check_parquet,
)
from quant_engine.data.sync_state import RECEIPT, SyncModes, sync_writer
from quant_engine.db.sqlite import transaction

Protection = Literal["current", "rollback", "recent", "referenced", "unknown"]


class MarketVersion(BaseModel, extra="forbid"):
    id: str
    modified_at: str
    source: str | None
    start_date: str | None
    end_date: str | None
    size_bytes: int
    protection: Protection | None


class MarketVersions(BaseModel, extra="forbid"):
    versions: list[MarketVersion]
    preview_token: str | None
    reclaimable_bytes: int


class MarketCleanup(BaseModel, extra="forbid"):
    removed: list[str]
    reclaimed_bytes: int


@dataclass
class _Entry:
    version: MarketVersion
    parent: str | None = None
    files: dict[Path, os.stat_result] = field(default_factory=dict)
    directories: list[Path] = field(default_factory=list)


def _check(path: Path, *, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    kind = stat.S_IFDIR if directory else stat.S_IFREG
    if (
        _linked(info)
        or stat.S_IFMT(info.st_mode) != kind
        or (directory and os.path.ismount(path))
    ):
        raise ValueError("Unsafe market workspace entry")
    return info


def _metadata(path: Path, limit: int = 8 * 1024 * 1024) -> dict[str, object]:
    if _check(path).st_size > limit:
        raise ValueError("Oversized market metadata")
    raw = json.loads(path.read_bytes())
    if not isinstance(raw, dict):
        raise ValueError("Invalid market metadata")
    return raw


def _references(config: WorkspaceConfig, db: sqlite3.Connection) -> set[str] | None:
    """Never guess a legacy backtest's input from its timestamp or price range."""
    pins = set[str]()

    def pin(value: object) -> None:
        if value == "flat":
            return
        if not isinstance(value, str) or not _identifier(value):
            raise ValueError("Unknown source generation")
        pins.add(value)

    try:
        # Include archived runs. An interrupted CLI write may leave a valid audit
        # on disk with no database row, so inspect BOTH sources independently.
        for (summary,) in db.execute("SELECT summary_metrics_json FROM backtest_runs"):
            pin(json.loads(summary or "{}")["market_generation"])
        artifacts = config.root / "backtest_artifacts"
        if artifacts.exists() or artifacts.is_symlink():
            _check(artifacts, directory=True)
            for entry in artifacts.iterdir():
                _check(entry, directory=True)
                pin(_metadata(entry / "audit_summary.json")["market_generation"])

        # The checkpoint's baseline can predate CURRENT. Never remove staging.
        partial = {
            run_id
            for (run_id,) in db.execute(
                "SELECT id FROM data_sync_runs WHERE status='PARTIAL'"
            )
        }
        staging = config.data_dir / ".staging"
        if staging.exists() or staging.is_symlink():
            _check(staging, directory=True)
            for entry in staging.iterdir():
                _check(entry, directory=True)
                if not entry.name.startswith("run_"):
                    return None
                pin(_metadata(entry / "manifest.json")["generation"])
                partial.discard(entry.name[4:])
        return None if partial else pins
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return None


# Recognize only tables the engine can publish. Never recursively remove a
# directory just because it happens to have a generation-shaped name.
_LAYOUT = {
    table.path + ("/year=YYYY/part.parquet" if name in _YEARLY_TABLES else ""): name
    for name, table in _TABLES.items()
}


def _contents(entry: _Entry, directory: Path) -> None:
    pending = [directory]
    while pending:
        current = pending.pop()
        entry.directories.append(current)
        for path in sorted(current.iterdir()):
            info = path.lstat()
            relative = path.relative_to(directory).as_posix()
            key = re.sub(r"/year=[0-9]{4}(?=/|$)", "/year=YYYY", relative)
            if _linked(info) or "YYYY" in relative:
                raise ValueError("Unexpected generation entry")
            if stat.S_ISDIR(info.st_mode):
                if not any(p.startswith(key + "/") for p in _LAYOUT) or os.path.ismount(
                    path
                ):
                    raise ValueError("Unknown market directory")
                pending.append(path)
                continue
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Unexpected market file")
            if key not in (_PARENT, RECEIPT):
                name = _LAYOUT[key]
                _check_parquet(path, _TABLES[name])
            entry.files[path] = info
            entry.version.size_bytes += info.st_size


def _new_entry(path: Path, info: os.stat_result) -> _Entry:
    version = MarketVersion(
        id=path.name,
        modified_at=datetime.fromtimestamp(info.st_mtime, UTC).isoformat(),
        source=None,
        start_date=None,
        end_date=None,
        size_bytes=0,
        protection="unknown",
    )
    return _Entry(version)


def _inspect(path: Path, info: os.stat_result, db: sqlite3.Connection) -> _Entry:
    entry = _new_entry(path, info)
    version = entry.version
    try:
        _check(path, directory=True)
        _contents(entry, path)
        receipt = path / RECEIPT
        if receipt in entry.files:
            record = _metadata(receipt, 2048)
            run_id = str(UUID(str(record["run_id"])))
            modes = record["modes"]
            if not isinstance(modes, dict):
                raise ValueError("Invalid sync modes")
            SyncModes(**modes)
            row = db.execute(
                "SELECT provider FROM data_sync_runs WHERE id=?", (run_id,)
            ).fetchone()
            if row and row[0] in {
                "akshare",
                "baostock",
                "tushare_pro",
                "local_parquet",
            }:
                version.source = row[0]
        bounds = SnapshotReader(path).market_date_bounds()
        if bounds:
            parent = _parent(path)
            version.start_date, version.end_date = (day.isoformat() for day in bounds)
            entry.parent = parent
    except (KeyError, OSError, ValueError, TypeError, pl.exceptions.PolarsError):
        # Unknown contents, links, partial writes and invalid metadata stay put.
        pass
    return entry


def _lineage(entries: dict[str, _Entry], active: str) -> list[str]:
    lineage: list[str] = []
    seen: set[str] = set()
    node: str | None = active
    while node in entries:
        if node in seen:
            return []  # Untrustworthy parent chain.
        seen.add(node)
        entry = entries[node]
        if entry.version.start_date is None:
            return []  # An opaque ancestor may itself point at a retained input.
        lineage.append(node)
        node = entry.parent
    return lineage


def _estimate(remove: list[_Entry]) -> int:
    # A generation can share every partition with CURRENT. Only the last link
    # retires the file; do not promise filesystem-block or compressed sizes.
    links = Counter[tuple[int, int]]()
    size = 0
    for entry in remove:
        for info in entry.files.values():
            key = (info.st_dev, info.st_ino)
            links[key] += 1
            if info.st_nlink == 1 or (info.st_ino and links[key] == info.st_nlink):
                size += info.st_size
    return size


def _token(entries: dict[str, _Entry]) -> str:
    fingerprint = sha256()
    for _name, entry in sorted(entries.items()):
        fingerprint.update(entry.version.model_dump_json().encode())
        for path, info in entry.files.items():
            fingerprint.update(
                json.dumps(
                    [
                        str(path),
                        info.st_dev,
                        info.st_ino,
                        info.st_nlink,
                        info.st_size,
                        info.st_mtime_ns,
                        info.st_ctime_ns,
                    ]
                ).encode()
            )
    return fingerprint.hexdigest()


@dataclass
class _Plan:
    preview: MarketVersions
    remove: list[_Entry]
    pending: list[_Entry] = field(default_factory=list)


def _plan(
    config: WorkspaceConfig,
    db: sqlite3.Connection,
    active: Path,
    keep: int,
    min_age_days: int,
) -> _Plan:
    records = {p.name: p.lstat() for p in active.parent.iterdir()}
    ordered = sorted(
        records,
        key=lambda name: (name != active.name, -records[name].st_mtime_ns, name),
    )
    entries = {
        name: _inspect(active.parent / name, records[name], db)
        for name in ordered
        if _identifier(name)
    }
    entries[active.name].version.protection = "current"
    pins = _references(config, db)
    lineage = _lineage(entries, active.name)
    cutoff = time_ns() - min_age_days * _DAY_NS
    remove: list[_Entry] = []
    # Preserve the chain leading to each retained ancestor. Only retire the
    # oldest contiguous suffix, oldest first, so interruption never orphans a pin.
    eligible = pins is not None
    for depth in range(len(lineage) - 1, 0, -1):
        name = lineage[depth]
        entry = entries[name]
        if depth <= keep:
            entry.version.protection = "rollback"
        elif pins is not None and name in pins:
            entry.version.protection = "referenced"
        elif records[name].st_mtime_ns >= cutoff:
            entry.version.protection = "recent"
        elif eligible and _TRASH + name not in records:
            entry.version.protection = None
            remove.append(entry)
            continue
        eligible = False

    pending: list[_Entry] = []
    # CLI can finish a previous interrupted detachment. No unpreviewed trash
    # is deleted by the desktop endpoint.
    for name in ordered:
        target = name.removeprefix(_TRASH)
        if (
            target != name
            and _identifier(target)
            and pins is not None
            and target not in pins
            and target not in entries
        ):
            path = active.parent / name
            trash = _new_entry(path, records[name])
            try:
                _check(path, directory=True)
                _contents(trash, path)
                _parent(path)
                if path / RECEIPT in trash.files:
                    _metadata(path / RECEIPT, 2048)
            except (OSError, ValueError, KeyError, pl.exceptions.PolarsError):
                continue
            pending.append(trash)

    return _Plan(
        MarketVersions(
            versions=[entry.version for entry in entries.values()],
            preview_token=_token(entries) if remove else None,
            reclaimable_bytes=_estimate(remove),
        ),
        remove,
        pending,
    )


def _retire(entry: _Entry) -> str:
    source = entry.directories[0]
    target = source
    if not source.name.startswith(_TRASH):
        target = source.with_name(_TRASH + source.name)
        if target.exists() or target.is_symlink():
            raise ValueError("Cleanup destination exists")
        source.rename(target)
    # Remove only the reviewed names. Unexpected additions stay in .prune-.
    for path in entry.directories:
        _check(target / path.relative_to(source), directory=True)
    for path, expected in entry.files.items():
        file = target / path.relative_to(source)
        actual = _check(file)
        if (
            not os.path.samestat(expected, actual)
            or expected.st_size != actual.st_size
            or expected.st_mtime_ns != actual.st_mtime_ns
        ):
            raise ValueError("Market generation changed during cleanup")
        file.unlink()
    for path in reversed(entry.directories):
        (target / path.relative_to(source)).rmdir()
    return source.name


@contextmanager
def _review(
    config: WorkspaceConfig,
    keep: int = 2,
    min_age_days: int = 7,
) -> Iterator[_Plan]:
    root = config.data_dir
    _check(config.root, directory=True)
    _check(root, directory=True)
    try:
        _check(root / "CURRENT")
    except FileNotFoundError:
        yield _Plan(
            MarketVersions(versions=[], preview_token=None, reclaimable_bytes=0), []
        )
        return
    _check(config.database_path)
    try:
        _check(root / ".sync-writer.sqlite")
    except FileNotFoundError:
        pass
    # Same order as sync. Keep locks until all approved files are detached:
    # no checkpoint planning, publication, active reader, job or history change.
    with sync_writer(root) as acquired:
        if not acquired:
            raise GenerationBusyError("Market sync in progress")
        with (
            generation_access(root, exclusive=True),
            transaction(config.database_path, immediate=True) as db,
        ):
            if db.execute(
                """SELECT 1 FROM background_jobs WHERE status IN ('QUEUED','RUNNING')
                UNION ALL SELECT 1 FROM data_sync_runs WHERE status='RUNNING' LIMIT 1"""
            ).fetchone():
                raise GenerationBusyError("Market workspace is busy")
            active = published_directory(root)
            if active == root:
                raise ValueError("Market generation changed during review")
            yield _plan(config, db, active, keep, min_age_days)


def list_market_versions(config: WorkspaceConfig) -> MarketVersions:
    with _review(config) as plan:
        return plan.preview


def cleanup_market_versions(
    config: WorkspaceConfig, *, preview_token: str
) -> MarketCleanup:
    with _review(config) as plan:
        if (
            not plan.preview.preview_token
            or preview_token != plan.preview.preview_token
        ):
            raise ValueError("Market versions changed; refresh the preview")
        return MarketCleanup(
            removed=[_retire(entry) for entry in plan.remove],
            reclaimed_bytes=plan.preview.reclaimable_bytes,
        )


def prune_workspace(
    config: WorkspaceConfig,
    *,
    apply: bool,
    keep: int,
    min_age_days: int,
) -> dict[str, object]:
    """Keep the established CLI output, but honor the same workspace pins."""
    with _review(config, keep, min_age_days) as plan:
        versions = plan.preview.versions
        return {
            "active": versions[0].id if versions else None,
            "protected": sorted(v.id for v in versions if v.protection is not None),
            "remove": sorted(entry.version.id for entry in plan.remove),
            "pending_cleanup": sorted(p.directories[0].name for p in plan.pending),
            "removed": [_retire(e) for e in plan.pending + plan.remove]
            if apply
            else [],
            "apply": apply,
        }
