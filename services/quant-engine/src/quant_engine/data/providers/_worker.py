"""Line-based bridge to the separate adapter runtime."""

import json
import os
import signal
import subprocess
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import TextIO, cast

from quant_engine.data.base import ProviderError, Row, TransientProviderError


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
        self._process: subprocess.Popen[str] | None = None
        self._replies: Queue[str | None] = Queue()

    @staticmethod
    def _read_replies(stream: TextIO, replies: Queue[str | None]) -> None:
        try:
            for line in stream:
                replies.put(line)
        finally:
            replies.put(None)

    def _connect(self) -> subprocess.Popen[str]:
        if self._process is not None:
            return self._process
        if not self._python.is_file():
            raise ProviderError(
                "Install the standalone services/data-adapters environment first"
            )
        self._process = subprocess.Popen(
            [str(self._python), "-I", "-X", "utf8", "-u", str(self._script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={
                key: value
                for key, value in os.environ.items()
                if key.upper() != "TUSHARE_TOKEN"
            },
            encoding="utf-8",
            start_new_session=os.name != "nt",
        )
        assert self._process.stdout is not None
        self._replies = Queue()
        Thread(
            target=self._read_replies,
            args=(self._process.stdout, self._replies),
            daemon=True,
        ).start()
        return self._process

    def query(self, api: str, **params: str | int) -> list[Row]:
        process = self._connect()
        assert process.stdin is not None
        command = json.dumps({"provider": self._provider, "api": api, "params": params})
        try:
            process.stdin.write(command + "\n")
            process.stdin.flush()
            line = self._replies.get(timeout=90)
        except (OSError, Empty) as error:
            raise TransientProviderError(
                "Adapter worker unavailable", disconnected=True
            ) from error
        if line is None:
            raise TransientProviderError("Adapter worker exited", disconnected=True)
        reply = json.loads(line)
        kind = reply.get("kind")
        if kind == "limited":
            raise TransientProviderError(str(reply["error"]), limited=True)
        if kind == "disconnected":
            raise TransientProviderError(str(reply["error"]), disconnected=True)
        if kind == "permanent":
            raise ProviderError(str(reply["error"]))
        return cast(list[Row], reply["rows"])

    def close(self) -> None:
        if self._process is None:
            return
        process, self._process = self._process, None
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        if process.stdout is not None:
            process.stdout.close()

    def terminate(self) -> None:
        """Terminate an in-flight adapter without waiting for graceful shutdown."""
        process, self._process = self._process, None
        if process is None:
            return
        if os.name == "nt":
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
        else:
            try:
                getattr(os, "killpg")(process.pid, getattr(signal, "SIGTERM"))
            except (AttributeError, ProcessLookupError):
                pass
        try:
            process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
        if os.name != "nt":
            try:
                getattr(os, "killpg")(process.pid, getattr(signal, "SIGKILL"))
            except (AttributeError, ProcessLookupError):
                pass
        if process.poll() is None:
            process.kill()
            process.wait(timeout=0.5)
        if process.stdout is not None:
            process.stdout.close()
