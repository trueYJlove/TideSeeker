from pathlib import Path

import pytest

from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.schema import load_strategy

_TEMPLATE = (
    Path(__file__).resolve().parents[4] / "strategies/builtin/a_share_regime_v1.yaml"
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
        ("top_k: 20", 'top_k: "20"', "valid integer"),
        ("weight: 0.30", "weight: 0.35", "sum to one"),
        (
            "BULL_LARGE: bull_large",
            "BULL_LARGE: missing_branch",
            "unknown sub-strategies",
        ),
        ("BULL_LARGE: bull_large", "MY_STATE: bull_large", "exactly the five"),
        ("id: trend_r2_slope_60d", "id: unknown_factor", "Unknown factor"),
        (", direction: desc, weight: 0.20", ", weight: 0.20", "explicit asc or desc"),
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
