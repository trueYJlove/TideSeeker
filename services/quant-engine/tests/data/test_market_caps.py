"""End-to-end market-cap precedence across overlapping synthetic provider runs."""

import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from uuid import uuid4

import polars as pl
import pytest
from fastapi.testclient import TestClient
from polars.testing import assert_frame_equal

from quant_engine.api.routes.data import _coverage
from quant_engine.api.sync_history import delete_sync_run
from quant_engine.config import initialize_workspace
from quant_engine.data import store
from quant_engine.data.base import (
    BaseDataProvider,
    Batch,
    DateRange,
    Partition,
    ProviderCapabilities,
    Row,
)
from quant_engine.data.etl import IncrementalETL
from quant_engine.data.providers._rows import portable_row
from quant_engine.db.sqlite import transaction
from quant_engine.local_api import create_app

_DAYS = tuple(date(2025, 6, day) for day in (2, 3, 4, 5))
_WINDOW = DateRange(_DAYS[1], _DAYS[-1])
_ONE = DateRange(_DAYS[1], _DAYS[1])
_REPORT: Row = {
    "ts_code": "000001.SZ",
    "report_period": "2024-12-31",
    "ann_date": "2025-06-02",
    "net_profit_cum": 100.0,
}


class Feed(BaseDataProvider):
    capabilities = ProviderCapabilities("by_date", 1, 120)

    def __init__(
        self,
        provider: str,
        stocks: pl.DataFrame,
        bars: pl.DataFrame,
        *,
        pit: bool = False,
    ) -> None:
        super().__init__()
        self.name = provider
        self.batch = {
            "stock_basic": [portable_row(r) for r in stocks.iter_rows(named=True)],
            "daily_bars": [portable_row(r) for r in bars.iter_rows(named=True)],
        }
        if pit:
            self.batch["financial_reports"] = [_REPORT]

    def calendar(self, window: DateRange) -> tuple[date, ...]:
        return _DAYS

    def partitions(
        self, window: DateRange, calendar: tuple[date, ...]
    ) -> list[Partition]:
        return [Partition("mock", "batch")]

    def fetch(self, partition: Partition, window: DateRange) -> Batch:
        return self.batch


def _weak(bars: pl.DataFrame, pe: float = 20.0) -> pl.DataFrame:
    return bars.with_columns(total_mv=None, circ_mv=None, pe_ttm=pl.lit(pe))


def _summary() -> str | None:
    config = initialize_workspace()
    info = _coverage(store.ParquetStore(config.data_dir), config.database_path)
    last = info["latest_sync"]
    assert isinstance(last, dict)
    mode: str | None = last["mv_mode"]
    return mode


@pytest.mark.parametrize("pit", [False, True])
def test_native_caps_survive_weaker_overlap_but_not_across_dates(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame, pit: bool
) -> None:
    etl = IncrementalETL(initialize_workspace())
    stocks, bars = stock_basic.head(1), daily_bars.head(2)
    native = Feed("tushare_pro", stocks, bars)
    assert etl.sync(_WINDOW, native).status == "DONE"
    assert _summary() == "NATIVE"
    fresh = _weak(bars).with_columns(open=pl.col("open") + 0.5, turnover_rate=3.0)
    result = etl.sync(_WINDOW, Feed("baostock", stocks, fresh, pit=pit))
    assert result.status == "DONE"
    updated = etl.store.read("daily_bars")
    assert updated["total_mv"].to_list() == [2e8, 2e8, None]
    assert updated["circ_mv"].to_list() == [1e8, 1e8, None]
    assert updated["open"].to_list()[:2] == [100.5, 50.5]
    assert updated["turnover_rate"].to_list()[:2] == [3.0, 3.0]
    assert updated["is_suspended"].to_list() == [False, False, True]
    assert _summary() == "RETAINED"
    assert etl.store.read("market_cap_sources")["total_source"].to_list() == [
        "NATIVE",
        "NATIVE",
    ]
    with transaction(initialize_workspace().database_path) as db:
        assert db.execute(
            "SELECT mv_mode FROM data_sync_runs WHERE id=?", (result.run_id,)
        ).fetchone() == (None,)


