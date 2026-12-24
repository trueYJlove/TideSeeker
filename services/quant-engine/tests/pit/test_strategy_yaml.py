from pathlib import Path

import pytest

from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.schema import load_strategy

_TEMPLATE = (
    Path(__file__).resolve().parents[4] / "strategies/builtin/a_share_mf_focus_v3.yaml"
)

_SENTIMENT_SAMPLE = """id: custom_sent_sample
version: "1"
universe_filters:
  - {field: is_suspended, op: eq, value: false}
  - {field: is_st, op: eq, value: false}
  - {field: is_one_word_limit_up, op: eq, value: false}
routes:
  BULL_LARGE: bull_20cm_theme
  BULL_SMALL: bull_20cm_theme
  OSC_LARGE: osc_all_a
  OSC_SMALL: osc_all_a
  BEAR_RISK_OFF: cash_defense
sentiment_routes:
  ST_BULL_ACTIVE: bull_20cm_theme
  ST_OSC_ACTIVE: osc_all_a
  ST_BEAR_REBOUND: osc_all_a
  ST_CASH_DEFENSE: cash_defense
sub_strategies:
  bull_20cm_theme:
    top_k: 3
    sell_rank_buffer: 40
    exit_mode: rank
    universe_filters:
      - {field: board, op: in, value: [CHINEXT, STAR]}
      - {field: industry_amt_share_pct, op: gte, value: 0.5}
    factors:
      - {id: implied_circ_mv_20d, direction: asc, weight: 0.5}
      - {id: ep_ttm, direction: desc, weight: 0.5}
  osc_all_a:
    top_k: 2
    sell_rank_buffer: 40
    exit_mode: rank
    factors:
      - {id: ep_ttm, direction: desc, weight: 1.0}
  cash_defense:
    top_k: 0
"""


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ('version: "3"', 'version: "3"\nversion: "4"', "Duplicate strategy key"),
        (
            'version: "3"',
            'version: "3"\nunused_field: true',
            "Extra inputs are not permitted",
        ),
        ("top_k: 5", 'top_k: "5"', "valid integer"),
        ("weight: 0.25", "weight: 0.35", "sum to one"),
        (
            "BULL_LARGE: bull_all_a",
            "BULL_LARGE: missing_branch",
            "unknown sub-strategies",
        ),
        (
            "BULL_LARGE: bull_all_a",
            "MY_STATE: bull_all_a",
            "exactly the five",
        ),
        ("id: implied_circ_mv_20d", "id: unknown_factor", "Unknown factor"),
        (
            "turnover_20d, direction: asc, weight: 0.25",
            "turnover_20d, weight: 0.25",
            "explicit asc or desc",
        ),
        (
            "op: eq, value: false",
            'op: eq, value: "false"',
            "requires eq or ne and a boolean",
        ),
        (
            'version: "3"',
            'version: !!python/name:builtins.str ""',
            "Invalid strategy YAML",
        ),
    ],
)
def test_invalid_yaml_is_rejected_before_routing(
    tmp_path: Path,
    before: str,
    after: str,
    expected: str,
) -> None:
    path = tmp_path / "invalid.yaml"
    original = _TEMPLATE.read_text(encoding="utf-8")
    assert before in original
    path.write_text(original.replace(before, after, 1), encoding="utf-8")
    with pytest.raises(ValueError, match=expected):
        load_strategy(path, FactorRegistry())


def test_three_flagship_builtins_exist_and_validate() -> None:
    builtin_dir = Path(__file__).resolve().parents[4] / "strategies/builtin"
    yaml_ids = sorted(p.stem for p in builtin_dir.glob("*.yaml"))
    assert yaml_ids == [
        "a_share_mf_focus_v3",
        "a_share_st_focus_v2",
        "cross_asset_etf_rp_v1",
    ]
    registry = FactorRegistry()
    mf = load_strategy(builtin_dir / "a_share_mf_focus_v3.yaml", registry)
    st = load_strategy(builtin_dir / "a_share_st_focus_v2.yaml", registry)
    etf = load_strategy(builtin_dir / "cross_asset_etf_rp_v1.yaml", registry)
    assert etf.is_etf_allocation()
    assert etf.etf_allocation is not None
    assert etf.etf_allocation.mode == "inverse_vol_rp"
    assert etf.etf_allocation.symbols == [
        "518880.SH",
        "513500.SH",
        "511010.SH",
        "510880.SH",
    ]
    assert etf.etf_allocation.vol_window_days == 60
    assert etf.etf_allocation.max_weight == 0.50
    assert etf.etf_allocation.rebalance_deadband == 0.05
    for config in (mf, st):
        assert config.uses_macro_routes()
        assert config.macro_routes == {
            "MACRO_BULL": "bull_all_a",
            "MACRO_DEFENSIVE": "defensive_main",
        }
        bull_fields = {r.field for r in config.branch_filters("bull_all_a")}
        def_fields = {r.field for r in config.branch_filters("defensive_main")}
        assert "board" not in bull_fields
        assert "board" in def_fields
        assert {
            "is_one_word_limit_up",
            "close",
            "list_days",
            "med_amount_20d",
            "pe_ttm",
        }.issubset(bull_fields)
    assert [f.id for f in mf.sub_strategies["bull_all_a"].factors] == [
        "implied_circ_mv_20d",
        "turnover_20d",
        "ep_ttm",
        "ocf_to_eps",
    ]
    assert [f.id for f in mf.sub_strategies["defensive_main"].factors] == [
        "vol_20d",
        "turnover_20d",
        "ep_ttm",
        "ocf_to_eps",
    ]
    assert mf.sub_strategies["bull_all_a"].top_k == 5
    assert mf.exposure_overlay is not None
    assert mf.exposure_overlay.mode == "vol_prop"
    assert mf.exposure_overlay.target_vol == 0.22
    assert mf.exposure_overlay.defensive_cap == 0.50
    assert st.sub_strategies["bull_all_a"].top_k == 3
    assert st.sub_strategies["defensive_main"].top_k == 2
    assert st.sub_strategies["defensive_main"].max_position_weight == 0.28
    assert st.exposure_overlay is not None
    assert st.exposure_overlay.mode == "vol_slot"
    assert st.exposure_overlay.target_vol == 0.22
    assert st.exposure_overlay.min_slots == 1
    assert st.exposure_overlay.reentry_cooldown_days == 10


