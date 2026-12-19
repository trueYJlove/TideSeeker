"""Create a verified data-only backup or restore it into an isolated sibling."""

import logging
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from time import sleep
from uuid import uuid4

from quant_engine.config import WorkspaceConfig, _initialize_workspace
from quant_engine.data.generations import (
    GenerationBusyError,
    generation_access,
    published_directory,
)
from quant_engine.data.store import (
    _TABLES,
    _YEARLY_TABLES,
    _check_parquet,
    _daily_bar_date_bounds,
)
from quant_engine.data.sync_state import sync_writer
from quant_engine.db.sqlite import transaction
from quant_engine.workspace.archive import (
    Entry,
    directory,
    inspect_bundle,
    read_bundle,
    regular,
    write_bundle,
)
from quant_engine.workspace.business import (
    _ARTIFACT_SCHEMAS,
    ARTIFACTS,
    TABLES,
    capture,
    rebuild,
    require,
    table_file,
)
from quant_engine.workspace.models import WorkspaceBackupPreview, WorkspaceRestored


def _backup_path(path: Path) -> None:
    directory(path.parent)
    require(path.suffix.lower() == ".tidebackup" and ":" not in path.name)


def _outside(config: WorkspaceConfig, parent: Path) -> None:
    directory(parent)
    require(
        not parent.resolve(strict=True).is_relative_to(config.root.resolve(strict=True))
    )


def _market_files(source: Path) -> dict[str, tuple[str, Path]]:
    """Enumerate the known schema without treating IO failures as empty tables.

    Optional names may be absent from a successfully scanned parent. A discovered
    name must be accessible, and each discovered year must contain its part file.
    Do not reuse the normal reader's best-effort glob for backup inventory.
    """
    scanned: dict[Path, dict[str, str]] = {}

    def children(parent: Path) -> dict[str, str]:
        if parent not in scanned:
            directory(parent)
            with os.scandir(parent) as entries:
                scanned[parent] = {
                    entry.name: entry.name.casefold() for entry in entries
                }
        return scanned[parent]

    def present(parent: Path, name: str) -> bool:
        names = children(parent)
        if name not in names:
            # Windows file lookup ignores case. Refuse a noncanonical spelling
            # rather than silently dropping what may be a live table.
            require(name.casefold() not in names.values())
            return False
        require(sum(folded == name.casefold() for folded in names.values()) == 1)
        return True

    def collect(name: str, part: Path) -> None:
        regular(part)
        files["market/" + part.relative_to(source).as_posix()] = (name, part)

    files: dict[str, tuple[str, Path]] = {}
    for name, table in _TABLES.items():
        parent = source
        # Missing optional ancestors are allowed only after a successful scan.
        for component in Path(table.path).parts[:-1]:
            if not present(parent, component):
                break
            parent /= component
        else:
            leaf = Path(table.path).name
            if not present(parent, leaf):
                continue
            path = parent / leaf
            if name not in _YEARLY_TABLES:
                collect(name, path)
                continue
            for year, folded in children(path).items():
                if re.fullmatch(r"year=[0-9]{4}", folded):
                    require(year == folded and year != "year=0000")
                    part_dir = path / year
                    require(present(part_dir, "part.parquet"))
                    collect(name, part_dir / "part.parquet")
    return files


def _strategy_files(root: Path) -> dict[str, Path]:
    strategies = root / "strategies"
    directory(strategies)
    return {
        "strategies/" + path.name: path
        for path in strategies.iterdir()
        if path.suffix.lower() in (".yml", ".yaml")
    }


def _capture(config: WorkspaceConfig, stage: Path, bundle: Path) -> None:
    directory(config.data_dir)
    regular(config.database_path)
    lease = config.data_dir / ".sync-writer.sqlite"
    if os.path.lexists(lease):
        regular(lease)
    with sync_writer(config.data_dir) as acquired:
        if not acquired:
            raise GenerationBusyError()
        _capture_idle(config, stage, bundle)


def _capture_idle(config: WorkspaceConfig, stage: Path, bundle: Path) -> None:
    with (
        generation_access(config.data_dir, exclusive=True),
        transaction(config.database_path, immediate=True) as writer,
    ):
        active = published_directory(config.data_dir)
        generation = None if active == config.data_dir else active.name
        runs = capture(config, writer, stage)
        files = {table_file(t): stage / table_file(t) for t in TABLES}
        market = _market_files(active)
        files.update({entry: path for entry, (_, path) in market.items()})
        strategies = _strategy_files(config.root)
        initial = {name: regular(path).st_mtime_ns for name, path in strategies.items()}
        files.update(strategies)
        for run in runs:
            for name in ARTIFACTS:
                relative = f"backtest_artifacts/{run}/{name}"
                files[relative] = config.root / relative
        write_bundle(
            bundle,
            files,
            generation,
            datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            config.tushare_token,
        )
        require(_market_files(active) == market)
        require(_strategy_files(config.root) == strategies)
        require(
            all(
                regular(path).st_mtime_ns == initial[name]
                for name, path in strategies.items()
            )
        )


