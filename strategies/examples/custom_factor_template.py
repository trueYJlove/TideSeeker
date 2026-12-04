"""Example custom factor using past valid sessions within each stock."""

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