def test_prior_estimate_can_change_then_yields_to_native_field_by_field(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    etl = IncrementalETL(initialize_workspace())
    stocks, bars = stock_basic.head(1), daily_bars.head(2)
    assert (
        etl.sync(_WINDOW, Feed("baostock", stocks, _weak(bars), pit=True)).status
        == "DONE"
    )
    assert _summary() == "DERIVED_PE_TTM"
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [2000, 2000, None]
    assert (
        etl.sync(_ONE, Feed("baostock", stocks, _weak(bars.head(1), 25.0))).status
        == "DONE"
    )
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [2500, 2000, None]
    assert etl.sync(_ONE, Feed("tushare_pro", stocks, bars.head(1))).status == "DONE"
    corrected = bars.head(1).with_columns(total_mv=2.3e8, circ_mv=None)
    assert etl.sync(_ONE, Feed("tushare_pro", stocks, corrected)).status == "DONE"
    assert etl.store.read("daily_bars").select("total_mv", "circ_mv").rows() == [
        (2.3e8, 1e8),
        (2000, None),
        (None, None),
    ]
    assert _summary() == "MIXED"
    assert etl.store.read("market_cap_sources").select(
        "total_source", "circ_source"
    ).rows() == [("NATIVE", "NATIVE"), ("DERIVED_PE_TTM", None)]
    assert (
        etl.sync(_WINDOW, Feed("baostock", stocks, _weak(bars, 30.0))).status == "DONE"
    )
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [2.3e8, 3000, None]


def test_legacy_v7_unknown_is_not_promoted_and_close_correction_drops_stale_values(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    stocks, bars = stock_basic.head(1), daily_bars.head(2)
    etl.store.write("daily_bars", bars, year=2025)
    weak = Feed("baostock", stocks, _weak(bars), pit=True)
    assert etl.sync(_WINDOW, weak).status == "DONE"
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [2e8, 2e8, None]
    assert etl.store.read("market_cap_sources")["total_source"].to_list() == [
        "UNKNOWN",
        "UNKNOWN",
    ]
    assert _summary() == "RETAINED"
    corrected = _weak(bars.head(1)).with_columns(close=100.01)
    assert etl.sync(_ONE, Feed("baostock", stocks, corrected)).status == "DONE"
    current = etl.store.read("daily_bars").row(0, named=True)
    assert current["close"] == 100.01
    assert current["total_mv"] == 2000
    assert current["circ_mv"] is None
    with transaction(config.database_path) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (10,)


def test_suspension_and_other_symbols_never_inherit_a_traded_cap(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    etl = IncrementalETL(initialize_workspace())
    bars = daily_bars.head(2).with_columns(
        open=100.0,
        close=100.0,
        low=99.0,
        high=101.0,
        pre_close=100.0,
        amount=1e5,
        volume=1e3,
        adj_factor=1.0,
    )
    assert (
        etl.sync(_WINDOW, Feed("tushare_pro", stock_basic.head(1), bars)).status
        == "DONE"
    )
    paused = _weak(bars).with_columns(
        is_suspended=pl.col("trade_date") == _DAYS[2],
    )
    other = _weak(bars).with_columns(ts_code=pl.lit("000002.SZ"))
    feed = Feed("baostock", stock_basic, pl.concat([paused, other]))
    assert etl.sync(_WINDOW, feed).status == "DONE"
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [
        2e8,
        None,
        None,
        None,
        None,
        None,
    ]


def test_cap_marker_failure_keeps_previous_generation_and_retry_is_atomic(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    stocks, bars = stock_basic.head(1), daily_bars.head(2)
    assert (
        etl.sync(_WINDOW, Feed("baostock", stocks, _weak(bars), pit=True)).status
        == "DONE"
    )
    before = store.published_directory(config.data_dir)
    old = etl.store.read("daily_bars")
    replace = store.replace_staged_file

    def stop_marker(staged: Path, destination: Path) -> None:
        if "market_cap_sources" in destination.parts:
            raise OSError("simulate unavailable staging target")
        replace(staged, destination)

    with monkeypatch.context() as patch:
        patch.setattr(store, "replace_staged_file", stop_marker)
        result = etl.sync(_WINDOW, Feed("tushare_pro", stocks, bars))
    assert result.status == "PARTIAL"
    assert store.published_directory(config.data_dir) == before
    assert_frame_equal(etl.store.read("daily_bars"), old)
    assert _summary() == "DERIVED_PE_TTM"
    assert (
        etl.sync(
            _WINDOW, Feed("tushare_pro", stocks, bars), run_id=result.run_id
        ).status
        == "DONE"
    )
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [2e8, 2e8, None]
    assert _summary() == "NATIVE"


def test_run_removal_and_unrelated_publications_leave_provenance_intact(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    stocks, bars = stock_basic.head(1), daily_bars.head(2)
    created = etl.sync(_WINDOW, Feed("tushare_pro", stocks, bars))
    overlap = etl.sync(_ONE, Feed("baostock", stocks, _weak(bars.head(1))))
    for run in (created, overlap):
        assert run.status == "DONE"
        with transaction(config.database_path) as db:
            revision = db.execute(
                "SELECT record_revision FROM data_sync_runs WHERE id=?", (run.run_id,)
            ).fetchone()[0]
        assert delete_sync_run(config, run.run_id, revision).deleted
    assert _summary() == "RETAINED"
    before = etl.store.read("market_cap_sources")
    assert before.height == 2
    etl.store.write("stock_basic", stocks)
    assert_frame_equal(etl.store.read("market_cap_sources"), before)
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [2e8, 2e8, None]
    # A direct yearly replacement cannot inherit provenance for its new rows.
    etl.store.write("daily_bars", bars, year=2025)
    assert etl.store.read("market_cap_sources").is_empty()


def test_unclassified_local_input_never_displaces_native_or_invents_a_suspension_cap(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    etl = IncrementalETL(initialize_workspace())
    stocks = stock_basic.head(1)
    unverified = daily_bars.with_columns(total_mv=1234.0)
    assert etl.sync(_WINDOW, Feed("local_parquet", stocks, unverified)).status == "DONE"
    assert _summary() == "UNKNOWN"
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [1234, 1234, None]
    assert (
        etl.sync(_ONE, Feed("tushare_pro", stocks, daily_bars.head(1))).status == "DONE"
    )
    assert (
        etl.sync(_ONE, Feed("local_parquet", stocks, unverified.head(1))).status
        == "DONE"
    )
    assert _summary() == "RETAINED"
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [2e8, 1234, None]
    assert etl.store.read("market_cap_sources")["total_source"].to_list() == [
        "NATIVE",
        "UNKNOWN",
    ]


def test_explicit_suspension_caps_are_same_day_only(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    etl = IncrementalETL(initialize_workspace())
    stocks = stock_basic.head(1)
    # An older engine copied prior caps into suspension placeholders.
    etl.store.write("daily_bars", daily_bars, year=2025)
    assert (
        etl.sync(_WINDOW, Feed("baostock", stocks, _weak(daily_bars))).status == "DONE"
    )
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [2e8, 2e8, None]
    explicit = daily_bars.with_columns(
        total_mv=pl.when(pl.col("is_suspended")).then(1.8e8).otherwise(2e8)
    )
    assert etl.sync(_WINDOW, Feed("tushare_pro", stocks, explicit)).status == "DONE"
    assert (
        etl.sync(_WINDOW, Feed("baostock", stocks, _weak(daily_bars))).status == "DONE"
    )
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [2e8, 2e8, 1.8e8]


def test_missing_or_not_yet_effective_reports_do_not_count_as_estimates(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    stocks, bars = stock_basic.head(1), daily_bars.head(2)
    invalid = _weak(bars).with_columns(total_mv=0.0, circ_mv=-1.0)
    assert etl.sync(_WINDOW, Feed("baostock", stocks, invalid)).status == "DONE"
    assert _summary() is None
    assert etl.store.read("daily_bars")["total_mv"].null_count() == 3
    warnings = _coverage(etl.store, config.database_path)["warnings"]
    assert isinstance(warnings, list)
    assert "MARKET_CAP_UNAVAILABLE" in {w["code"] for w in warnings}
    later = Feed("baostock", stocks, _weak(bars))
    later.batch["financial_reports"] = [dict(_REPORT, ann_date="2025-06-03")]
    assert etl.sync(_WINDOW, later).status == "DONE"
    assert _summary() == "DERIVED_PE_TTM"
    assert etl.store.read("daily_bars")["total_mv"].to_list() == [None, 2000, None]
    corrected = _weak(bars).with_columns(close=pl.col("close") + 0.01, pe_ttm=None)
    assert etl.sync(_WINDOW, Feed("baostock", stocks, corrected)).status == "DONE"
    assert etl.store.read("daily_bars")["total_mv"].null_count() == 3
    assert etl.store.read("market_cap_sources").is_empty()
    assert _summary() is None


@pytest.mark.parametrize(("total", "circ"), [(9e7, None), (None, 2.1e8)])
def test_partial_native_correction_does_not_create_impossible_pair(
    workspace: Path,
    daily_bars: pl.DataFrame,
    stock_basic: pl.DataFrame,
    total: float | None,
    circ: float | None,
) -> None:
    etl = IncrementalETL(initialize_workspace())
    stocks, bars = stock_basic.head(1), daily_bars.head(1)
    assert etl.sync(_ONE, Feed("tushare_pro", stocks, bars)).status == "DONE"
    updated = bars.with_columns(total_mv=total, circ_mv=circ)
    assert etl.sync(_ONE, Feed("tushare_pro", stocks, updated)).status == "DONE"
    assert etl.store.read("daily_bars").select("total_mv", "circ_mv").row(0) == (
        total,
        circ,
    )
    assert _summary() == "NATIVE"


def test_local_file_cannot_introduce_conflicting_float_cap(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    from quant_engine.data.providers.local_parquet import LocalParquetProvider

    etl = IncrementalETL(initialize_workspace())
    bars, stocks = daily_bars.head(1), stock_basic.head(1)
    original = Feed("tushare_pro", stocks, bars.with_columns(circ_mv=None))
    assert etl.sync(_ONE, original).status == "DONE"
    drop = workspace / "import"
    for relative, frame in [
        ("reference/stock_basic.parquet", stocks),
        ("reference/trade_calendar.parquet", bars.select("trade_date")),
        (
            "market/daily_bars/year=2025/part.parquet",
            bars.with_columns(total_mv=3e8, circ_mv=2.2e8),
        ),
    ]:
        path = drop / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(path)

    assert etl.sync(_ONE, LocalParquetProvider(drop)).status == "DONE"
    assert etl.store.read("daily_bars").select("total_mv", "circ_mv").row(0) == (
        2e8,
        None,
    )
    assert etl.store.read("market_cap_sources").select(
        "total_source", "circ_source"
    ).row(0) == ("NATIVE", None)
    assert _summary() == "RETAINED"


@pytest.mark.parametrize("retained", [False, True])
def test_native_float_outweighs_incompatible_estimate(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame, retained: bool
) -> None:
    etl = IncrementalETL(initialize_workspace())
    bars, stocks = daily_bars.head(1), stock_basic.head(1)
    fresh = _weak(bars)
    if retained:
        native = Feed(
            "tushare_pro", stocks, bars.with_columns(total_mv=None, circ_mv=2200.0)
        )
        assert etl.sync(_ONE, native).status == "DONE"
    else:
        fresh = fresh.with_columns(circ_mv=2200.0)
    assert etl.sync(_ONE, Feed("sample", stocks, fresh, pit=True)).status == "DONE"
    assert etl.store.read("daily_bars").select("total_mv", "circ_mv").row(0) == (
        None,
        2200.0,
    )
    assert etl.store.read("market_cap_sources").select(
        "total_source", "circ_source"
    ).row(0) == (None, "NATIVE")
    assert _summary() == ("RETAINED" if retained else "NATIVE")


def test_pe_correction_matches_clean_input_and_does_not_touch_other_days(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    from quant_engine.factors.registry import FactorRegistry

    etl = IncrementalETL(initialize_workspace())
    stocks, bars = stock_basic.head(1), _weak(daily_bars.head(2))
    assert etl.sync(_WINDOW, Feed("baostock", stocks, bars)).status == "DONE"
    unchanged = bars.head(1).with_columns(pe_ttm=None)
    assert etl.sync(_ONE, Feed("baostock", stocks, unchanged)).status == "DONE"
    assert etl.store.read("valuation_daily")["pe_ttm"].to_list() == [20.0, 20.0]
    corrected = unchanged.with_columns(close=101.0)
    assert etl.sync(_ONE, Feed("baostock", stocks, corrected)).status == "DONE"
    valuation = etl.store.read("valuation_daily")
    assert valuation.select("trade_date", "pe_ttm").rows() == [(_DAYS[2], 20.0)]
    factors = FactorRegistry().compute(
        etl.store.read("daily_bars").head(1),
        ["ep_ttm"],
        financial=etl.store.read("financial_pit"),
        valuation=valuation,
    )
    assert factors["raw_ep_ttm"].to_list() == [None]
    fresh = corrected.with_columns(pe_ttm=25.0)
    assert etl.sync(_ONE, Feed("baostock", stocks, fresh)).status == "DONE"
    assert etl.store.read("valuation_daily")["pe_ttm"].to_list() == [25.0, 20.0]


def test_pe_is_not_carried_over_when_only_suspension_changes(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    etl = IncrementalETL(initialize_workspace())
    stocks = stock_basic.head(1)
    flat = _weak(daily_bars.head(2)).with_columns(
        open=100.0,
        close=100.0,
        low=99.0,
        high=101.0,
        pre_close=100.0,
        adj_factor=1.0,
        volume=1000.0,
        amount=100000.0,
    )
    assert etl.sync(_WINDOW, Feed("baostock", stocks, flat)).status == "DONE"
    paused = flat.with_columns(is_suspended=pl.col("trade_date") == _DAYS[2])
    assert etl.sync(_WINDOW, Feed("baostock", stocks, paused)).status == "DONE"
    assert etl.store.read("valuation_daily")["trade_date"].to_list() == [_DAYS[1]]


def test_recovered_publication_cannot_roll_back_a_later_cap_correction(
    workspace: Path, daily_bars: pl.DataFrame, stock_basic: pl.DataFrame
) -> None:
    config = initialize_workspace()
    stocks, bars = stock_basic.head(1), daily_bars.head(1)
    stocks.write_parquet(workspace / "stocks.parquet")
    bars.write_parquet(workspace / "bars.parquet")
    run_id = str(uuid4())
    child = """
import os, sys
import polars as pl
from test_market_caps import Feed, _ONE
from quant_engine.config import initialize_workspace
from quant_engine.data.etl import IncrementalETL

cfg = initialize_workspace()
feed = Feed("tushare_pro", pl.read_parquet(cfg.root / "stocks.parquet"),
            pl.read_parquet(cfg.root / "bars.parquet"))
IncrementalETL(cfg, market_updated=lambda _: os._exit(27)).sync(
    _ONE, feed, run_id=sys.argv[1])
"""
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).parent), env.get("PYTHONPATH", "")]
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", child, run_id], env=env, timeout=40
    )
    assert result.returncode == 27
    etl = IncrementalETL(config)
    assert etl.store.read("daily_bars")["total_mv"][0] == 2e8
    with transaction(config.database_path) as db:
        assert db.execute("SELECT status FROM data_sync_runs").fetchone() == (
            "RUNNING",
        )
    with TestClient(
        create_app(8765, "test-sync", config),
        base_url="http://127.0.0.1:8765",
        headers={"X-Session-Token": "test-sync"},
    ) as client:
        run = client.get("/api/v1/data/sync-runs").json()["items"][0]
        assert run["id"] == run_id and run["status"] == "DONE"
        assert run["checkpoints"]["done"] == run["checkpoints"]["total"] == 1
        assert _summary() == "NATIVE"

    corrected = bars.with_columns(total_mv=2.3e8)
    assert etl.sync(_WINDOW, Feed("tushare_pro", stocks, corrected)).status == "DONE"
    pointer = (config.data_dir / "CURRENT").read_bytes()
    assert (
        etl.sync(_ONE, Feed("tushare_pro", stocks, bars), run_id=run_id).status
        == "DONE"
    )
    assert (config.data_dir / "CURRENT").read_bytes() == pointer
    fresh = etl.sync(_ONE, Feed("tushare_pro", stocks, corrected))
    assert fresh.run_id != run_id and fresh.status == "DONE"
    assert etl.store.read("daily_bars")["total_mv"][0] == 2.3e8
