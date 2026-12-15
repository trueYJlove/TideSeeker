import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Event, Timer
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

import polars as pl
import pytest
from fastapi.testclient import TestClient
from polars.testing import assert_frame_equal

from quant_engine.config import initialize_workspace
from quant_engine.data import store as storage
from quant_engine.data.base import (
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCapabilities,
    ProviderError,
    TransientProviderError,
)
from quant_engine.data.etl import IncrementalETL, SyncCancelled
from quant_engine.data.generations import record_parent
from quant_engine.data.providers._rows import portable_row
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.providers.local_parquet import LocalParquetProvider
from quant_engine.data.sync_state import recover_sync, sync_writer
from quant_engine.db.sqlite import transaction
from quant_engine.local_api import create_app

_CALENDAR = (date(2025, 6, 2), date(2025, 6, 3), date(2025, 6, 4), date(2025, 6, 5))
_WINDOW = DateRange(_CALENDAR[1], _CALENDAR[-1])


class Source(BaseDataProvider):
    name = "sample"
    capabilities = ProviderCapabilities("by_date", 1, 120)

    def __init__(self, daily: pl.DataFrame, stocks: pl.DataFrame) -> None:
        super().__init__()
        self.calls: list[Partition] = []
        self.interrupt: str | None = None
        self.failed: str | None = None
        self._stock = portable_row(stocks.row(0, named=True))
        self._bars = {
            str(row["trade_date"]): row
            for row in (
                portable_row(data) for data in daily.head(2).iter_rows(named=True)
            )
        }

    def calendar(self, window: DateRange) -> tuple[date, ...]:
        return _CALENDAR

    def partitions(
        self, window: DateRange, calendar: tuple[date, ...]
    ) -> list[Partition]:
        return [
            Partition("0", "reference"),
            *(
                Partition("1", day.isoformat())
                for day in calendar
                if window.start <= day <= window.end
            ),
        ]

    def fetch(self, partition: Partition, window: DateRange) -> Batch:
        self.calls.append(partition)
        if partition.key == self.interrupt:
            raise RuntimeError("injected process interruption")
        if partition.key == self.failed:
            raise ProviderError("synthetic token at /example/private/input.parquet")
        if partition.key == "reference":
            return {
                "stock_basic": [self._stock],
                "financial_reports": [
                    {
                        "ts_code": "000001.SZ",
                        "report_period": "2024-12-31",
                        "ann_date": "2025-06-02",
                        "net_profit_cum": 100.0,
                    }
                ],
            }
        raw = self._bars.get(partition.key)
        # Like BaoStock, this PE/PIT sample has neither market-cap field.
        return {
            "daily_bars": [dict(raw, pe_ttm=20.0, total_mv=None, circ_mv=None)]
            if raw
            else []
        }


