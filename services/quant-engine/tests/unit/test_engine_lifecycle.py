import ctypes
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from time import perf_counter, sleep
from typing import BinaryIO

import httpx
import pytest

_HEALTH = "/api/v1/system/health"
_NOISY_START = """
import os
import quant_engine.config as cfg
from quant_engine.main import main
original = cfg.initialize_workspace
def noisy_init():
    print('testing redirected Python stdout')
    os.write(1, b'testing redirected native stdout\\n')
    return original()
cfg.initialize_workspace = noisy_init
raise SystemExit(main())
"""
_LOADED_START = """
import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from quant_engine import local_api
from quant_engine.main import main
original = local_api.create_app
def instrumented(port, token):
    app = original(port, token)
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=4))
    active = 0
    @app.post('/test-load')
    async def load():
        nonlocal active
        active += 1
        try:
            await asyncio.to_thread(time.sleep, 0.8)
        finally:
            active -= 1
        return {'done': True}
    @app.get('/test-load')
    async def load_status():
        return {'active': active}
    return app
local_api.create_app = instrumented
raise SystemExit(main())
"""


def _read_line(stream: BinaryIO, output: Queue[bytes]) -> None:
    output.put(stream.readline())


@contextmanager
def _engine(
    workspace: Path, code: str | None = None
) -> Iterator[tuple[subprocess.Popen[bytes], dict[str, object], str]]:
    command = (
        [sys.executable, "-m", "quant_engine.main"]
        if code is None
        else [sys.executable, "-c", code]
    )
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "QUANT_WORKSPACE_DIR": str(workspace)},
    ) as process:
        assert process.stdout is not None and process.stderr is not None
        ready: Queue[bytes] = Queue()
        Thread(target=_read_line, args=(process.stdout, ready), daemon=True).start()
        try:
            log = workspace / "logs" / "engine.log"
            try:
                line = ready.get(timeout=12)
            except Empty as error:
                details = (
                    log.read_text(encoding="utf-8") if log.exists() else str(error)
                )
                pytest.fail(f"Engine did not announce readiness. {details}")
            assert line, (
                log.read_text(encoding="utf-8") if log.exists() else process.poll()
            )
            handshake = json.loads(line)
            assert handshake["event"] == "ENGINE_READY"
            yield process, handshake, f"http://127.0.0.1:{handshake['port']}"
        finally:
            if process.poll() is None:
                if process.stdin is not None and not process.stdin.closed:
                    process.stdin.close()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


def _assert_exited(pid: int) -> None:
    if sys.platform != "win32":
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    kernel.WaitForSingleObject.restype = ctypes.c_ulong
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, 0, pid)
    if not handle:
        assert (
            ctypes.get_last_error() == 87
        )  # ERROR_INVALID_PARAMETER: PID no longer exists.
        return
    try:
        assert kernel.WaitForSingleObject(handle, 0) == 0
    finally:
        kernel.CloseHandle(handle)


def test_dynamic_loopback_port_authentication_handshake_and_eof(tmp_path: Path) -> None:
    workspace = tmp_path / "first"
    with (
        _engine(workspace, _NOISY_START) as (proc, ready, base_url),
        _engine(tmp_path / "second") as (
            other,
            second,
            _,
        ),
    ):
        assert (
            ready["port"] != second["port"]
            and ready["host"] == second["host"] == "127.0.0.1"
        )
        pid, other_pid = ready["pid"], second["pid"]
        assert isinstance(pid, int) and isinstance(other_pid, int) and pid != other_pid
        if sys.platform != "win32":
            assert pid == proc.pid and other_pid == other.pid
        token = str(ready["session_token"])
        assert token != second["session_token"] and len(token) >= 32
        headers = {"X-Session-Token": token}
        with httpx.Client(base_url=base_url, trust_env=False, timeout=2) as client:
            good = client.get(_HEALTH, headers=headers)
            assert good.status_code == 200 and good.json() == {"status": "ok"}
            assert (
                client.get(
                    _HEALTH, headers={**headers, "Host": "outside.example"}
                ).status_code
                == 403
            )
            assert (
                client.get(
                    _HEALTH, headers={**headers, "Host": "127.0.0.1:9"}
                ).status_code
                == 403
            )
            assert (
                client.get(
                    _HEALTH, headers={"X-Session-Token": "incorrect"}
                ).status_code
                == 401
            )
            assert client.get(_HEALTH).status_code == 401
            duplicated = [("X-Session-Token", token), ("X-Session-Token", token)]
            assert client.get(_HEALTH, headers=duplicated).status_code == 401
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(b"parent still alive\n")
        proc.stdin.flush()
        assert proc.poll() is None
        began = perf_counter()
        proc.stdin.close()
        assert proc.wait(timeout=2) == 0
        elapsed = perf_counter() - began
        assert elapsed < 2
        print(f"Engine exited {elapsed:.3f} s after stdin EOF")
        _assert_exited(pid)
        assert proc.stdout.read() == b""
        log = (workspace / "logs" / "engine.log").read_text(encoding="utf-8")
        assert "testing redirected Python stdout" in log
        assert "testing redirected native stdout" in log
        assert token not in log


def test_health_latency_with_all_four_worker_threads_busy(tmp_path: Path) -> None:
    with _engine(tmp_path, _LOADED_START) as (_, ready, base_url):
        headers = {"X-Session-Token": str(ready["session_token"])}

        def start_work() -> None:
            with httpx.Client(base_url=base_url, trust_env=False, timeout=3) as load:
                assert load.post("/test-load", headers=headers).status_code == 200

        with (
            httpx.Client(base_url=base_url, trust_env=False, timeout=2) as client,
            ThreadPoolExecutor(max_workers=4) as workers,
        ):
            assert client.get(_HEALTH, headers=headers).status_code == 200
            tasks = [workers.submit(start_work) for _ in range(4)]
            deadline = perf_counter() + 2
            while client.get("/test-load", headers=headers).json()["active"] < 4:
                assert perf_counter() < deadline
                sleep(0.005)
            timings = []
            for _ in range(12):
                began = perf_counter()
                assert client.get(_HEALTH, headers=headers).status_code == 200
                timings.append((perf_counter() - began) * 1000)
            assert client.get("/test-load", headers=headers).json()["active"] == 4
            for task in tasks:
                task.result(timeout=3)
        print(f"Health under four busy workers: maximum {max(timings):.2f} ms")
        assert max(timings) <= 50
