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