def test_baostock_resume_uses_dated_disclosures_and_preserves_market_checkpoints(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    sample = Source(daily_bars, stock_basic)

    class HistoricalBaoStock(BaoStockProvider):
        calendar = staticmethod(sample.calendar)
        partitions = staticmethod(sample.partitions)
        fetch = staticmethod(sample.fetch)

    disclosures = workspace / "exchange-disclosures.parquet"
    provider = HistoricalBaoStock(disclosures=disclosures)
    sample.interrupt = "2025-06-04"
    run_id = str(uuid4())
    etl = IncrementalETL(initialize_workspace(), batch_parts=1)
    with pytest.raises(RuntimeError, match="injected"):
        etl.sync(_WINDOW, provider, run_id=run_id)
    sample.calls.clear()
    sample.interrupt = None

    waiting = etl.sync(_WINDOW, provider, run_id=run_id)
    assert waiting.status == "PARTIAL"
    assert waiting.failures[0][0] == Partition("publish", "workspace")
    assert etl.store.read("daily_bars").is_empty()
    assert [part.key for part in sample.calls] == ["2025-06-04", "2025-06-05"]
    sample.calls.clear()
    pl.DataFrame(
        {
            "ts_code": ["000001.SZ"] * 3,
            "report_period": [date(2024, 12, 31)] * 3,
            "ann_date": [date(2025, 6, 2), date(2025, 6, 3), date(2025, 6, 6)],
            "net_profit_cum": [45.0, 50.0, 900.0],
            "equity_end": [200.0, 205.0, 900.0],
            "source_url": ["https://disc.static.szse.cn/example.pdf"] * 3,
        }
    ).write_parquet(disclosures)

    assert etl.sync(_WINDOW, provider, run_id=run_id).status == "DONE"
    assert not sample.calls
    reports = etl.store.read("financial_pit")
    assert reports["effective_date"].to_list() == list(_CALENDAR[1:3])
    assert reports["net_profit_ttm"].to_list() == [45.0, 50.0]
    assert reports["equity_end"].to_list() == [200.0, 205.0]
    assert etl.store.read("daily_bars")["total_mv"].to_list()[:2] == [900, 1000]
    assert etl.store.read("valuation_daily")["pe_ttm"].to_list() == [20, 20]


def test_resume_after_half_the_checkpoints_under_reader_lock(
    workspace: Path,
    tmp_path: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config, batch_parts=1, batch_rows=2)
    source = Source(daily_bars, stock_basic)
    source.interrupt = "2025-06-04"
    run_id = str(uuid4())
    with pytest.raises(RuntimeError, match="injected"):
        etl.sync(_WINDOW, source, run_id=run_id)

    with transaction(config.database_path) as db:
        assert db.execute(
            "SELECT count(*) FROM sync_checkpoints WHERE status='DONE'"
        ).fetchone() == (2,)
    assert etl.store.read("daily_bars").is_empty()

    source.interrupt = None
    source.calls.clear()
    entered = Event()
    apply_updates = etl.store.apply_updates

    def observe(*args: Any) -> None:
        entered.set()
        apply_updates(*args)

    monkeypatch.setattr(etl.store, "apply_updates", observe)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with etl.store.duckdb_views() as views:
            result = pool.submit(etl.sync, _WINDOW, source)
            assert entered.wait(10)
            assert views.execute("SELECT count(*) FROM daily_bars").fetchone() == (0,)
            assert not result.done()
        assert result.result(timeout=10).run_id == run_id
    assert [part.key for part in source.calls] == ["2025-06-04", "2025-06-05"]
    assert not (config.data_dir / ".staging" / f"run_{run_id}").exists()

    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(tmp_path / "uninterrupted"))
    baseline = IncrementalETL(initialize_workspace())
    assert baseline.sync(_WINDOW, Source(daily_bars, stock_basic)).status == "DONE"
    resumed = etl.store.read("daily_bars")
    assert_frame_equal(resumed, baseline.store.read("daily_bars"))
    assert resumed["is_suspended"].to_list() == [False, False, True]
    assert resumed["total_mv"].to_list()[:2] == [2000.0, 2000.0]
    assert etl.store.read("valuation_daily")["pe_ttm"].to_list() == [20, 20]
    regime = etl.store.read("market_regime_daily")
    assert regime["trade_date"].to_list() == resumed["trade_date"].to_list()
    assert regime["confirmed_regime"].null_count() == regime.height
    with transaction(config.database_path) as db:
        modes = db.execute(
            "SELECT pit_mode, mv_mode FROM data_sync_runs WHERE id=?", (run_id,)
        )
        assert modes.fetchone() == ("EXACT_ANN_DATE", "DERIVED_PE_TTM")


