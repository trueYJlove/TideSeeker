"""Cross-process reader protection and explicit market generation maintenance."""

import shutil
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import closing, contextmanager
from os import stat_result
from pathlib import Path
from time import time_ns
from uuid import UUID

_ACCESS_FILE = ".generation-access.sqlite"
_TRASH = ".prune-"
_PARENT = ".parent"
_DAY_NS = 86_400_000_000_000


class GenerationBusyError(RuntimeError):
    """A reader, import or publisher is still using this workspace."""


def _identifier(value: str) -> bool:
    try:
        return UUID(value).hex == value
    except ValueError:
        return False


def _linked(info: stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


@contextmanager
def generation_access(root: Path, *, exclusive: bool = False) -> Iterator[None]:
    """Use rollback-mode SQLite locking; process exit releases either lock."""
    path = root / _ACCESS_FILE
    try:
        if _linked(path.lstat()):
            raise ValueError("Market generation lock must not be a link")
    except FileNotFoundError:
        pass
    if not exclusive and path.exists():
        target = path.as_uri() + "?mode=ro"
    else:
        target = str(path)
    with closing(
        sqlite3.connect(
            target,
            uri=target != str(path),
            timeout=0 if exclusive else 5,
            check_same_thread=False,
        )
    ) as db:
        try:
            if db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
                raise ValueError("Market generation lock must use DELETE journal mode")
            db.execute("BEGIN EXCLUSIVE" if exclusive else "BEGIN")
            if not exclusive:
                # BEGIN alone is deferred. The schema read takes a shared lock.
                db.execute("SELECT name FROM sqlite_schema LIMIT 1").fetchall()
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise GenerationBusyError(
                    "Market generations are busy; retry after reads and jobs finish"
                ) from error
            raise
        yield


def published_directory(data_dir: Path) -> Path:
    """Resolve the active generation. Callers must hold a lease before using it."""
    pointer = data_dir / "CURRENT"
    try:
        info = pointer.lstat()
    except FileNotFoundError:
        return data_dir
    if _linked(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError("Market generation pointer must be a regular file")
    identifier = pointer.read_text(encoding="ascii")
    if not _identifier(identifier):
        raise ValueError("Invalid market generation identifier")
    generations = data_dir / ".generations"
    directory = generations / identifier
    try:
        for path in (generations, directory):
            info = path.lstat()
            if _linked(info) or not stat.S_ISDIR(info.st_mode):
                raise ValueError("Market generation directory must not be a link")
    except FileNotFoundError as error:
        raise ValueError("Published market generation is missing") from error
    return directory


@contextmanager
def pin_publication(root: Path) -> Iterator[Path]:
    """Pin a generation for the full lifetime of every file access."""
    try:
        (root / "CURRENT").lstat()
    except FileNotFoundError:
        # The legacy flat source is never a cleanup candidate. Do not create
        # lock files in unversioned or read-only imports.
        yield root
        return
    with generation_access(root):
        yield published_directory(root)


def record_parent(candidate: Path, baseline: Path, root: Path) -> None:
    """Record publication lineage before the new generation becomes visible."""
    if baseline != root:
        (candidate / _PARENT).write_text(baseline.name, encoding="ascii")


def _parent(directory: Path) -> str | None:
    marker = directory / _PARENT
    try:
        info = marker.lstat()
    except FileNotFoundError:
        return None
    if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_size != 32:
        raise ValueError("Invalid market generation parent marker")
    name = marker.read_text(encoding="ascii")
    if not _identifier(name):
        raise ValueError("Invalid market generation parent identifier")
    return name


def prune_generations(
    data_dir: Path, *, apply: bool = False, keep: int = 2, min_age_days: int = 7
) -> dict[str, object]:
    """Keep CURRENT, at least two rollback candidates, and all recent generations."""
    if keep < 2 or min_age_days < 1:
        raise ValueError("Keep two or more previous generations and at least one day")
    if not data_dir.is_dir() or _linked(data_dir.lstat()):
        raise ValueError("An existing workspace data directory is required")
    # The data-only CLI predates workspace provenance. Never bypass a
    # workspace's backtest/sync pins by falling back to that policy.
    evidence = (
        data_dir.parent / "workspace.db",
        data_dir.parent / "backtest_artifacts",
    )
    if any(path.exists() or path.is_symlink() for path in evidence):
        from quant_engine.config import WorkspaceConfig
        from quant_engine.data.market_versions import prune_workspace

        return prune_workspace(
            WorkspaceConfig(data_dir.parent, {}, None),
            apply=apply,
            keep=keep,
            min_age_days=min_age_days,
        )
    root = data_dir.resolve()
    inactive: dict[str, object] = {
        "active": None,
        "protected": [],
        "remove": [],
        "pending_cleanup": [],
        "removed": [],
        "apply": apply,
    }
    try:
        (root / "CURRENT").lstat()
    except FileNotFoundError:
        return inactive
    with generation_access(root, exclusive=True):
        active = published_directory(root)
        if active == root:
            return inactive
        generations = active.parent
        old: dict[str, int] = {}
        trash: list[Path] = []
        for path in generations.iterdir():
            name = path.name
            if name == active.name:
                continue
            if not _identifier(name.removeprefix(_TRASH)):
                continue
            info = path.lstat()
            if _linked(info) or not stat.S_ISDIR(info.st_mode):
                continue
            if name.startswith(_TRASH):
                trash.append(path)
            else:
                old[name] = info.st_mtime_ns

        protected = {active.name}
        node = active
        for _ in range(keep):
            parent = _parent(node)
            if parent is None or parent not in old or parent in protected:
                break
            protected.add(parent)
            node = generations / parent
        # Legacy generations do not have parent metadata; fill the minimum by
        # directory modification time without claiming these are valid backups.
        for name in sorted(old, key=lambda name: (old[name], name), reverse=True):
            if len(protected) >= keep + 1:
                break
            protected.add(name)

        cutoff = time_ns() - min_age_days * _DAY_NS
        remove = sorted(
            name
            for name, stamp in old.items()
            if name not in protected and stamp < cutoff
        )
        removed: list[str] = []
        if apply:
            for path in sorted(trash):
                shutil.rmtree(path)
                removed.append(path.name)
            for name in remove:
                # Detach atomically before removing contents. If interrupted,
                # the next run sees trash, not a partial rollback candidate.
                bin_path = generations / (_TRASH + name)
                if bin_path.exists() or bin_path.is_symlink():
                    raise ValueError("Market generation cleanup destination exists")
                (generations / name).rename(bin_path)
                shutil.rmtree(bin_path)
                removed.append(name)
        return {
            "active": active.name,
            "protected": sorted(protected),
            "remove": remove,
            "pending_cleanup": sorted(path.name for path in trash),
            "removed": removed,
            "apply": apply,
        }
