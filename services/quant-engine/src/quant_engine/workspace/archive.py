"""TideSeeker v1: bounded, uncompressed data streams with a SHA-256 manifest.

No general-purpose archive extraction, symbolic links, executable modes, SQLite
images, arbitrary filenames or decompression. A checksum is not a signature.
"""

import hashlib
import os
import re
import stat
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Literal

from pydantic import Field

from quant_engine.data.store import _TABLES, _YEARLY_TABLES
from quant_engine.workspace.business import (
    ARTIFACTS,
    DB_VERSION,
    MAX_ROW,
    MAX_YAML,
    TABLES,
    require,
    safe_identifier,
    table_file,
)
from quant_engine.workspace.models import Closed

MAGIC = b"TideSeeker\x00"
MAX_HEADER = 8 * 1024 * 1024
MAX_BYTES = 16 * 1024**3
MAX_FILES = 20_000
_TRAILER = 32 + 4
_RECORDS = frozenset(map(table_file, TABLES))


class Entry(Closed):
    path: str = Field(min_length=1, max_length=256)
    size: int = Field(ge=0, le=MAX_BYTES)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")


class Manifest(Closed):
    format_version: Literal[1]
    database_version: int
    created_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
    generation: str | None = Field(pattern="^[a-f0-9]{32}$")
    files: list[Entry] = Field(min_length=len(TABLES), max_length=MAX_FILES)


def directory(path: Path) -> None:
    require(path.is_absolute() and ".." not in path.parts)
    if os.name == "nt":
        require(not path.drive.startswith("\\\\"))
        for part in path.parts[1:]:
            require(":" not in part and part == part.rstrip(" ."))
    for item in (*reversed(path.parents), path):
        info = item.lstat()
        require(stat.S_ISDIR(info.st_mode) and not _linked(info))


def _linked(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def regular(path: Path) -> os.stat_result:
    directory(path.parent)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and not _linked(info))
    return info


def _allowed(path: str, size: int) -> bool:
    if path in _RECORDS:
        return True
    if re.fullmatch(r"strategies/[a-z][a-z0-9_]{2,47}\.ya?ml", path):
        return size <= MAX_YAML and safe_identifier(Path(path).stem)
    parts = path.split("/")
    if len(parts) == 3 and parts[0] == "backtest_artifacts":
        return (
            safe_identifier(parts[1])
            and parts[2] in ARTIFACTS
            and (not parts[2].endswith(".json") or size <= MAX_ROW)
        )
    for name, table in _TABLES.items():
        base = "market/" + table.path
        if name in _YEARLY_TABLES:
            if re.fullmatch(re.escape(base) + r"/year=[0-9]{4}/part\.parquet", path):
                return "/year=0000/" not in path
        elif path == base:
            return True
    return False


def _copy(source: BinaryIO, sink: BinaryIO, size: int, secret: bytes = b"") -> str:
    digest = hashlib.sha256()
    tail = b""
    while size:
        chunk = source.read(min(1024**2, size))
        require(bool(chunk))
        if secret:
            require(secret not in tail + chunk)
            tail = chunk[-len(secret) :]
        size -= len(chunk)
        digest.update(chunk)
        sink.write(chunk)
    return digest.hexdigest()


def write_bundle(
    bundle: Path,
    files: Mapping[str, Path],
    generation: str | None,
    created_at: str,
    secret: str | None,
) -> None:
    require(len(files) <= MAX_FILES)
    entries: list[Entry] = []
    with bundle.open("xb") as sink:
        sink.write(MAGIC)
        for name, source in sorted(files.items()):
            before = regular(source)
            # Only market partitions may legitimately be shared via hard links.
            require(name.startswith("market/") or before.st_nlink == 1)
            require(sink.tell() + before.st_size <= MAX_BYTES)
            require(_allowed(name, before.st_size))
            with source.open("rb") as stream:
                require(os.path.samestat(before, os.fstat(stream.fileno())))
                checksum = _copy(stream, sink, before.st_size, (secret or "").encode())
                require(not stream.read(1))
            after = regular(source)
            require(
                os.path.samestat(before, after)
                and before.st_mtime_ns == after.st_mtime_ns
            )
            entries.append(Entry(path=name, size=before.st_size, sha256=checksum))
        header = (
            Manifest(
                format_version=1,
                database_version=DB_VERSION,
                created_at=created_at,
                generation=generation,
                files=entries,
            )
            .model_dump_json()
            .encode()
        )
        require(len(header) <= MAX_HEADER)
        sink.write(header)
        sink.write(hashlib.sha256(header).digest())
        sink.write(len(header).to_bytes(4, "big"))
        require(sink.tell() <= MAX_BYTES)
        sink.flush()
        os.fsync(sink.fileno())


def _read_manifest(
    source: BinaryIO, size: int, token: str | None
) -> tuple[Manifest, str]:
    require(len(MAGIC) + _TRAILER < size <= MAX_BYTES)
    require(source.read(len(MAGIC)) == MAGIC)
    source.seek(-_TRAILER, os.SEEK_END)
    digest = source.read(32)
    length = int.from_bytes(source.read(4), "big")
    require(0 < length <= MAX_HEADER and length + _TRAILER + len(MAGIC) <= size)
    source.seek(-(_TRAILER + length), os.SEEK_END)
    raw = source.read(length)
    require(hashlib.sha256(raw).digest() == digest)
    require(token is None or token == digest.hex())
    header = Manifest.model_validate_json(raw)
    require(
        header.model_dump_json().encode() == raw
        and header.database_version == DB_VERSION
    )
    require(datetime.fromisoformat(header.created_at).tzinfo is not None)
    names = {e.path for e in header.files}
    require(
        _RECORDS <= names and len({n.casefold() for n in names}) == len(header.files)
    )
    require(all(_allowed(e.path, e.size) for e in header.files))
    require(sum(e.size for e in header.files) == size - length - _TRAILER - len(MAGIC))
    source.seek(len(MAGIC))
    return header, digest.hex()


def read_bundle(
    bundle: Path, stage: Path, token: str | None
) -> tuple[Manifest, str, int]:
    before = regular(bundle)
    size = before.st_size
    with bundle.open("rb") as source:
        require(os.path.samestat(before, os.fstat(source.fileno())))
        header, digest = _read_manifest(source, size, token)
        for entry in header.files:
            target = stage / entry.path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                require(_copy(source, output, entry.size) == entry.sha256)
    return header, digest, size


def inspect_bundle(
    bundle: Path,
    stage: Path,
    token: str | None,
    on_parquet: Callable[[Entry, Path], None],
) -> tuple[Manifest, str, int]:
    """Validate every stream without keeping extracted Parquet files on disk."""
    before = regular(bundle)
    size = before.st_size
    temp_parquet = stage / ".inspect.parquet"
    with bundle.open("rb") as source:
        require(os.path.samestat(before, os.fstat(source.fileno())))
        header, digest = _read_manifest(source, size, token)
        for entry in header.files:
            if entry.path.endswith(".parquet"):
                try:
                    with temp_parquet.open("xb") as output:
                        require(_copy(source, output, entry.size) == entry.sha256)
                    on_parquet(entry, temp_parquet)
                finally:
                    temp_parquet.unlink(missing_ok=True)
            else:
                target = stage / entry.path
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as output:
                    require(_copy(source, output, entry.size) == entry.sha256)
    return header, digest, size