@pytest.mark.parametrize(
    "fault", ["second_file", "derived", "restart_before_switch", "restart_after_switch"]
)
def test_publication_fault_and_restart_preserve_market_generation(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    # A flat pre-generation workspace stays readable throughout its first publication.
    old_day = date(2024, 12, 31)
    calendar_file = config.data_dir / "reference/trade_calendar.parquet"
    calendar_file.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame({"trade_date": [old_day]}).write_parquet(
        calendar_file, metadata={"schema_version": "1"}
    )
    source = Source(daily_bars, stock_basic)
    run_id = str(uuid4())
    if fault.startswith("restart"):
        daily_bars.write_parquet(workspace / "input-bars.parquet")
        stock_basic.write_parquet(workspace / "input-stocks.parquet")
        child = """
import os
import sys
from pathlib import Path
import polars as pl
from test_etl import Source, _WINDOW
from quant_engine.config import initialize_workspace
from quant_engine.data import store
from quant_engine.data.etl import IncrementalETL
config = initialize_workspace()
replace = store.replace_staged_file
def stop_at_pointer(source, target):
    if target.name == 'CURRENT' and sys.argv[2] == 'restart_before_switch':
        os._exit(72)
    replace(source, target)
    if target.name == 'CURRENT':
        os._exit(73)
store.replace_staged_file = stop_at_pointer
source = Source(pl.read_parquet(config.root / 'input-bars.parquet'),
                pl.read_parquet(config.root / 'input-stocks.parquet'))
IncrementalETL(config).sync(_WINDOW, source, run_id=sys.argv[1])
"""
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(
            [str(Path(__file__).parent), env.get("PYTHONPATH", "")]
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", child, run_id, fault], env=env, timeout=40
        )
        assert result.returncode == (72 if fault == "restart_before_switch" else 73)
    else:
        calls = 0
        original = storage.replace_staged_file

        def fail_second(staged: Path, target: Path) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("publication fault")
            original(staged, target)

        def fail_derived(read: Any) -> None:
            assert read("daily_bars").height == 3
            raise ValueError("derived refresh failed")

        with monkeypatch.context() as patch:
            if fault == "second_file":
                patch.setattr(storage, "replace_staged_file", fail_second)
            else:
                patch.setattr("quant_engine.data.etl.build_market_regime", fail_derived)
            assert etl.sync(_WINDOW, source, run_id=run_id).status == "PARTIAL"
    reopened = IncrementalETL(config)

    def assert_view(new: bool) -> None:
        with reopened.store.read_snapshot() as read:
            dates = read("daily_bars")["trade_date"].to_list()
            assert dates == (list(_CALENDAR[1:]) if new else [])
            assert read("market_regime_daily")["trade_date"].to_list() == dates
            assert read("trade_calendar")["trade_date"].to_list() == [
                old_day,
                *(list(_CALENDAR) if new else []),
            ]
            assert read("stock_basic").height == int(new)

    assert_view(fault == "restart_after_switch")
    pointer = config.data_dir / "CURRENT"
    if fault.startswith("restart"):
        committed = pointer.read_bytes() if pointer.exists() else None
        with TestClient(
            create_app(8765, "test-sync", config),
            base_url="http://127.0.0.1:8765",
            headers={"X-Session-Token": "test-sync"},
        ) as client:
            run = client.get("/api/v1/data/sync-runs").json()["items"][0]
            assert run["id"] == run_id
            if fault == "restart_after_switch":
                assert run["status"] == "DONE"
                latest = client.get("/api/v1/data/coverage").json()["latest_sync"]
                assert latest["mv_mode"] == "DERIVED_PE_TTM"
                assert latest["pit_mode"] == "EXACT_ANN_DATE"
                assert not (config.data_dir / ".staging" / f"run_{run_id}").exists()
                assert pointer.read_bytes() == committed
            else:
                assert run["status"] == "PARTIAL"
                assert not pointer.exists()
    source.calls.clear()
    assert reopened.sync(_WINDOW, source, run_id=run_id).status == "DONE"
    assert not source.calls
    assert_view(True)
    if fault == "restart_after_switch":
        assert pointer.read_bytes() == committed  # not even an identical republish


def test_permanent_error_is_checkpointed_and_publication_waits(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    source = Source(daily_bars, stock_basic)
    source.failed = "2025-06-04"
    partial = etl.sync(_WINDOW, source)
    assert partial.status == "PARTIAL"
    assert partial.failures == ((Partition("1", "2025-06-04"), "SYNC_FETCH_FAILED"),)
    with transaction(config.database_path) as db:
        failure = db.execute(
            "SELECT status,error_message FROM sync_checkpoints WHERE status='FAILED'"
        )
        assert failure.fetchone() == ("FAILED", "SYNC_FETCH_FAILED")
    assert etl.store.read("daily_bars").is_empty()

    source.failed = None
    assert etl.sync(_WINDOW, source).run_id == partial.run_id
    assert etl.store.read("daily_bars").height == 3


def test_incremental_adjustment_factor_reversion_blocks_publication(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    etl = IncrementalETL(initialize_workspace())
    first_sync = etl.sync(
        DateRange(_CALENDAR[1], _CALENDAR[2]),
        Source(daily_bars.head(2), stock_basic),
    )
    assert first_sync.status == "DONE"
    prior_bars = etl.store.read("daily_bars")
    prior_stocks = etl.store.read("stock_basic")

    reversion = daily_bars.tail(1).with_columns(
        pl.lit(1.0).alias("adj_factor"),
        pl.lit(False).alias("is_suspended"),
        pl.lit(1000.0).alias("volume"),
        pl.lit(50_000.0).alias("amount"),
    )
    result = etl.sync(
        DateRange(_CALENDAR[-1], _CALENDAR[-1]),
        Source(reversion, stock_basic),
    )

    assert result.status == "PARTIAL"
    assert result.failures[0][0] == Partition("publish", "workspace")
    assert result.failures[0][1] == "SYNC_ADJUSTMENT_DISCONTINUITY"
    assert_frame_equal(etl.store.read("daily_bars"), prior_bars)
    assert_frame_equal(etl.store.read("stock_basic"), prior_stocks)


def test_local_parquet_provider_uses_separate_source_and_merges_incrementally(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    directory = workspace / "input"
    reference = directory / "reference"
    reference.mkdir(parents=True)
    pl.DataFrame({"trade_date": _CALENDAR}).write_parquet(
        reference / "trade_calendar.parquet"
    )
    stock_basic.write_parquet(reference / "stock_basic.parquet")
    bars = directory / "market" / "daily_bars" / "year=2025" / "part.parquet"
    bars.parent.mkdir(parents=True)
    daily_bars.head(2).write_parquet(bars)

    source = LocalParquetProvider(directory)
    etl = IncrementalETL(initialize_workspace())
    etl.sync(DateRange(_WINDOW.start, _WINDOW.start), source)
    etl.sync(DateRange(_CALENDAR[2], _WINDOW.end), source)
    assert etl.store.read("daily_bars")["is_suspended"].to_list() == [
        False,
        False,
        True,
    ]
    assert etl.store.read("stock_basic")["is_delisted"].to_list() == [False, True]
    assert_frame_equal(pl.read_parquet(bars), daily_bars.head(2))


@pytest.mark.parametrize(
    ("field", "value"),
    [("close", 120.0), ("open", 98.0), ("low", 0.0), ("high", float("inf"))],
)
def test_invalid_traded_ohlc_blocks_publication(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    field: str,
    value: float,
) -> None:
    etl = IncrementalETL(initialize_workspace())
    source = Source(daily_bars, stock_basic)
    bad_bar = source._bars["2025-06-03"]
    bad_bar[field] = str(value)
    result = etl.sync(_WINDOW, source)
    assert result.status == "PARTIAL"
    assert result.failures[0][0] == Partition("publish", "workspace")
    assert result.failures[0][1] == "SYNC_INVALID_PRICE"
    assert etl.store.read("daily_bars").is_empty()
    assert etl.store.read("stock_basic").is_empty()


@pytest.mark.parametrize("fault", ["calendar", "conflicting_revision"])
def test_bad_financial_input_preserves_generation(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame, fault: str
) -> None:
    etl = IncrementalETL(initialize_workspace())
    regular = etl.sync(_WINDOW, Source(daily_bars, stock_basic))
    assert regular.status == "DONE", regular.failures
    before = etl.store.read("financial_pit")

    class BadDisclosure(Source):
        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            batch = super().fetch(partition, window)
            if "financial_reports" in batch:
                record = batch["financial_reports"][0]
                if fault == "calendar":
                    record["ann_date"] = "2025-06-01"
                else:
                    record["net_profit_cum"] = 999.0
            return batch

    result = etl.sync(
        _WINDOW, BadDisclosure(daily_bars, stock_basic), run_id=str(uuid4())
    )
    assert result.status == "PARTIAL"
    assert result.failures[0][0] == Partition("publish", "workspace")
    expected = (
        "SYNC_CALENDAR_INCOMPLETE"
        if fault == "calendar"
        else "SYNC_DISCLOSURE_CONFLICT"
    )
    assert expected == result.failures[0][1]
    assert_frame_equal(etl.store.read("financial_pit"), before)


def test_invalid_units_block_all_publication(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    invalid = daily_bars.with_columns(pl.col("amount") / 1000)
    result = etl.sync(_WINDOW, Source(invalid, stock_basic))
    assert result.status == "PARTIAL"
    assert "SYNC_INVALID_UNITS" == result.failures[0][1]
    assert etl.store.read("stock_basic").is_empty()
    assert etl.store.read("daily_bars").is_empty()


@pytest.mark.parametrize("kind", ["ETF", "INDEX", "UNKNOWN"])
def test_local_import_rejects_non_stock_metadata(tmp_path: Path, kind: str) -> None:
    root = tmp_path / "input"
    relative = Path("reference/stock_basic.parquet")
    (root / relative.parent).mkdir(parents=True)
    table = pl.DataFrame(
        {
            "ts_code": ["000001.SZ"],
            "security_type": [kind],
            "name": ["synthetic"],
            "list_date": ["1991-01-02"],
        }
    )
    table.write_parquet(root / relative)
    provider = LocalParquetProvider(root)
    with pytest.raises(ProviderError, match="security type"):
        provider.fetch(provider._partition("stock_basic", relative), _WINDOW)


def test_local_import_rejects_conflicting_exchange(tmp_path: Path) -> None:
    relative = Path("reference/stock_basic.parquet")
    (tmp_path / relative.parent).mkdir()
    pl.DataFrame(
        {
            "ts_code": ["000001"],
            "exchange": ["SH"],
            "name": ["synthetic"],
            "list_date": ["1991-01-02"],
        }
    ).write_parquet(tmp_path / relative)
    provider = LocalParquetProvider(tmp_path)
    with pytest.raises(ProviderError, match="exchange"):
        provider.fetch(provider._partition("stock_basic", relative), _WINDOW)


def test_mixed_reference_keeps_historical_st_stock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = BaoStockProvider()

    def records(api: str, **params: str | int) -> list[dict[str, str]]:
        if api == "query_stock_industry":
            return []
        return [
            dict(
                code=code,
                type=kind,
                code_name="*ST 合成",
                ipoDate="1998-01-01",
                outDate="2020-01-01",
            )
            for code, kind in [
                ("sh.600001", "1"),
                ("sh.900901", "1"),
                ("sz.200002", "1"),
                ("sh.510300", "2"),
                ("sz.000002", "9"),
                ("sh.000300", "2"),
            ]
        ]

    monkeypatch.setattr(provider, "_query", records)
    result = provider._stocks()
    assert [row["ts_code"] for row in result] == ["600001.SH"]
    assert result[0]["is_delisted"] and result[0]["name"] == "*ST 合成"


def test_warmup_bad_ohlc_cannot_forward_fill_suspended_window_start(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    etl = IncrementalETL(initialize_workspace())

    class WarmupBadSource(Source):
        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            batch = super().fetch(partition, window)
            if partition.key == "2025-06-03":
                rows = list(batch["daily_bars"])
                warmup = dict(rows[0], trade_date="2025-06-02", close="999.0")
                suspended = dict(rows[0], volume="0", amount="0", is_suspended=True)
                batch["daily_bars"] = [warmup, suspended]
            return batch

    result = etl.sync(_WINDOW, WarmupBadSource(daily_bars, stock_basic))
    assert result.status == "PARTIAL"
    assert result.failures[0][0] == Partition("publish", "workspace")
    assert result.failures[0][1] == "SYNC_INVALID_PRICE"
    assert etl.store.read("daily_bars").is_empty()


def test_invalid_index_ohlc_blocks_publication(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
) -> None:
    etl = IncrementalETL(initialize_workspace())

    class BadIndexSource(Source):
        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            batch = super().fetch(partition, window)
            if partition.key == "reference":
                batch["index_daily"] = [
                    {
                        "index_code": "000300.SH",
                        "trade_date": "2025-06-03",
                        "open": 3500.0,
                        "high": 1000.0,
                        "low": 5000.0,
                        "close": 3500.0,
                        "pct_chg": 0.0,
                        "amount": 1_000_000_000.0,
                    }
                ]
            return batch

    result = etl.sync(_WINDOW, BadIndexSource(daily_bars, stock_basic))
    assert result.status == "PARTIAL"
    assert result.failures[0][0] == Partition("publish", "workspace")
    assert result.failures[0][1] == "SYNC_INVALID_PRICE"
    assert etl.store.read("index_daily").is_empty()


def test_direct_sync_cancel_event_wakes_retry_without_marking_failed(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    entered = Event()
    cancel_event = Event()
    timers: list[Timer] = []
    monkeypatch.setattr("quant_engine.data.base.uniform", lambda _low, _high: 1.3)

    class RetryingSource(Source):
        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            if partition.key == "2025-06-03":

                def fail_once() -> Batch:
                    entered.set()
                    timer = Timer(0.05, cancel_event.set)
                    timers.append(timer)
                    timer.start()
                    raise TransientProviderError("transient", limited=False)

                return self.request(fail_once)
            return super().fetch(partition, window)

    source = RetryingSource(daily_bars, stock_basic)
    try:
        with pytest.raises(SyncCancelled):
            etl.sync(_WINDOW, source, cancel_event=cancel_event)
    finally:
        for timer in timers:
            timer.cancel()

    assert entered.is_set()
    with transaction(config.database_path) as db:
        row = db.execute(
            """SELECT status, error_message FROM sync_checkpoints
            WHERE sync_scope='1' AND partition_key='2025-06-03'"""
        ).fetchone()
    assert row == ("PENDING", None)


def test_sync_failure_distinguishes_transient_rate_limit_and_disconnect() -> None:
    from quant_engine.data.sync_errors import public_sync_error, sync_failure

    limited = TransientProviderError("Adapter rate limited", limited=True)
    disconnected = TransientProviderError("Adapter disconnected", disconnected=True)
    generic = TransientProviderError("transient")

    assert sync_failure("fetch", limited) == "SYNC_RATE_LIMITED"
    assert sync_failure("fetch", disconnected) == "SYNC_DISCONNECTED"
    assert sync_failure("fetch", generic) == "SYNC_FETCH_FAILED"
    assert public_sync_error("SYNC_RATE_LIMITED") == "SYNC_RATE_LIMITED"
    assert public_sync_error("SYNC_DISCONNECTED") == "SYNC_DISCONNECTED"
    assert public_sync_error("raw secret path") == "SYNC_FAILED"


def test_impossible_report_date_cannot_replace_valid_publication(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    class FuturePeriod(Source):
        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            batch = super().fetch(partition, window)
            for row in batch.get("financial_reports", []):
                row["report_period"] = "2025-12-31"
                row["net_profit_cum"] = 900.0
            return batch

    config = initialize_workspace()
    etl = IncrementalETL(config)
    assert etl.sync(_WINDOW, Source(daily_bars, stock_basic)).status == "DONE"
    pointer = config.data_dir / "CURRENT"
    published = pointer.read_bytes()
    result = etl.sync(_WINDOW, FuturePeriod(daily_bars, stock_basic))
    assert result.status == "PARTIAL"
    assert result.failures[0][1] == "SYNC_DISCLOSURE_CONFLICT"
    assert pointer.read_bytes() == published
    assert etl.store.read("financial_pit")["net_profit_ttm"].to_list() == [100.0]


@pytest.mark.parametrize("before_switch", [True, False])
def test_sync_cancel_agrees_with_published_generation(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
    before_switch: bool,
) -> None:
    """Hold preparation or the irreversible switch while a real API cancel arrives."""
    config = initialize_workspace()
    source = Source(daily_bars, stock_basic)
    monkeypatch.setattr("quant_engine.api.routes.data._provider", lambda *_: source)
    entered, release = Event(), Event()
    replace = storage.replace_staged_file

    def pause() -> None:
        entered.set()
        assert release.wait(10)

    def preparing(candidate: Path, baseline: Path, root: Path) -> None:
        record_parent(candidate, baseline, root)
        if before_switch:
            pause()

    def committing(staged: Path, destination: Path) -> None:
        if not before_switch and destination.name == "CURRENT":
            pause()
        replace(staged, destination)

    monkeypatch.setattr(storage, "record_parent", preparing)
    monkeypatch.setattr(storage, "replace_staged_file", committing)
    with TestClient(
        create_app(8765, "sync-test", config),
        base_url="http://127.0.0.1:8765",
        headers={"X-Session-Token": "sync-test"},
    ) as client:
        job = client.post(
            "/api/v1/data/sync",
            json={"provider": "baostock", "start": "2025-06-03", "end": "2025-06-05"},
        ).json()["job"]
        url = f"/api/v1/jobs/{job['id']}"
        try:
            assert entered.wait(10)
            cancel = client.post(f"{url}/cancel")
        finally:
            release.set()
        deadline = monotonic() + 10
        while (status := client.get(url).json()["status"]) == "RUNNING":
            assert monotonic() < deadline
            sleep(0.01)
        run = client.get("/api/v1/data/sync-runs").json()["items"][0]
    etl = IncrementalETL(config)
    if before_switch:
        assert cancel.status_code == 200
        assert status == "CANCELLED"
        assert run["status"] == "PARTIAL"
        assert not (config.data_dir / "CURRENT").exists()
        source.calls.clear()
        assert etl.sync(_WINDOW, source, run_id=run["id"]).status == "DONE"
        assert not source.calls
    else:
        assert cancel.status_code == 409
        assert cancel.json()["error"]["details"]["reason"] == "SYNC_PUBLISHING"
        assert status == "SUCCEEDED"
        assert run["status"] == "DONE"
    assert etl.store.read("daily_bars").height == 3


@pytest.mark.parametrize("case", ["overlap", "legacy", "missing"])
def test_resume_discards_an_unproven_checkpoint_baseline(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame, case: str
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    original = Source(daily_bars, stock_basic)
    original.failed = "2025-06-05"
    first = etl.sync(_WINDOW, original)
    assert first.status == "PARTIAL"
    assert etl.store.read("daily_bars").is_empty()
    first_day = DateRange(_WINDOW.start, _WINDOW.start)
    updated = daily_bars.with_columns(
        close=pl.when(pl.col("trade_date") == first_day.start)
        .then(100.5)
        .otherwise(pl.col("close"))
    )
    manifest = config.data_dir / ".staging" / f"run_{first.run_id}" / "manifest.json"
    if case == "overlap":
        assert etl.sync(first_day, Source(updated, stock_basic)).status == "DONE"
        assert etl.store.read("daily_bars")["close"].to_list() == [100.5]
    elif case == "legacy":
        plan = json.loads(manifest.read_text())
        del plan["generation"]
        manifest.write_text(json.dumps(plan))
    else:
        manifest.unlink()

    resumed = Source(updated, stock_basic)
    result = etl.sync(_WINDOW, resumed)
    assert result.status == "DONE" and result.run_id == first.run_id
    assert [item.key for item in resumed.calls] == [
        "reference",
        "2025-06-03",
        "2025-06-04",
        "2025-06-05",
    ]
    assert etl.store.read("daily_bars")["close"].to_list() == [100.5, 50, 50]


def test_generation_change_during_download_never_publishes_stale_rows(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    etl = IncrementalETL(initialize_workspace())
    corrected = daily_bars.head(1).with_columns(close=100.5)

    class InterleavedSource(Source):
        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            if partition.key == "2025-06-05":
                etl.store.write("daily_bars", corrected, year=2025)
            return super().fetch(partition, window)

    attempt = etl.sync(_WINDOW, InterleavedSource(daily_bars, stock_basic))
    assert attempt.status == "PARTIAL"
    assert_frame_equal(etl.store.read("daily_bars"), corrected)
    fresh = Source(pl.concat([corrected, daily_bars.tail(2)]), stock_basic)
    assert etl.sync(_WINDOW, fresh, run_id=attempt.run_id).status == "DONE"
    assert len(fresh.calls) == 4
    assert etl.store.read("daily_bars")["close"][0] == 100.5


def test_active_writer_blocks_other_sync_and_startup_does_not_ack_early(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    config = initialize_workspace()
    with sync_writer(config.data_dir) as acquired:
        assert acquired
        idle = Source(daily_bars, stock_basic)
        with pytest.raises(RuntimeError, match="Another sync"):
            IncrementalETL(config).sync(_WINDOW, idle)
        assert not idle.calls

    run_id = str(uuid4())

    def after_publish(_: DateRange) -> None:
        recover_sync(config)
        with transaction(config.database_path) as db:
            assert db.execute(
                "SELECT status FROM data_sync_runs WHERE id=?", (run_id,)
            ).fetchone() == ("RUNNING",)
        raise RuntimeError("simulate an interrupted acknowledgement")

    etl = IncrementalETL(config, market_updated=after_publish)
    with pytest.raises(RuntimeError, match="acknowledgement"):
        etl.sync(_WINDOW, Source(daily_bars, stock_basic), run_id=run_id)
    # A non-ETL publication before restart must not erase the proof.
    etl.store.write("stock_basic", stock_basic)
    current = (config.data_dir / "CURRENT").read_bytes()
    retry = Source(daily_bars, stock_basic)
    assert IncrementalETL(config).sync(_WINDOW, retry, run_id=run_id).status == "DONE"
    assert not retry.calls
    assert current == (config.data_dir / "CURRENT").read_bytes()
    recover_sync(config)
    with transaction(config.database_path) as db:
        assert db.execute(
            "SELECT status,record_revision FROM data_sync_runs WHERE id=?", (run_id,)
        ).fetchone() == ("DONE", 1)
