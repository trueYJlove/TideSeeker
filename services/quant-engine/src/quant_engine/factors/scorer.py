"""Date-local factor winsorization, percentile scoring and attribution."""

from collections.abc import Sequence

import polars as pl

from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.schema import SubStrategy, UniverseFilter, resolve_direction

_MAD_SCALE = 1.4826
_MAX_MISSING = 0.40
_DATE = "trade_date"


class CrossSectionalScorer:
    def __init__(self, registry: FactorRegistry) -> None:
        self._registry = registry

    def score(
        self,
        daily: pl.DataFrame,
        strategy: SubStrategy,
        filters: Sequence[UniverseFilter] = (),
    ) -> pl.DataFrame:
        """Rank the eligible cross-section with raw values and contributions."""
        if strategy.top_k == 0:
            return daily.clear().with_columns(
                pl.lit(None, dtype=pl.Float64).alias("total_score"),
                pl.lit(None, dtype=pl.Int32).alias("rank_no"),
            )
        scored = daily.filter(*(rule.expression() for rule in filters))
        factors = strategy.factors
        raw = [self._registry.metadata(spec.id).raw_column for spec in factors]
        medians = [f"_median_{spec.id}" for spec in factors]
        values = [f"_value_{spec.id}" for spec in factors]

        scored = (
            scored.with_columns(
                pl.when(pl.col(name).is_finite()).then(pl.col(name)).alias(name)
                for name in raw
            )
            .filter(
                pl.sum_horizontal(pl.col(name).is_null().cast(pl.Int32) for name in raw)
                <= len(raw) * _MAX_MISSING
            )
            .with_columns(
                pl.col(name).median().over(_DATE).alias(median)
                for name, median in zip(raw, medians, strict=True)
            )
        )
        estimates = []
        for name, median, value in zip(raw, medians, values, strict=True):
            center = pl.col(median)
            width = (pl.col(name) - center).abs().median().over(_DATE) * (
                3 * _MAD_SCALE
            )
            clipped = pl.when(width > 0).then(
                pl.col(name).clip(center - width, center + width)
            )
            estimates.append(
                clipped.otherwise(pl.col(name)).fill_null(center).alias(value)
            )
        scored = scored.with_columns(estimates).filter(
            pl.any_horizontal(pl.col(value).is_not_null() for value in values)
        )

        percentiles = []
        population = pl.len().over(_DATE)
        for spec, value in zip(factors, values, strict=True):
            direction = resolve_direction(spec, self._registry)
            rank = (
                pl.col(value).rank("average", descending=direction == "asc").over(_DATE)
            )
            percentiles.append(
                pl.when(pl.col(value).is_null() | (population == 1))
                .then(50.0)
                .otherwise(100 * (rank - 1) / (population - 1))
                .alias(f"pct_{spec.id}")
            )
        contributions = [f"contrib_{spec.id}" for spec in factors]
        return (
            scored.with_columns(percentiles)
            .with_columns(
                (pl.col(f"pct_{spec.id}") * spec.weight).alias(name)
                for spec, name in zip(factors, contributions, strict=True)
            )
            .with_columns(pl.sum_horizontal(contributions).alias("total_score"))
            .sort([_DATE, "total_score", "ts_code"], descending=[False, True, False])
            .with_columns(
                pl.int_range(1, pl.len() + 1, dtype=pl.Int32)
                .over(_DATE)
                .alias("rank_no")
            )
            .drop(*medians, *values)
        )