def _materialize(
    bundle: Path,
    stage: Path,
    root: Path,
    token: str | None = None,
) -> WorkspaceBackupPreview:
    stage.mkdir(mode=0o700)
    header, digest, size = read_bundle(bundle, stage, token)
    paths = {entry.path for entry in header.files}
    market = stage / "market"
    market.mkdir(exist_ok=True)
    inventory = _market_files(market)
    require(inventory.keys() == {name for name in paths if name.startswith("market/")})
    daily_files = []
    for name, path in inventory.values():
        _check_parquet(path, _TABLES[name])
        if name == "daily_bars":
            daily_files.append(path)
    bounds = _daily_bar_date_bounds(daily_files)
    data = stage / "data"
    if header.generation is None:
        market.rename(data)
    else:
        generations = data / ".generations"
        generations.mkdir(parents=True)
        market.rename(generations / header.generation)
        (data / "CURRENT").write_text(header.generation, encoding="ascii")
    _initialize_workspace(stage)
    strategies, backtests, trades = rebuild(stage, root, paths)
    return WorkspaceBackupPreview(
        file_name=bundle.name,
        preview_token=digest,
        created_at=header.created_at,
        format_version=header.format_version,
        database_version=header.database_version,
        start_date=bounds[0].isoformat() if bounds else None,
        end_date=bounds[1].isoformat() if bounds else None,
        file_count=len(paths),
        size_bytes=size,
        strategies=strategies,
        backtests=backtests,
        journal_trades=trades,
    )


def _rename_with_retry(src: Path, dst: Path) -> None:
    if os.name != "nt":
        src.rename(dst)
        return
    for attempt in range(5):
        try:
            src.rename(dst)
            return
        except PermissionError:
            if attempt == 4:
                raise
            sleep(0.02 * (2**attempt))


def export_backup(config: WorkspaceConfig, path: Path) -> WorkspaceBackupPreview:
    _backup_path(path)
    _outside(config, path.parent)
    if os.path.lexists(path):
        raise FileExistsError()
    scratch = Path(mkdtemp(dir=path.parent, prefix=".tide-export-"))
    published = False
    try:
        bundle = scratch / path.name
        _capture(config, scratch, bundle)
        # Export is not successful until the result passes the same full restore
        # into a disposable directory as a user-selected import would.
        check = scratch / "check"
        preview = _materialize(bundle, check, check)
        bundle.chmod(0o600)
        if os.name == "nt":
            _rename_with_retry(
                bundle, path
            )  # MoveFile fails if the chosen file exists.
        else:
            path.hardlink_to(bundle)  # atomic and no-replace on POSIX
        published = True
        return preview
    finally:
        try:
            shutil.rmtree(scratch, ignore_errors=published)
        except OSError:
            if not published:
                raise
            logging.getLogger("quant_engine.workspace").warning(
                "Could not remove export scratch directory after backup publish"
            )


def _market_table_for_entry(entry_path: str) -> str:
    for name, table in _TABLES.items():
        base = "market/" + table.path
        if name in _YEARLY_TABLES:
            pattern = re.escape(base) + r"/year=[0-9]{4}/part\.parquet"
            if re.fullmatch(pattern, entry_path):
                return name
        elif entry_path == base:
            return name
    raise ValueError(f"Unexpected market entry: {entry_path}")


def _preview_stream(
    bundle: Path, stage: Path, token: str | None = None
) -> WorkspaceBackupPreview:
    import polars as pl

    stage.mkdir(mode=0o700)
    low_date = None
    high_date = None

    def check_parquet(entry: Entry, temp_path: Path) -> None:
        nonlocal low_date, high_date
        if entry.path.startswith("market/"):
            name = _market_table_for_entry(entry.path)
            _check_parquet(temp_path, _TABLES[name])
            if name == "daily_bars":
                part_bounds = _daily_bar_date_bounds([temp_path])
                if part_bounds is not None:
                    start, end = part_bounds
                    low_date = start if low_date is None else min(low_date, start)
                    high_date = end if high_date is None else max(high_date, end)
            return
        parts = entry.path.split("/")
        require(len(parts) == 3 and parts[0] == "backtest_artifacts")
        schema = _ARTIFACT_SCHEMAS.get(parts[2])
        require(schema is not None)
        assert schema is not None
        require(pl.read_parquet_schema(temp_path) == pl.Schema(schema))

    header, digest, size = inspect_bundle(bundle, stage, token, check_parquet)
    paths = {entry.path for entry in header.files}
    _initialize_workspace(stage)
    strategies, backtests, trades = rebuild(
        stage, stage, paths, verify_artifact_schemas=False
    )
    return WorkspaceBackupPreview(
        file_name=bundle.name,
        preview_token=digest,
        created_at=header.created_at,
        format_version=header.format_version,
        database_version=header.database_version,
        start_date=low_date.isoformat() if low_date is not None else None,
        end_date=high_date.isoformat() if high_date is not None else None,
        file_count=len(paths),
        size_bytes=size,
        strategies=strategies,
        backtests=backtests,
        journal_trades=trades,
    )


def preview_backup(path: Path) -> WorkspaceBackupPreview:
    _backup_path(path)
    try:
        ctx = TemporaryDirectory(dir=path.parent, prefix=".tide-preview-")
    except OSError:
        ctx = TemporaryDirectory(prefix="tide-preview-")
    with ctx as tmp:
        return _preview_stream(path, Path(tmp) / "check")


def restore_backup(
    config: WorkspaceConfig, path: Path, parent: Path, token: str
) -> WorkspaceRestored:
    _backup_path(path)
    _outside(config, parent)
    # No caller-supplied workspace name. Same-volume publication after validation;
    # no writes to the running workspace and no change to the app's workspace setting.
    destination = parent / f"TideSeeker-{uuid4().hex}"
    with TemporaryDirectory(dir=parent, prefix=".tide-restore-") as tmp:
        stage = Path(tmp) / "workspace"
        _materialize(path, stage, destination, token)
        if os.path.lexists(destination):
            raise FileExistsError()
        _rename_with_retry(stage, destination)
    return WorkspaceRestored(folder_name=destination.name)
