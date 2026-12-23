"""Line-based bridge to the separate adapter runtime."""

import json
import math
import os
import signal
import subprocess
import sys
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import BinaryIO, cast

from quant_engine.data.base import ProviderError, Row, TransientProviderError

_MAX_REPLY_BYTES = 16 * 1024 * 1024
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    def _bind_windows_job(process: subprocess.Popen[bytes]) -> int | None:
        handle = getattr(process, "_handle", None)
        if not isinstance(handle, int) or isinstance(handle, bool):
            return None
        job = _kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        configured = _kernel32.SetInformationJobObject(
            job,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not configured or not _kernel32.AssignProcessToJobObject(job, handle):
            _kernel32.CloseHandle(job)
            return None
        return int(job)

    def _close_windows_job(job_handle: int | None) -> None:
        if job_handle is None:
            return
        try:
            _kernel32.CloseHandle(job_handle)
        except (OSError, ValueError):
            pass
else:

    def _bind_windows_job(process: subprocess.Popen[bytes]) -> int | None:
        return None

    def _close_windows_job(job_handle: int | None) -> None:
        return None


class _InvalidReply(ProviderError):
    pass


def _response(line: bytes, request_id: int) -> list[Row]:
    if len(line) > _MAX_REPLY_BYTES:
        raise _InvalidReply("Adapter response exceeds the byte limit")
    if not line.endswith(b"\n"):
        raise _InvalidReply("Incomplete adapter response")
    try:
        reply = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):
        raise _InvalidReply("Invalid adapter JSON") from None
    if (
        not isinstance(reply, dict)
        or type(reply.get("id")) is not int
        or reply.pop("id") != request_id
    ):
        raise _InvalidReply("Unexpected adapter response ID")
    if set(reply) == {"error", "kind"} and isinstance(reply["error"], str):
        kind = reply["kind"]
        if kind == "limited":
            raise TransientProviderError("Adapter rate limited", limited=True)
        if kind == "disconnected":
            raise TransientProviderError("Adapter disconnected", disconnected=True)
        if kind == "permanent":
            raise ProviderError("Adapter request failed")
    if set(reply) == {"rows"} and isinstance(reply["rows"], list):
        rows = reply["rows"]
        if all(
            isinstance(row, dict)
            and all(
                value is None
                or isinstance(value, (str, int))
                or isinstance(value, float)
                and math.isfinite(value)
                for value in row.values()
            )
            for row in rows
        ):
            return cast(list[Row], rows)
    raise _InvalidReply("Invalid adapter response structure")


def _read_reply(stream: BinaryIO, result: Queue[bytes]) -> None:
    try:
        result.put(stream.readline(_MAX_REPLY_BYTES + 1))
    except (OSError, ValueError):
        result.put(b"")


class AdapterWorker:
    def __init__(self, provider: str, python: Path | None = None) -> None:
        directory = Path(__file__).resolve().parents[5] / "data-adapters"
        default_python = directory / (
            ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
        )
        self._python = python or Path(
            os.environ.get("TIDESEEKER_ADAPTER_PYTHON", default_python)
        )
        self._script = directory / "worker.py"
        self._provider = provider
        self._request_id = 0
        self._process: subprocess.Popen[bytes] | None = None
        self._job_handle: int | None = None

    def _connect(self) -> subprocess.Popen[bytes]:
        if self._process is not None:
            return self._process
        if not self._python.is_file():
            raise ProviderError(
                "Install the standalone services/data-adapters environment first"
            )
        self._process = subprocess.Popen(
            [str(self._python), "-I", "-B", "-X", "utf8", "-u", str(self._script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={
                key: value
                for key, value in os.environ.items()
                if key.upper() != "TUSHARE_TOKEN"
            },
            start_new_session=os.name != "nt",
        )
        self._job_handle = _bind_windows_job(self._process)
        return self._process

    def query(self, api: str, **params: str | int) -> list[Row]:
        process = self._connect()
        assert process.stdin is not None and process.stdout is not None
        self._request_id += 1
        request_id = self._request_id
        command = json.dumps(
            {"id": request_id, "provider": self._provider, "api": api, "params": params}
        )
        try:
            process.stdin.write((command + "\n").encode("utf-8"))
            process.stdin.flush()
            replies: Queue[bytes] = Queue(maxsize=1)
            Thread(
                target=_read_reply, args=(process.stdout, replies), daemon=True
            ).start()
            line = replies.get(timeout=90)
        except (OSError, Empty) as error:
            self.terminate()
            raise TransientProviderError(
                "Adapter worker unavailable", disconnected=True
            ) from error
        if not line:
            self.terminate()
            raise TransientProviderError("Adapter worker exited", disconnected=True)
        try:
            return _response(line, request_id)
        except _InvalidReply:
            self.terminate()
            raise

    def close(self) -> None:
        if self._process is None:
            job_handle, self._job_handle = self._job_handle, None
            _close_windows_job(job_handle)
            return
        process, self._process = self._process, None
        job_handle, self._job_handle = self._job_handle, None
        try:
            try:
                if process.stdin is not None:
                    process.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            if process.stdout is not None:
                try:
                    process.stdout.close()
                except (OSError, ValueError):
                    pass
        finally:
            _close_windows_job(job_handle)

    def terminate(self) -> None:
        """Terminate an in-flight adapter without waiting for graceful shutdown."""
        process, self._process = self._process, None
        job_handle, self._job_handle = self._job_handle, None
        if process is None:
            _close_windows_job(job_handle)
            return
        try:
            if sys.platform == "win32":
                if process.poll() is None:
                    try:
                        subprocess.run(
                            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                            check=False,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=0.75,
                        )
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                _close_windows_job(job_handle)
                job_handle = None
            else:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except (AttributeError, ProcessLookupError):
                    pass
            try:
                process.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                pass
            if sys.platform != "win32":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except (AttributeError, ProcessLookupError):
                    pass
            if process.poll() is None:
                process.kill()
                process.wait(timeout=0.5)
            if process.stdin is not None:
                try:
                    process.stdin.close()
                except (OSError, ValueError):
                    pass
            if process.stdout is not None:
                try:
                    process.stdout.close()
                except (OSError, ValueError):
                    pass
        finally:
            _close_windows_job(job_handle)
