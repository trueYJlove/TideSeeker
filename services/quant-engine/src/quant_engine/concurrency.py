"""Coordination for readers and writers within one process."""

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Condition


class StorageRWLock:
    """A non-reentrant lock that gives waiting writers priority over new readers."""

    def __init__(self) -> None:
        self._condition = Condition()
        self._readers = 0
        self._waiting_writers = 0
        self._writing = False

    @contextmanager
    def read_lock(self) -> Iterator[None]:
        with self._condition:
            self._condition.wait_for(
                lambda: not self._writing and self._waiting_writers == 0
            )
            self._readers += 1

        try:
            yield
        finally:
            with self._condition:
                self._readers -= 1
                if self._readers == 0:
                    self._condition.notify_all()

    @contextmanager
    def write_lock(self) -> Iterator[None]:
        with self._condition:
            self._waiting_writers += 1
            try:
                self._condition.wait_for(
                    lambda: not self._writing and self._readers == 0
                )
                self._writing = True
            finally:
                self._waiting_writers -= 1
                if not self._writing:
                    self._condition.notify_all()

        try:
            yield
        finally:
            with self._condition:
                self._writing = False
                self._condition.notify_all()
