"""Validate the contents of a single ETL staging directory before cleanup."""

import re
import stat
from pathlib import Path
from uuid import UUID

_STAGED_FILE = re.compile(
    r"manifest\.(?:json|tmp)|batch_[0-9]{8}_[0-9]{8}\.parquet(?:\.tmp)?"
)


def _check_entry(path: Path, kind: int) -> None:
    info = path.lstat()
    if stat.S_IFMT(info.st_mode) != kind or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise OSError("Unexpected entry in sync staging")


def staged_run(data_dir: Path, run_id: str) -> tuple[Path, list[Path]] | None:
    # Only canonical ETL UUIDs own staging files; never interpret legacy
    # database IDs or provider-supplied scopes as file paths.
    try:
        if str(UUID(run_id)) != run_id:
            return None
    except ValueError:
        return None
    staging = data_dir / ".staging"
    directory = staging / f"run_{run_id}"
    try:
        for path in (data_dir, staging, directory):
            _check_entry(path, stat.S_IFDIR)
    except FileNotFoundError:
        return None
    files = list(directory.iterdir())
    for path in files:
        _check_entry(path, stat.S_IFREG)
        if not _STAGED_FILE.fullmatch(path.name):
            raise OSError("Unrecognized sync staging file")
    return directory, files


def remove_staged_run(data_dir: Path, run_id: str) -> None:
    staged = staged_run(data_dir, run_id)
    if staged is not None:
        directory, files = staged
        for path in files:
            path.unlink(missing_ok=True)
        directory.rmdir()
