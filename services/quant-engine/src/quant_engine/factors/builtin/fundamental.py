"""Factors calculated from point-in-time financial data."""

import polars as pl

from quant_engine.factors.base import EPSILON, BaseFactor, FactorMeta


def factors() -> tuple[BaseFactor, ...]:
    profit, market_value, pe = (
        pl.col("net_profit_ttm"),
        pl.col("total_mv"),
        pl.col("pe_ttm"),
    )
    equity = (pl.col("equity_begin") + pl.col("equity_end")) / 2
    cumulative, prior = pl.col("net_profit_cum"), pl.col("net_profit_cum_ly")
    valid_value = (
        profit.is_finite().fill_null(False)
        & market_value.is_finite().fill_null(False)
        & (market_value > 0).fill_null(False)
    )
    earnings_yield = (
        pl.when(valid_value)
        .then(profit / market_value)
        .when(pe.is_finite() & (pe != 0))
        .then(1 / pe)
    )
    return (
        BaseFactor(FactorMeta("ep_ttm", 1, "desc", True), earnings_yield),
        BaseFactor(
            FactorMeta("roe_ttm", 1, "desc", True),
            pl.when(equity > 0).then(profit / equity),
        ),
        BaseFactor(
            FactorMeta("profit_yoy", 1, "desc", True),
            (cumulative - prior) / (prior.abs() + EPSILON),
        ),
        BaseFactor(
            FactorMeta("roe_ann", 1, "desc", True),
            pl.when(pl.col("roe_ann").is_finite())
            .then(pl.col("roe_ann"))
            .when(equity > 0)
            .then((profit / equity) * 100.0),
        ),
        BaseFactor(
            FactorMeta("ocf_to_bv", 1, "desc", True),
            pl.col("ocf_to_bv"),
        ),
        BaseFactor(
            FactorMeta("ocf_to_eps", 1, "desc", True),
            pl.when(
                pl.col("net_profit_cum").is_finite()
                & (pl.col("net_profit_cum") <= 0)
            )
            .then(None)
            .otherwise(pl.col("ocf_to_eps")),
        ),
    )
