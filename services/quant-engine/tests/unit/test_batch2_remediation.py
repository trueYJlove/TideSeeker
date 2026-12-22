"""Regression tests for Batch 2 scorer, job/config safety, and pure-price strategy."""

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from quant_engine.config import initialize_workspace
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import initialize_database
from quant_engine.factors.registry import FactorRegistry
from quant_engine.factors.scorer import CrossSectionalScorer
from quant_engine.strategy.schema import FactorWeight, SubStrategy, load_strategy

_ROOT = Path(__file__).resolve().parents[4]
_DAY = date(2026, 6, 15)


def test_scorer_degrades_gracefully_when_one_factor_is_all_null_on_date() -> None:
    registry = FactorRegistry()
    strategy = SubStrategy(
        top_k=3,
        factors=[
            FactorWeight(id="rps_20d", weight=0.6),
            FactorWeight(id="ep_ttm", weight=0.25),
            FactorWeight(id="roe_ttm", weight=0.15),
        ],
    )
    frame = pl.DataFrame(
        {
            "trade_date": [_DAY] * 3,
            "ts_code": ["000001.SZ", "000002.SZ", "000003.SZ"],
            "raw_rps_20d": [0.15, 0.05, -0.02],
            "raw_ep_ttm": [0.08, 0.06, 0.04],
            "raw_roe_ttm": [None, None, None],
        },
        schema={
            "trade_date": pl.Date,
            "ts_code": pl.String,
            "raw_rps_20d": pl.Float64,
            "raw_ep_ttm": pl.Float64,
            "raw_roe_ttm": pl.Float64,
        },
    )

    ranked = CrossSectionalScorer(registry).score(frame, strategy)
    assert ranked["ts_code"].to_list() == ["000001.SZ", "000002.SZ", "000003.SZ"]
    assert ranked["pct_roe_ttm"].to_list() == pytest.approx([50.0, 50.0, 50.0])
    assert ranked["total_score"].to_list() == pytest.approx(
        [
            sum(value for key, value in row.items() if key.startswith("contrib_"))
            for row in ranked.iter_rows(named=True)
        ]
    )


def test_scorer_drops_date_when_all_factors_are_null() -> None:
    registry = FactorRegistry()
    strategy = SubStrategy(
        top_k=2,
        factors=[FactorWeight(id="rps_20d", weight=1.0)],
    )
    frame = pl.DataFrame(
        {
            "trade_date": [_DAY, _DAY],
            "ts_code": ["000001.SZ", "000002.SZ"],
            "raw_rps_20d": [None, None],
        },
        schema={
            "trade_date": pl.Date,
            "ts_code": pl.String,
            "raw_rps_20d": pl.Float64,
        },
    )
    ranked = CrossSectionalScorer(registry).score(frame, strategy)
    assert ranked.height == 0


def test_blank_tushare_token_normalizes_to_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setenv("TUSHARE_TOKEN", "   ")
    config = initialize_workspace()
    assert config.tushare_token is None


def test_update_job_only_active_does_not_overwrite_terminal_status(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "workspace.db"
    initialize_database(db_path)
    repo = WorkspaceRepository(db_path)
    repo.create_job("job-1", "SYNC", {"provider": "baostock"})
    repo.update_job("job-1", status="CANCELLED", stage="CANCELLED", message="Cancelled")
    repo.update_job(
        "job-1",
        progress_pct=88.0,
        stage="FETCHING",
        message="Late progress",
        only_active=True,
    )
    job = repo.get_job("job-1")
    assert job is not None
    assert job["status"] == "CANCELLED"
    assert job["stage"] == "CANCELLED"


def test_builtin_mf_focus_strategy_loads_with_expected_factors() -> None:
    registry = FactorRegistry()
    strategy_path = _ROOT / "strategies/builtin/a_share_mf_focus_v3.yaml"
    config = load_strategy(strategy_path, registry)
    assert config.id == "a_share_mf_focus_v3"
    expected_factors = {
        "bull_all_a": [
            ("implied_circ_mv_20d", False),
            ("turnover_20d", False),
            ("ep_ttm", True),
            ("ocf_to_eps", True),
        ],
        "defensive_main": [
            ("vol_20d", False),
            ("turnover_20d", False),
            ("ep_ttm", True),
            ("ocf_to_eps", True),
        ],
    }
    for name, branch in config.sub_strategies.items():
        assert [spec.id for spec in branch.factors] == [
            fid for fid, _ in expected_factors[name]
        ]
        assert branch.top_k == 5
        assert branch.sell_rank_buffer == 25
        assert branch.max_industry_positions == 1
        assert {
            spec.id: registry.metadata(spec.id).requires_fundamental
            for spec in branch.factors
        } == dict(expected_factors[name])
