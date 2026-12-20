from pathlib import Path

import pytest

from quant_engine.factors.plugin import PluginValidationError
from quant_engine.factors.registry import FactorRegistry

_ROOT = Path(__file__).resolve().parents[4]


def _plugin(
    tmp_path: Path,
    expression: str,
    *,
    fundamental: bool = False,
    leading: str = "",
    sessions: int = 1,
) -> Path:
    path = tmp_path / "custom.py"
    path.write_text(
        f"""{leading}import polars as pl
FACTOR = {{"id": "custom_test", "lookback_days": {sessions},
          "default_direction": "desc", "requires_fundamental": {fundamental!r}}}
def compute() -> pl.Expr:
    return {expression}
""",
        encoding="utf-8",
    )
    return path


def test_causal_example_passes_truncation_and_duplicate_ids_are_refused() -> None:
    registry = FactorRegistry()
    example = _ROOT / "strategies/examples/custom_factor_template.py"
    introduced = registry.load_plugin(example)
    assert introduced.id == "custom_return_10d" and introduced.lookback_days == 11
    assert registry.metadata(introduced.id) == introduced
    with pytest.raises(PluginValidationError, match="already registered"):
        registry.load_plugin(example)


def test_pit_plugin_only_sees_visible_financials(tmp_path: Path) -> None:
    registry = FactorRegistry()
    path = _plugin(
        tmp_path, 'pl.col("net_profit_ttm") / pl.col("total_mv")', fundamental=True
    )
    assert registry.load_plugin(path).requires_fundamental


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        (
            'pl.col("adj_close").shift(-1).over("ts_code")',
            "nonnegative integer literal",
        ),
        ('pl.col("adj_close").rolling_mean(3, center=True)', "future observations"),
        ('pl.col("adj_close").fill_null(strategy="backward")', "forward, zero or one"),
        ('pl.col("adj_close").cum_max(reverse=True)', "future observations"),
    ],
)
def test_static_guard_blocks_future_windows(
    tmp_path: Path, expression: str, message: str
) -> None:
    registry = FactorRegistry()
    with pytest.raises(PluginValidationError, match=message):
        registry.load_plugin(_plugin(tmp_path, expression))
    assert len(registry.all_metadata()) == 29


def test_static_guard_rejects_unapproved_imports(tmp_path: Path) -> None:
    registry = FactorRegistry()
    with pytest.raises(PluginValidationError, match="unsupported top-level"):
        registry.load_plugin(
            _plugin(tmp_path, 'pl.col("adj_close")', leading="import math\n")
        )


@pytest.mark.parametrize(
    "expression",
    [
        'pl.col("adj_close") / pl.col("adj_close").mean()',
        'pl.col("adj_close").rolling_mean(3)',
    ],
)
def test_truncation_rejects_full_sample_or_cross_symbol_leakage(
    tmp_path: Path, expression: str
) -> None:
    registry = FactorRegistry()
    with pytest.raises(PluginValidationError, match="changed historical values"):
        registry.load_plugin(_plugin(tmp_path, expression))
    assert len(registry.all_metadata()) == 29


def test_truncation_detects_changed_null_masks_and_rejects_vacuous_checks(
    tmp_path: Path,
) -> None:
    registry = FactorRegistry()
    conditional = 'pl.when(pl.col("adj_close").last() > 30).then(pl.col("adj_close"))'
    with pytest.raises(PluginValidationError, match="changed historical validity"):
        registry.load_plugin(_plugin(tmp_path, conditional))
    no_prefix = 'pl.col("adj_close").rolling_mean(95).over("ts_code")'
    with pytest.raises(PluginValidationError, match="no finite values"):
        registry.load_plugin(_plugin(tmp_path, no_prefix, sessions=95))


def test_static_and_truncation_guards_block_bypass_patterns(tmp_path: Path) -> None:
    registry = FactorRegistry()
    with pytest.raises(PluginValidationError, match="forward, zero or one"):
        registry.load_plugin(
            _plugin(tmp_path, 'pl.col("adj_close").fill_null(None, "backward")')
        )
    with pytest.raises(PluginValidationError, match="changed historical values"):
        registry.load_plugin(
            _plugin(
                tmp_path,
                'pl.col("adj_close") / pl.col("adj_close").min().over("ts_code")',
            )
        )
