"""Launch the standalone local engine and isolate its stdout handshake."""

import asyncio
import io
import logging
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock, Thread
from typing import TextIO

from quant_engine.config import workspace_dir


class _LogStream(io.TextIOBase):
    def __init__(self, logger: logging.Logger) -> None:
        self._logger = logger
        self._pending = ""
        self._lock = Lock()

    def writable(self) -> bool:
        return True

    def write(self, message: str) -> int:
        with self._lock:
            *complete, self._pending = (self._pending + message).split("\n")
            for line in complete:
                if line.strip():
                    self._logger.info("%s", line.rstrip("\r"))
        return len(message)

    def flush(self) -> None:
        with self._lock:
            if self._pending:
                self._logger.info("%s", self._pending)
                self._pending = ""


def _drain_native_stdout(descriptor: int) -> None:
    logger = logging.getLogger("engine.native_stdout")
    with os.fdopen(descriptor, encoding="utf-8", errors="replace") as source:
        for line in source:
            logger.info("%s", line.rstrip("\r\n"))


@contextmanager
def _isolate_stdout(log_file: Path) -> Iterator[TextIO]:
    stdout_fd = sys.stdout.fileno()
    sys.stdout.flush()
    with os.fdopen(
        os.dup(stdout_fd), "w", encoding="utf-8", newline="\n"
    ) as _handshake_stream:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            log_file, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        logging.basicConfig(
            level=logging.INFO,
            handlers=[handler],
            force=True,
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
        read_fd, write_fd = os.pipe()
        try:
            os.dup2(write_fd, stdout_fd, inheritable=False)
        except OSError:
            os.close(read_fd)
            raise
        finally:
            os.close(write_fd)
        drain = Thread(
            target=_drain_native_stdout,
            args=(read_fd,),
            daemon=True,
            name="engine-native-stdout",
        )
        drain.start()
        stdout_log = _LogStream(logging.getLogger("engine.stdout"))
        stderr_log = _LogStream(logging.getLogger("engine.stderr"))
        try:
            with redirect_stdout(stdout_log), redirect_stderr(stderr_log):
                yield _handshake_stream
        finally:
            stdout_log.flush()
            stderr_log.flush()
            # Release the pipe's last writer so native logs can drain on exit.
            with open(os.devnull, "w") as sink:
                os.dup2(sink.fileno(), stdout_fd, inheritable=False)
            drain.join(timeout=0.25)
            handler.flush()


def main() -> int:
    stdin_fd = sys.stdin.fileno() if sys.stdin is not None else None
    with _isolate_stdout(workspace_dir() / "logs" / "engine.log") as handshake:
        try:
            # Import third-party server code only once the handshake is protected.
            from quant_engine.config import initialize_workspace
            from quant_engine.db.sqlite import initialize_database
            from quant_engine.local_api import serve

            config = initialize_workspace()
            initialize_database(config.database_path)
            asyncio.run(serve(handshake, stdin_fd))
        except Exception:
            logging.getLogger(__name__).exception("Local engine stopped with an error")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
