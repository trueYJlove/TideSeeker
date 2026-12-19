"""Bounded in-process background jobs with cooperative cancellation."""

import logging
import sqlite3
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Event, RLock
from time import sleep
from typing import Callable, Mapping
from uuid import uuid4

from quant_engine.api.errors import ApiError
from quant_engine.concurrency import JobCancellation
from quant_engine.config import WorkspaceConfig
from quant_engine.data.store import ParquetStore
from quant_engine.data.sync_errors import DisclosureTimelineError
from quant_engine.db.repositories import (
    ArchivedStrategyError,
    JobStatus,
    JobType,
    WorkspaceRepository,
)

ProgressCallback = Callable[[float, str, str], None]
ProviderRegistrar = Callable[[object], None]
JobOperation = Callable[
    [Event, ProgressCallback, ProviderRegistrar], Mapping[str, object]
]
JobResultHandler = Callable[[Mapping[str, object]], Mapping[str, object]]
JobCancelHandler = Callable[[Mapping[str, object]], None]

_TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}
_BUSY_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4)


def _is_sqlite_busy(error: sqlite3.OperationalError) -> bool:
    code = getattr(error, "sqlite_errorcode", None)
    text = str(error).lower()
    return (
        code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
        or "locked" in text
        or "busy" in text
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(slots=True)
class _Control:
    job_id: str
    job_type: JobType
    operation: JobOperation
    cancel_event: JobCancellation = field(default_factory=JobCancellation)
    future: Future[None] | None = None
    provider: object | None = None
    on_success: JobResultHandler | None = None
    on_cancel: JobCancelHandler | None = None


class JobManager:
    def __init__(
        self,
        config: WorkspaceConfig,
        store: ParquetStore,
        repository: WorkspaceRepository,
    ) -> None:
        self._config = config
        self._store = store
        self._repository = repository
        self._sync_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="engine-sync"
        )
        self._backtest_executor = ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="engine-backtest"
        )
        self._controls: dict[str, _Control] = {}
        self._lock = RLock()
        self._shutdown = False

    def submit(
        self,
        job_type: JobType,
        params: Mapping[str, object],
        operation: JobOperation,
        *,
        on_success: JobResultHandler | None = None,
        on_cancel: JobCancelHandler | None = None,
    ) -> dict[str, object]:
        with self._lock:
            if self._shutdown:
                raise ApiError(409, "CONFLICT", "The engine is shutting down")
            if job_type == "SYNC" and self._repository.has_active_job("SYNC"):
                raise ApiError(409, "CONFLICT", "A data sync job is already active")
            job_id = str(uuid4())
            try:
                self._repository.create_job(job_id, job_type, params)
            except ArchivedStrategyError as error:
                raise ApiError(
                    409,
                    "CONFLICT",
                    "The strategy was archived",
                    {"reason": "STRATEGY_ARCHIVED"},
                ) from error
            control = _Control(
                job_id,
                job_type,
                operation,
                on_success=on_success,
                on_cancel=on_cancel,
            )
            self._controls[job_id] = control
            executor = (
                self._sync_executor if job_type == "SYNC" else self._backtest_executor
            )
            control.future = executor.submit(self._execute, control)
            return self._repository.get_job(job_id) or {}

    def _update_job_resilient(self, job_id: str, **updates: object) -> None:
        for attempt, delay in enumerate((*_BUSY_RETRY_DELAYS, None)):
            try:
                self._repository.update_job(job_id, **updates)  # type: ignore[arg-type]
                return
            except sqlite3.OperationalError as error:
                if not _is_sqlite_busy(error) or delay is None:
                    raise
                logging.getLogger("quant_engine.jobs").warning(
                    "Retrying SQLite job update %s after lock contention (attempt %d)",
                    job_id,
                    attempt + 1,
                )
                sleep(delay)

    def _execute(self, control: _Control) -> None:
        try:
            with self._lock:
                if control.cancel_event.is_set():
                    self._finish(control, "CANCELLED", message="Cancelled before start")
                    return
                self._update_job_resilient(
                    control.job_id,
                    status="RUNNING",
                    stage="RUNNING",
                    message="Job started",
                    started_at=_now(),
                    only_active=True,
                )
        except Exception:
            logging.getLogger("quant_engine.jobs").exception(
                "Failed to transition job %s to RUNNING", control.job_id
            )
            self._finish(
                control,
                "FAILED",
                message="Job failed",
                error_message="Job failed; see engine.log",
            )
            return

        def progress(percent: float, stage: str, message: str) -> None:
            if control.cancel_event.is_set():
                return
            bounded = min(100.0, max(0.0, float(percent)))
            try:
                self._repository.update_job(
                    control.job_id,
                    progress_pct=bounded,
                    stage=stage,
                    message=message,
                    only_active=True,
                )
            except sqlite3.OperationalError as error:
                if not _is_sqlite_busy(error):
                    raise
                logging.getLogger("quant_engine.jobs").warning(
                    "Skipping progress update for %s due to database lock",
                    control.job_id,
                )

        def register_provider(provider: object) -> None:
            with self._lock:
                control.provider = provider
                cancelled = control.cancel_event.is_set()
            if cancelled:
                self._abort_provider(provider)

        try:
            result = control.operation(
                control.cancel_event, progress, register_provider
            )
        except Exception as error:
            from quant_engine.backtest.run import NoBacktestData
            from quant_engine.data.etl import SyncCancelled
            from quant_engine.data.market_repair import RepairUnavailable

            if isinstance(error, SyncCancelled) or control.cancel_event.is_set():
                self._finish(control, "CANCELLED", message="Job cancelled")
                return
            if isinstance(error, RepairUnavailable):
                self._finish(
                    control,
                    "FAILED",
                    message="原同步记录或暂存行情已变化，未重新下载行情。",
                    error_message="SYNC_REPAIR_UNAVAILABLE",
                )
                return
            if isinstance(error, NoBacktestData):
                self._finish(
                    control,
                    "FAILED",
                    message="No daily bars in the backtest period",
                    error_message=error.public_message,
                )
                return
            if isinstance(error, DisclosureTimelineError):
                self._finish(
                    control,
                    "FAILED",
                    message="Invalid disclosure timeline",
                    error_message=error.public_message,
                )
                return
            logger = logging.getLogger("quant_engine.jobs")
            if control.job_type == "SYNC":
                logger.error(
                    "Sync job %s failed (%s)", control.job_id, type(error).__name__
                )
            else:
                logger.exception("Background job failed: %s", control.job_id)
            self._finish(
                control,
                "FAILED",
                message="Job failed",
                error_message="Job failed; see engine.log",
            )
            return
        with self._lock:
            if control.cancel_event.is_set():
                if control.on_cancel is not None:
                    try:
                        control.on_cancel(result)
                    except Exception:
                        logging.getLogger("quant_engine.jobs").exception(
                            "Failed to clean up cancelled job artifacts: %s",
                            control.job_id,
                        )
                self._finish(control, "CANCELLED", message="Job cancelled")
                return
            try:
                final_result = (
                    control.on_success(result)
                    if control.on_success is not None
                    else result
                )
            except Exception:
                logging.getLogger("quant_engine.jobs").exception(
                    "Background job completion failed: %s", control.job_id
                )
                self._finish(
                    control,
                    "FAILED",
                    message="Job failed",
                    error_message="Job failed; see engine.log",
                )
                return
            self._finish(
                control, "SUCCEEDED", message="Job completed", result=final_result
            )

    def _finish(
        self,
        control: _Control,
        status: JobStatus,
        *,
        message: str,
        result: Mapping[str, object] | None = None,
        error_message: str | None = None,
    ) -> None:
        with self._lock:
            try:
                self._update_job_resilient(
                    control.job_id,
                    status=status,
                    stage=status,
                    message=message,
                    result=result,
                    error_message=error_message,
                    finished_at=_now(),
                    progress_pct=100.0 if status == "SUCCEEDED" else None,
                    only_active=True,
                )
            except Exception:
                logging.getLogger("quant_engine.jobs").exception(
                    "Failed to persist terminal job state for %s (%s)",
                    control.job_id,
                    status,
                )
            finally:
                self._controls.pop(control.job_id, None)

    def get(self, job_id: str) -> dict[str, object] | None:
        return self._repository.get_job(job_id)

    def cancel(self, job_id: str) -> dict[str, object] | None:
        provider: object | None = None
        with self._lock:
            job = self._repository.get_job(job_id)
            if job is None:
                return None
            status = str(job["status"])
            if status in _TERMINAL:
                raise ApiError(409, "CONFLICT", "A completed job cannot be cancelled")
            control = self._controls.get(job_id)
            if control is None:
                raise ApiError(409, "CONFLICT", "The job is no longer active")
            if not control.cancel_event.request():
                raise ApiError(
                    409,
                    "CONFLICT",
                    "Market publication has begun; cancellation is too late",
                    {"reason": "SYNC_PUBLISHING"},
                )
            if status == "QUEUED" and control.future is not None:
                if control.future.cancel():
                    self._finish(control, "CANCELLED", message="Cancelled before start")
                    return self._repository.get_job(job_id)
            provider = control.provider
            self._repository.update_job(
                job_id,
                stage="CANCEL_REQUESTED",
                message="Cancellation requested",
                only_active=True,
            )
        if provider is not None:
            self._abort_provider(provider)
        return self._repository.get_job(job_id)

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
            controls = [
                control
                for control in self._controls.values()
                if control.cancel_event.request()
            ]
            for control in controls:
                if control.future is not None and control.future.cancel():
                    self._finish(control, "CANCELLED", message="Engine shutdown")
        for control in controls:
            if control.provider is not None:
                self._abort_provider(control.provider)
        self._sync_executor.shutdown(wait=False, cancel_futures=True)
        self._backtest_executor.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _abort_provider(provider: object) -> None:
        abort = getattr(provider, "abort", None)
        if callable(abort):
            try:
                abort()
            except Exception as error:
                logging.getLogger("quant_engine.jobs").error(
                    "Failed to abort a provider (%s)", type(error).__name__
                )
