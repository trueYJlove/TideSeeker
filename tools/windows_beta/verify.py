"""Offline verification of a freshly extracted portable folder. No user files."""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from queue import Queue
from threading import Thread

HOME = Path(__file__).resolve().parent
SERVICES = HOME / "resources/services"
FLAGS = ["-I", "-B", "-X", "utf8"]
STRATEGIES = {
    "a_share_mf_core_v1",
    "a_share_mf_quality_v1",
    "a_share_mf_core_v2",
    "a_share_mf_all_a_v2",
    "a_share_st_momentum_v1",
    "a_share_st_20cm_v1",
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify_files(home: Path):
    files = json.loads((home / "FILES.json").read_text(encoding="utf-8"))
    actual_files = {p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()}
    require(actual_files == set(files) | {"FILES.json"}, "Unexpected files; extract to an empty folder")
    for rel, digest in files.items():
        with (home / rel).open("rb") as src:
            actual = hashlib.file_digest(src, "sha256").hexdigest()
        require(actual == digest, f"File checksum mismatch: {rel}")


def clean_env(workspace: Path):
    env = {
        k: v for k, v in os.environ.items()
        if not k.upper().startswith(("QUANT_", "TIDESEEKER_", "TUSHARE_", "PYTHON"))
    }
    env["QUANT_WORKSPACE_DIR"] = str(workspace)
    env["TIDESEEKER_ADAPTER_PYTHON"] = str(SERVICES / "data-adapters/runtime/python.exe")
    return env


def check_adapters(workspace: Path):
    env = clean_env(workspace)
    python = env["TIDESEEKER_ADAPTER_PYTHON"]
    worker = SERVICES / "data-adapters/worker.py"
    # No login, token or provider request. Exercise the real worker's error protocol.
    subprocess.run(
        [python, *FLAGS, "-c", "import baostock, akshare, pandas"],
        cwd=workspace, env=env, check=True, timeout=30,
    )
    result = subprocess.run(
        [python, *FLAGS, worker], cwd=workspace, env=env, timeout=10, check=True,
        input=b'{"id":42,"provider":"offline","api":"noop","params":{}}\n',
        stdout=subprocess.PIPE,
    )
    reply = json.loads(result.stdout)
    require(reply["id"] == 42 and "error" in reply, "Adapter worker did not reply")


def check_engine(workspace: Path):
    server = subprocess.Popen(
        [sys.executable, *FLAGS, "-m", "quant_engine.main"], cwd=workspace,
        env=clean_env(workspace), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    try:
        ready = Queue()
        Thread(target=lambda: ready.put(server.stdout.readline()), daemon=True).start()
        event = json.loads(ready.get(timeout=15))
        require(event["event"] == "ENGINE_READY" and event["host"] == "127.0.0.1", "Not ready")
        require(event["pid"] == server.pid, "Unexpected engine process")

        def get(route):
            with closing(HTTPConnection("127.0.0.1", event["port"], timeout=5)) as conn:
                conn.request("GET", "/api/v1/" + route,
                             headers={"X-Session-Token": event["session_token"]})
                response = conn.getresponse()
                require(response.status == 200, f"{route}: {response.status}")
                return json.loads(response.read())

        from quant_engine.db.sqlite import DB_SCHEMA_VERSION

        require(get("system/health")["status"] == "ok", "Unhealthy")
        require(get("system/status")["schema_version"] == DB_SCHEMA_VERSION, "Unexpected DB schema")
        builtins = {item["id"] for item in get("strategies")["items"] if item["is_builtin"]}
        require(STRATEGIES <= builtins, "Missing built-in strategies")
        server.stdin.close()
        require(server.wait(timeout=10) == 0, "Shutdown failed")
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()
        server.stdout.close()
        server.stdin.close()


def check_upgrade(root: Path):
    # Generate a v6 fixture using the project's migrations. Never use an existing workspace.
    from quant_engine.db.sqlite import DB_SCHEMA_VERSION, _MIGRATIONS

    before = root / "backup"
    before.mkdir()
    (before / "config.json").write_text('{"sentinel": 42}', encoding="utf-8")
    (before / "config.json").chmod(0o600)
    with closing(sqlite3.connect(before / "workspace.db")) as db:
        for migration in _MIGRATIONS[:6]:
            for statement in migration:
                db.execute(statement)
        db.execute("PRAGMA user_version=6")
        db.execute(
            "INSERT INTO trade_journal(ts_code, entry_date, entry_price, entry_shares) "
            "VALUES ('600000.SH', '2025-02-20', 10.0, 100)"
        )
        db.commit()
    trial = root / "migrated"
    shutil.copytree(before, trial)
    check_engine(trial)
    restored = root / "restored"
    shutil.copytree(before, restored)
    for path, expected in ((trial, DB_SCHEMA_VERSION), (before, 6), (restored, 6)):
        with closing(sqlite3.connect(path / "workspace.db")) as db:
            require(db.execute("PRAGMA user_version").fetchone() == (expected,), "Schema mismatch")
            row = db.execute("SELECT ts_code, entry_shares FROM trade_journal").fetchone()
            require(row == ("600000.SH", 100), "Journal entry lost")
            require(db.execute("PRAGMA integrity_check").fetchone() == ("ok",), "DB integrity")
        require(json.loads((path / "config.json").read_text()) == {"sentinel": 42}, "Config changed")


def main():
    require(Path(sys.executable).resolve() == (SERVICES / "quant-engine/runtime/python.exe").resolve(),
            "Run with the packaged engine Python")
    verify_files(HOME)
    with tempfile.TemporaryDirectory(prefix="寻潮 Beta ") as folder:
        root = Path(folder)
        fresh = root / "空 工作区"
        fresh.mkdir()
        check_adapters(fresh)
        check_engine(fresh)
        check_upgrade(root)
    print("PASS: files, adapter imports/worker, engine, built-ins, v6 copy upgrade and rollback copy")


if __name__ == "__main__":
    main()
