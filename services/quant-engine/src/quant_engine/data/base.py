"""Data-provider contracts and per-request rate limiting."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite
from random import uniform
from threading import Event, Lock, local
from time import monotonic, sleep
from typing import Literal, TypeVar

Value = str | int | float | bool | None
Row = dict[str, Value]
Batch = dict[str, list[Row]]
T = TypeVar("T")
INDICES = ("000300.SH", "000852.SH", "000985.CSI")
CROSS_ASSET_ETFS: dict[str, tuple[str, str]] = {
    "518880.SH": ("华安黄金ETF", "商品/黄金"),
    "513500.SH": ("博时标普500ETF", "海外权益/美股"),
    "511010.SH": ("国泰5年国债ETF", "利率债/国债"),
    "510880.SH": ("华泰柏瑞红利ETF", "A股高股息/红利"),
    "513100.SH": ("国泰纳指100ETF", "海外权益/纳指"),
    "511260.SH": ("国泰10年国债ETF", "利率债/国债"),
}
DEFAULT_ETF_SYNC_CODES: tuple[str, ...] = (
    "518880.SH",
    "513500.SH",
    "511010.SH",
    "510880.SH",
    "513100.SH",
)


@dataclass(frozen=True)
class ProviderCapabilities:
    partitioning: Literal["by_stock", "by_date", "bulk_file"]
    max_concurrency: int
    max_rpm: int


@dataclass(frozen=True, order=True)
class Partition:
    scope: str
    key: str


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("End date must be on or after start date")

    @property
    def history_start(self) -> date:
        return date(self.start.year - 2, 1, 1)

    @property
    def calendar_end(self) -> date:
        return self.end + timedelta(days=21)

    @property
    def warmup_start(self) -> date:
        return self.start - timedelta(days=105)


class ProviderError(Exception):
    """A permanent provider rejection or an exhausted retry policy."""


class ProviderCancelled(ProviderError):
    """Raised when an in-flight provider request is interrupted by cancellation."""


class TransientProviderError(ProviderError):
    def __init__(
        self, message: str, *, limited: bool = False, disconnected: bool = False
    ):
        super().__init__(message)
        self.limited = limited
        self.disconnected = disconnected


class TokenBucket:
    """Refill one request at a time, without blocking another waiting thread."""

    def __init__(self, rpm: int, cancel_event: Event | None = None) -> None:
        self._rate = rpm / 60
        self._tokens = 1.0
        self._last = monotonic()
        self._consecutive_limits = 0
        self._lock = Lock()
        self._cancel_event = cancel_event

    def acquire(self) -> None:
        while True:
            cancel_event = self._cancel_event
            if cancel_event is not None and cancel_event.is_set():
                raise ProviderCancelled("Provider request cancelled")
            with self._lock:
                now = monotonic()
                self._tokens = min(1.0, self._tokens + (now - self._last) * self._rate)
                self._last = now
                if self._tokens >= 1:
                    self._tokens -= 1
                    return
                wait = (1.0 - self._tokens) / self._rate
            if cancel_event is not None:
                if cancel_event.wait(wait):
                    raise ProviderCancelled("Provider request cancelled")
            else:
                sleep(wait)

    def feedback(self, limited: bool) -> None:
        with self._lock:
            self._consecutive_limits = self._consecutive_limits + 1 if limited else 0
            if self._consecutive_limits == 3:
                self._rate /= 2
                self._consecutive_limits = 0


class BaseDataProvider(ABC):
    name: str
    capabilities: ProviderCapabilities

    def __init__(self) -> None:
        self._abort_event = Event()
        self._bucket = TokenBucket(self.capabilities.max_rpm, self._abort_event)
        self._thread = local()

    @property
    def retry_count(self) -> int:
        return int(getattr(self._thread, "retries", 0))

    @property
    def identity(self) -> str:
        return self.name

    def request(self, action: Callable[[], T]) -> T:
        for attempt in range(6):
            if self._abort_event.is_set():
                raise ProviderCancelled("Provider request cancelled")
            self._bucket.acquire()
            try:
                result = action()
            except TransientProviderError as error:
                self._bucket.feedback(error.limited)
                if self._abort_event.is_set():
                    raise ProviderCancelled("Provider request cancelled") from error
                if attempt == 5:
                    raise
                self._thread.retries = self.retry_count + 1
                if error.disconnected:
                    self.close()
                backoff = (2 * 2**attempt) * uniform(0.7, 1.3)
                if self._abort_event.wait(backoff):
                    raise ProviderCancelled("Provider request cancelled") from error
            except ProviderError:
                self._bucket.feedback(False)
                raise
            else:
                self._bucket.feedback(False)
                return result
        raise AssertionError("Invalid retry loop")

    @abstractmethod
    def calendar(self, window: DateRange) -> tuple[date, ...]: ...

    @abstractmethod
    def partitions(
        self, window: DateRange, calendar: tuple[date, ...]
    ) -> list[Partition]: ...

    @abstractmethod
    def fetch(self, partition: Partition, window: DateRange) -> Batch: ...

    def fetch_index_fallback(
        self, partition: Partition, window: DateRange
    ) -> Batch | None:
        """Optional fallback when a primary provider has incomplete index history."""
        return None

    def close(self) -> None:  # noqa: B027
        """Release provider resources. Reconnect lazily on the next request."""

    def abort(self) -> None:
        """Interrupt a running request where the provider supports it."""
        self._abort_event.set()
        self.close()


def as_date(value: Value) -> date | None:
    if value is None or value == "":
        return None
    return date.fromisoformat(str(value))


def date_text(value: Value) -> str | None:
    parsed = as_date(value)
    return parsed.isoformat() if parsed else None


def required_date(value: Value) -> date:
    parsed = as_date(value)
    if parsed is None:
        raise ValueError("Missing required source date")
    return parsed


def number(value: Value) -> float | None:
    if value is None or value == "":
        return None
    numeric = float(value)
    return numeric if isfinite(numeric) else None


def scaled(value: Value, multiplier: int) -> float | None:
    numeric = number(value)
    return None if numeric is None else numeric * multiplier
