from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Event
from typing import Any
from uuid import uuid4

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from quant_engine.config import initialize_workspace
from quant_engine.data.base import (
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCapabilities,
    ProviderError,
)
from quant_engine.data.etl import IncrementalETL
from quant_engine.data.providers._rows import portable_row
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.providers.local_parquet import LocalParquetProvider
from quant_engine.db.sqlite import transaction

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
            raise ProviderError("permanent source error")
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
        return {"daily_bars": [dict(raw, pe_ttm=20.0, total_mv=None)] if raw else []}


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
    assert partial.failures == (
        (Partition("1", "2025-06-04"), "permanent source error"),
    )
    with transaction(config.database_path) as db:
        failure = db.execute(
            "SELECT status,error_message FROM sync_checkpoints WHERE status='FAILED'"
        )
        assert failure.fetchone() == ("FAILED", "permanent source error")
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
    assert "000001.SZ" in result.failures[0][1]
    assert _CALENDAR[-1].isoformat() in result.failures[0][1]
    assert "continuity failed" in result.failures[0][1]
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
    assert "amount/volume" in result.failures[0][1]
    assert etl.store.read("stock_basic").is_empty()
    assert etl.store.read("daily_bars").is_empty()
