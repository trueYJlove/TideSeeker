"""Maintenance coverage on synthetic workspaces and real child processes."""

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from time import monotonic, sleep, time
from uuid import uuid4

import polars as pl
import pytest

from quant_engine.cli import main
from quant_engine.data.generations import GenerationBusyError, prune_generations
from quant_engine.data.providers.local_parquet import LocalParquetProvider
from quant_engine.data.store import ParquetStore


def _publish(data: Path, day: int) -> str:
    market = ParquetStore(data)
    market.write(
        "trade_calendar",
        pl.DataFrame(
            {"trade_date": [date(2025, 1, day)]}, schema=market.schema("trade_calendar")
        ),
    )
    return (data / "CURRENT").read_text(encoding="ascii")


def _age(data: Path, ids: list[str]) -> None:
    old = time() - 9 * 86_400
    for name in ids:
        os.utime(data / ".generations" / name, (old, old))


def test_preview_and_apply_keep_current_lineage_and_recent_work(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    lineage = [_publish(data, day) for day in range(1, 6)]
    _age(data, lineage)
    root = data / ".generations"
    latest_unknown = root / uuid4().hex
    latest_unknown.mkdir()
    unrelated = root / "notes"
    unrelated.mkdir()
    cmd = ["prune-market-generations", "--workspace", str(tmp_path)]
    assert main(cmd) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["active"] == lineage[-1]
    assert set(plan["protected"]) == set(lineage[2:])
    assert set(plan["remove"]) == set(lineage[:2])
    assert plan["removed"] == []
    assert all((root / name).is_dir() for name in lineage)
    assert not (tmp_path / "workspace.db").exists()
    assert not (tmp_path / "config.json").exists()

    assert main([*cmd, "--apply"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert set(result["removed"]) == set(lineage[:2])
    assert set(path.name for path in root.iterdir()) == {
        *lineage[2:],
        latest_unknown.name,
        unrelated.name,
    }
    assert ParquetStore(data).read("trade_calendar")["trade_date"].to_list() == [
        date(2025, 1, 5)
    ]


def test_refuses_invalid_pointer_and_preserves_flat_workspace(tmp_path: Path) -> None:
    data = tmp_path / "data"
    stray = data / ".generations" / uuid4().hex
    stray.mkdir(parents=True)
    assert prune_generations(data, apply=True)["removed"] == []
    assert not (data / ".generation-access.sqlite").exists()
    pointer = data / "CURRENT"
    pointer.write_text("../outside", encoding="ascii")
    with pytest.raises(ValueError, match="Invalid market generation identifier"):
        prune_generations(data, apply=True)
    assert stray.is_dir()


def test_cleanup_resumes_after_interrupted_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data"
    lineage = [_publish(data, day) for day in range(1, 5)]
    _age(data, lineage)
    root = data / ".generations"

    def interrupted(path: Path) -> None:
        assert path.name == f".prune-{lineage[0]}"
        raise OSError("interrupted after detaching")

    with monkeypatch.context() as patch:
        patch.setattr("quant_engine.data.generations.shutil.rmtree", interrupted)
        with pytest.raises(OSError, match="interrupted"):
            prune_generations(data, apply=True)
    assert not (root / lineage[0]).exists()
    assert (root / f".prune-{lineage[0]}").is_dir()
    assert all((root / name).is_dir() for name in lineage[1:])
    assert prune_generations(data, apply=True)["removed"] == [f".prune-{lineage[0]}"]


def _wait_for_file(path: Path) -> None:
    deadline = monotonic() + 15
    while not path.is_file():
        if monotonic() >= deadline:
            pytest.fail(f"Child process did not reach {path.name}")
        sleep(0.02)


@contextmanager
def _child(code: str, data: Path, ready: Path) -> Iterator[subprocess.Popen[str]]:
    with subprocess.Popen(
        [sys.executable, "-c", code, str(data), str(ready)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as child:
        try:
            _wait_for_file(ready)
            yield child
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)


def test_cleanup_cannot_reclaim_reader_from_another_process(tmp_path: Path) -> None:
    data = tmp_path / "data"
    initial = _publish(data, 1)
    ready = tmp_path / "ready"
    read_back = tmp_path / "read_back"
    code = """
import sys
from pathlib import Path
from quant_engine.data.store import ParquetStore

data, ready = map(Path, sys.argv[1:])
with ParquetStore(data).read_snapshot() as snapshot:
    ready.touch()
    sys.stdin.readline()
    day = snapshot("trade_calendar")["trade_date"].item()
    ready.with_name("read_back").write_text(day.isoformat(), encoding="ascii")
    sys.stdin.readline()
"""
    with _child(code, data, ready) as child:
        lineage = [initial, *(_publish(data, day) for day in range(2, 5))]
        _age(data, lineage)
        with pytest.raises(GenerationBusyError):
            prune_generations(data, apply=True)
        assert (data / ".generations" / initial).is_dir()
        assert child.stdin is not None
        child.stdin.write("\n")
        child.stdin.flush()
        _wait_for_file(read_back)
        assert read_back.read_text(encoding="ascii") == "2025-01-01"
        if os.name == "nt":
            child.stdin.write("\n")
            child.stdin.flush()
            assert child.wait(timeout=5) == 0
    # Windows releases the lease on a clean exit; POSIX also checks forced exit.
    assert prune_generations(data, apply=True)["removed"] == [initial]


def test_cleanup_refuses_in_flight_publication(tmp_path: Path) -> None:
    data = tmp_path / "data"
    lineage = [_publish(data, day) for day in range(1, 5)]
    _age(data, lineage)
    code = """
import sys
from pathlib import Path
from quant_engine.data.store import ParquetStore

data, ready = map(Path, sys.argv[1:])
market = ParquetStore(data)
def updates(read):
    # A candidate directory already exists, but has not published.
    ready.touch()
    sys.stdin.readline()
    yield "trade_calendar", read("trade_calendar"), None

market.apply_updates(updates)
"""
    with _child(code, data, tmp_path / "writer_ready") as child:
        with pytest.raises(GenerationBusyError):
            prune_generations(data)
        with pytest.raises(GenerationBusyError):
            prune_generations(data, apply=True)
        assert (data / "CURRENT").read_text(encoding="ascii") == lineage[-1]
        _, err = child.communicate("\n", timeout=10)
        assert child.returncode == 0, err
    assert (data / "CURRENT").read_text(encoding="ascii") != lineage[-1]
    assert prune_generations(data, apply=True)["removed"] == sorted(lineage[:2])


def test_local_import_pins_source_until_workers_have_stopped(tmp_path: Path) -> None:
    source = tmp_path / "source"
    initial = _publish(source, 1)
    provider = LocalParquetProvider(source)
    try:
        assert provider.identity.endswith(initial)
        lineage = [initial, *(_publish(source, day) for day in range(2, 5))]
        _age(source, lineage)
        provider.abort()
        with pytest.raises(GenerationBusyError):
            prune_generations(source, apply=True)
    finally:
        provider.close()
    assert prune_generations(source, apply=True)["removed"] == [initial]


def test_cleanup_does_not_follow_generation_links(tmp_path: Path) -> None:
    data = tmp_path / "data"
    lineage = [_publish(data, day) for day in range(1, 5)]
    _age(data, lineage)
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "keep.txt"
    sentinel.write_text("not market data", encoding="utf-8")
    link = data / ".generations" / uuid4().hex
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks not available")
    assert prune_generations(data, apply=True)["removed"] == [lineage[0]]
    assert link.is_symlink()
    assert sentinel.read_text(encoding="utf-8") == "not market data"
