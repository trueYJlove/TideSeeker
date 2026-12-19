"""Example custom factor using past valid sessions within each stock.

Rules & Usage (CLI only; the desktop workbench never executes Python plugins):
- Allowed imports: only ``import polars as pl``.
- Available market columns: ``adj_open``, ``adj_high``, ``adj_low``,
  ``adj_close``, ``open``, ``high``, ``low``, ``close``, ``pre_close``,
  ``adj_factor``, ``volume``, ``amount``, ``turnover_rate``, ``total_mv``,
  ``circ_mv``, ``up_limit``, ``down_limit``, ``is_suspended``, ``is_st``.
- Additional columns when ``requires_fundamental=True``: ``net_profit_ttm``,
  ``net_profit_cum``, ``net_profit_cum_ly``, ``equity_begin``, ``equity_end``,
  and ``pe_ttm`` (aligned backward by PIT ``effective_date``).
- Static AST guard blocks negative ``shift``/``diff``/``pct_change`` offsets,
  ``center=True``, ``reverse=True``, and backward ``fill_null`` strategies
  (both keyword and positional arguments).
- Runtime causality guard runs a 120/90-session truncation check; the factor
  must produce finite values within the first 90 sessions and unchanged outputs
  after truncation.
- Invoke via CLI with an explicit SHA-256 digest trust check::

    uv run quant-engine screen --strategy a_share_price_volume_v1 \\
        --date 2025-10-31 --plugin strategies/examples/custom_factor_template.py \\
        --trust-plugin-sha256 <sha256>
"""

import polars as pl

FACTOR = {
    "id": "custom_return_10d",
    "lookback_days": 11,
    "default_direction": "desc",
    "requires_fundamental": False,
}


def compute() -> pl.Expr:
    price = pl.col("adj_close")
    return (price / price.shift(10) - 1).over("ts_code")