def test_invalid_macro_routes_are_rejected(tmp_path: Path) -> None:
    original = _TEMPLATE.read_text(encoding="utf-8")
    missing = tmp_path / "missing_macro.yaml"
    missing.write_text(
        original.replace("  MACRO_DEFENSIVE: defensive_main\n", ""),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="MACRO_BULL and MACRO_DEFENSIVE"):
        load_strategy(missing, FactorRegistry())
    unknown = tmp_path / "unknown_macro.yaml"
    unknown.write_text(
        original.replace("MACRO_BULL: bull_all_a", "MACRO_BULL: nonexistent"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="macro_routes reference unknown"):
        load_strategy(unknown, FactorRegistry())


def test_sentiment_routes_and_rule_exit_validation(tmp_path: Path) -> None:
    registry = FactorRegistry()
    sample = tmp_path / "sent.yaml"
    sample.write_text(_SENTIMENT_SAMPLE, encoding="utf-8")
    st = load_strategy(sample, registry)
    assert st.uses_sentiment_routes()
    assert not st.uses_macro_routes()
    bull = st.sub_strategies["bull_20cm_theme"]
    assert bull.universe_filters is not None
    assert {"board", "industry_amt_share_pct"}.issubset(
        {rule.field for rule in bull.universe_filters}
    )

    # Mutually exclusive macro_routes + sentiment_routes
    both = tmp_path / "both.yaml"
    both.write_text(
        _SENTIMENT_SAMPLE
        + "\nmacro_routes:\n  MACRO_BULL: bull_20cm_theme\n"
        + "  MACRO_DEFENSIVE: cash_defense\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="mutually exclusive"):
        load_strategy(both, registry)

    # Missing sentiment route key
    missing = tmp_path / "missing_st.yaml"
    missing.write_text(
        _SENTIMENT_SAMPLE.replace("  ST_CASH_DEFENSE: cash_defense\n", ""),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="sentiment_routes must cover"):
        load_strategy(missing, registry)

    # Half-set trailing stop
    half_trail = tmp_path / "half_trail.yaml"
    half_trail.write_text(
        _SENTIMENT_SAMPLE.replace(
            "    exit_mode: rank\n",
            "    exit_mode: rank\n    trailing_stop_activate_pct: 0.10\n",
            1,
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="must be set together"):
        load_strategy(half_trail, registry)

    # sell_rank_buffer combined with exit_mode='rules'
    mixed = tmp_path / "mixed.yaml"
    mixed.write_text(
        _SENTIMENT_SAMPLE.replace("    exit_mode: rank\n", "    exit_mode: rules\n", 1),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="sell_rank_buffer cannot be combined"):
        load_strategy(mixed, registry)

    # Risk controls on cash-only branch
    cash_risk = tmp_path / "cash_risk.yaml"
    cash_risk.write_text(
        _SENTIMENT_SAMPLE.replace(
            "  cash_defense:\n    top_k: 0",
            "  cash_defense:\n    top_k: 0\n    max_holding_days: 5",
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="cash-only sub-strategy"):
        load_strategy(cash_risk, registry)


def test_max_industry_positions_validation(tmp_path: Path) -> None:
    builtin_dir = Path(__file__).resolve().parents[4] / "strategies/builtin"
    registry = FactorRegistry()
    raw = (builtin_dir / "a_share_st_focus_v2.yaml").read_text(encoding="utf-8")
    bad_cash = tmp_path / "bad_cash.yaml"
    bad_cash.write_text(
        raw.replace(
            "  defensive_main:\n    top_k: 2",
            "  cash_only:\n    top_k: 0\n    max_industry_positions: 1\n"
            "  defensive_main:\n    top_k: 2",
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="cash-only sub-strategy"):
        load_strategy(bad_cash, registry)
    bad_ind = tmp_path / "bad_ind.yaml"
    bad_ind.write_text(
        raw.replace("max_industry_positions: 1", "max_industry_positions: 0", 1),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="greater than or equal to 1"):
        load_strategy(bad_ind, registry)


def test_api_strategy_input_schemas_match_domain_models() -> None:
    from quant_engine.api.schemas import (
        StrategyBranchInput,
        StrategyConfigInput,
        StrategyExposureOverlayInput,
        StrategyFactorInput,
        StrategyUniverseFilterInput,
    )
    from quant_engine.strategy.schema import (
        ExposureOverlay,
        FactorWeight,
        StrategyConfig,
        SubStrategy,
        UniverseFilter,
    )

    pairs = (
        (StrategyUniverseFilterInput, UniverseFilter),
        (StrategyFactorInput, FactorWeight),
        (StrategyBranchInput, SubStrategy),
        (StrategyExposureOverlayInput, ExposureOverlay),
        (StrategyConfigInput, StrategyConfig),
    )
    for api_cls, domain_cls in pairs:
        assert list(api_cls.model_fields) == list(domain_cls.model_fields)
