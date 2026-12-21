from pathlib import Path

import pytest

from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.schema import load_strategy

_TEMPLATE = (
    Path(__file__).resolve().parents[4] / "strategies/builtin/a_share_mf_core_v1.yaml"
)


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ('version: "1"', 'version: "1"\nversion: "2"', "Duplicate strategy key"),
        (
            'version: "1"',
            'version: "1"\nunused_field: true',
            "Extra inputs are not permitted",
        ),
        ("top_k: 10", 'top_k: "10"', "valid integer"),
        ("weight: 0.3333", "weight: 0.35", "sum to one"),
        (
            "BULL_LARGE: core_all_weather",
            "BULL_LARGE: missing_branch",
            "unknown sub-strategies",
        ),
        (
            "BULL_LARGE: core_all_weather",
            "MY_STATE: core_all_weather",
            "exactly the five",
        ),
        ("id: implied_circ_mv_20d", "id: unknown_factor", "Unknown factor"),
        (
            ", direction: asc, weight: 0.3333",
            ", weight: 0.3333",
            "explicit asc or desc",
        ),
        (
            "op: eq, value: false",
            'op: eq, value: "false"',
            "requires eq or ne and a boolean",
        ),
        (
            'version: "1"',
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


def test_v2_macro_builtin_strategies_load_and_validate() -> None:
    builtin_dir = Path(__file__).resolve().parents[4] / "strategies/builtin"
    registry = FactorRegistry()
    core_v2 = load_strategy(builtin_dir / "a_share_mf_core_v2.yaml", registry)
    all_a_v2 = load_strategy(builtin_dir / "a_share_mf_all_a_v2.yaml", registry)
    for config in (core_v2, all_a_v2):
        assert config.uses_macro_routes()
        assert config.macro_routes == {
            "MACRO_BULL": "bull_all_a",
            "MACRO_DEFENSIVE": "defensive_main",
        }
        bull_fields = {r.field for r in config.branch_filters("bull_all_a")}
        def_fields = {r.field for r in config.branch_filters("defensive_main")}
        assert "board" not in bull_fields
        assert "board" in def_fields
    assert [f.id for f in all_a_v2.sub_strategies["bull_all_a"].factors] == [
        "implied_circ_mv_20d",
        "turnover_20d",
        "ep_ttm",
        "ocf_to_eps",
    ]


def test_invalid_macro_routes_are_rejected(tmp_path: Path) -> None:
    builtin_dir = Path(__file__).resolve().parents[4] / "strategies/builtin"
    original = (builtin_dir / "a_share_mf_core_v2.yaml").read_text(encoding="utf-8")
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


def test_short_term_builtin_strategy_loads_and_validates(tmp_path: Path) -> None:
    builtin_dir = Path(__file__).resolve().parents[4] / "strategies/builtin"
    registry = FactorRegistry()
    st = load_strategy(builtin_dir / "a_share_st_momentum_v1.yaml", registry)
    assert st.uses_sentiment_routes()
    assert not st.uses_macro_routes()
    assert st.sentiment_routes == {
        "ST_BULL_ACTIVE": "bull_momentum",
        "ST_OSC_ACTIVE": "osc_pullback",
        "ST_BEAR_REBOUND": "bear_rebound",
        "ST_CASH_DEFENSE": "cash_defense",
    }
    assert st.sub_strategies["bull_momentum"].top_k == 3
    assert st.sub_strategies["bull_momentum"].sell_rank_buffer == 400
    assert st.sub_strategies["bull_momentum"].exit_mode == "rank"
    assert st.sub_strategies["bull_momentum"].max_holding_days is None
    assert len(st.sub_strategies["bull_momentum"].factors) == 7
    factor_ids = {f.id for f in st.sub_strategies["bull_momentum"].factors}
    assert {"log_price", "turnover_5d"}.issubset(factor_ids)
    assert st.sub_strategies["osc_pullback"].top_k == 2
    assert st.sub_strategies["osc_pullback"].max_position_weight == 0.5
    assert st.sub_strategies["bear_rebound"].top_k == 1
    assert st.sub_strategies["bear_rebound"].max_position_weight == 0.5
    assert st.sub_strategies["cash_defense"].top_k == 0

    original = (builtin_dir / "a_share_st_momentum_v1.yaml").read_text(encoding="utf-8")
    # Mutually exclusive macro_routes + sentiment_routes
    both = tmp_path / "both.yaml"
    both.write_text(
        original
        + "\nmacro_routes:\n  MACRO_BULL: bull_momentum\n"
        + "  MACRO_DEFENSIVE: cash_defense\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="mutually exclusive"):
        load_strategy(both, registry)

    # Missing sentiment route key
    missing = tmp_path / "missing_st.yaml"
    missing.write_text(
        original.replace("  ST_CASH_DEFENSE: cash_defense\n", ""), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="sentiment_routes must cover"):
        load_strategy(missing, registry)

    # Half-set trailing stop
    half_trail = tmp_path / "half_trail.yaml"
    half_trail.write_text(
        original.replace(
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
        original.replace("    exit_mode: rank\n", "    exit_mode: rules\n", 1),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="sell_rank_buffer cannot be combined"):
        load_strategy(mixed, registry)

    # Risk controls on cash-only branch
    cash_risk = tmp_path / "cash_risk.yaml"
    cash_risk.write_text(
        original.replace(
            "  cash_defense:\n    top_k: 0",
            "  cash_defense:\n    top_k: 0\n    max_holding_days: 5",
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="cash-only sub-strategy"):
        load_strategy(cash_risk, registry)


def test_st_20cm_main_theme_builtin_strategy_loads_and_validates() -> None:
    builtin_dir = Path(__file__).resolve().parents[4] / "strategies/builtin"
    registry = FactorRegistry()
    st = load_strategy(builtin_dir / "a_share_st_20cm_v1.yaml", registry)
    assert st.uses_sentiment_routes()
    bull = st.sub_strategies["bull_20cm_theme"]
    assert bull.top_k == 3
    assert bull.sell_rank_buffer == 400
    assert bull.exit_mode == "rank"
    assert len(bull.factors) == 6
    assert bull.universe_filters is not None
    filter_fields = {rule.field for rule in bull.universe_filters}
    assert {"board", "industry_amt_share_pct"}.issubset(filter_fields)
    assert len(st.sub_strategies["osc_all_a"].factors) == 7
    assert st.sub_strategies["cash_defense"].top_k == 0

