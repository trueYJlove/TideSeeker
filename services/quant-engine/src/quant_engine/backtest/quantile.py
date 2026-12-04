"""Vectorized signal, executable-signal and regime attribution statistics."""

import polars as pl

from quant_engine.backtest.labels import HORIZONS
from quant_engine.factors.base import KEY_COLUMNS

_DATE = "trade_date"
_SCOPES = ["scope", "segment"]
_IC_BATCH_ROWS = 240_000
_OUTPUT = {
    "universe": pl.String,
    "scope": pl.String,
    "segment": pl.String,
    "horizon": pl.Int32,
    "quantile": pl.Int32,
    "days": pl.UInt32,
    "observations": pl.UInt64,
    "mean_return": pl.Float64,
    "mean_excess_return": pl.Float64,
    "win_rate": pl.Float64,
    "profit_loss_ratio": pl.Float64,
    "monotonicity": pl.Float64,
    "rank_ic": pl.Float64,
    "icir": pl.Float64,
}


def _attach_labels(ranked: pl.DataFrame, labels: pl.DataFrame) -> pl.DataFrame:
    score = (
        pl.col("total_score") if "total_score" in ranked.columns else -pl.col("rank_no")
    )
    signals = ranked.select(*KEY_COLUMNS, "rank_no", score.alias("_signal"))
    if signals.select(KEY_COLUMNS).equals(labels.select(KEY_COLUMNS)):
        return signals.hstack(labels.drop(*KEY_COLUMNS))
    return signals.join(labels, on=KEY_COLUMNS, how="left", validate="1:1")


def _scopes(frame: pl.DataFrame, regimes: pl.DataFrame) -> pl.DataFrame:
    base = frame.join(
        regimes.select(_DATE, "confirmed_regime"), on=_DATE, how="left", validate="m:1"
    )
    return pl.concat(
        [
            base.with_columns(scope=pl.lit("ALL"), segment=pl.lit("ALL")),
            base.filter(pl.col("confirmed_regime").is_not_null()).with_columns(
                scope=pl.lit("REGIME"),
                segment=pl.col("confirmed_regime"),
            ),
            base.with_columns(
                scope=pl.lit("YEAR"), segment=pl.col(_DATE).dt.year().cast(pl.String)
            ),
        ]
    ).drop("confirmed_regime")


def _daily_groups(frame: pl.DataFrame, tradable_only: bool) -> pl.DataFrame:
    aggregates = []
    for horizon in HORIZONS:
        returns = pl.col(f"return_{horizon}")
        if tradable_only:
            returns = returns.filter(pl.col("entry_tradable"))
        aggregates.extend(
            [
                returns.count().alias(f"count_{horizon}"),
                returns.sum().alias(f"sum_{horizon}"),
            ]
        )
    groups = frame.group_by(_DATE, "quantile").agg(aggregates)
    daily = []
    for horizon in HORIZONS:
        count = pl.col(f"count_{horizon}")
        total = pl.col(f"sum_{horizon}")
        daily.append(
            groups.filter(count > 0).select(
                _DATE,
                "quantile",
                pl.lit(horizon, dtype=pl.Int32).alias("horizon"),
                count.cast(pl.UInt64).alias("observations"),
                (total / count).alias("group_return"),
                (
                    total / count - total.sum().over(_DATE) / count.sum().over(_DATE)
                ).alias("excess"),
            )
        )
    return pl.concat(daily)


def _daily_ic(frame: pl.DataFrame, tradable_only: bool) -> pl.DataFrame:
    correlations = []
    for horizon in HORIZONS:
        name = f"return_{horizon}"
        valid = pl.col(name).is_finite() & pl.col("_signal").is_finite()
        if tradable_only:
            valid = valid & pl.col("entry_tradable")
        corr = pl.corr(
            pl.col("_signal").filter(valid),
            pl.col(name).filter(valid),
            method="spearman",
        )
        correlations.append(corr.alias(str(horizon)))
    dates = frame[_DATE].unique().sort()
    batch_days = max(1, _IC_BATCH_ROWS * len(dates) // max(1, frame.height))
    if batch_days >= len(dates):
        daily = frame.group_by(_DATE).agg(correlations)
    else:
        # Spearman's sorting workspace is bounded by complete batches of dates.
        columns = [
            _DATE,
            "_signal",
            "entry_tradable",
            *(f"return_{h}" for h in HORIZONS),
        ]
        narrow = frame.select(columns)
        daily = pl.concat(
            [
                narrow.filter(
                    pl.col(_DATE).is_between(
                        dates[i], dates[min(i + batch_days, len(dates)) - 1]
                    )
                )
                .group_by(_DATE)
                .agg(correlations)
                for i in range(0, len(dates), batch_days)
            ]
        )
    return daily.unpivot(
        index=_DATE, variable_name="horizon", value_name="ic"
    ).with_columns(
        pl.col("horizon").cast(pl.Int32),
        pl.when(pl.col("ic").is_finite()).then(pl.col("ic")).alias("ic"),
    )


def _summarize(
    frame: pl.DataFrame, regimes: pl.DataFrame, universe: str
) -> pl.DataFrame:
    tradable_only = universe == "tradable"
    scope_horizon = [*_SCOPES, "horizon"]
    excess = pl.col("excess")
    win = excess.filter(excess > 0).mean()
    loss = excess.filter(excess < 0).mean().abs()
    grouped = (
        _scopes(_daily_groups(frame, tradable_only), regimes)
        .group_by(*scope_horizon, "quantile")
        .agg(
            pl.len().alias("days"),
            pl.col("observations").sum(),
            pl.col("group_return").mean().alias("mean_return"),
            excess.mean().alias("mean_excess_return"),
            (excess > 0).mean().alias("win_rate"),
            pl.when(loss > 0).then(win / loss).alias("profit_loss_ratio"),
        )
    )
    ic = pl.col("ic")
    deviation = ic.std(ddof=1)
    correlations = (
        _scopes(_daily_ic(frame, tradable_only), regimes)
        .group_by(scope_horizon)
        .agg(
            ic.mean().alias("rank_ic"),
            pl.when(deviation > 0).then(ic.mean() / deviation).alias("icir"),
        )
    )
    rho = pl.corr(
        -pl.col("quantile"), pl.col("mean_excess_return"), method="spearman"
    ).over(scope_horizon)
    return (
        grouped.join(correlations, on=scope_horizon, how="left", validate="m:1")
        .with_columns(
            pl.lit(universe).alias("universe"),
            pl.when(rho.is_finite()).then(rho).alias("monotonicity"),
        )
        .select(_OUTPUT.keys())
    )


def quantile_statistics(
    ranked: pl.DataFrame,
    labels: pl.DataFrame,
    regimes: pl.DataFrame,
    *,
    groups: int = 5,
) -> pl.DataFrame:
    """Retain group boundaries when comparing all signals to executable entries.

    Daily excess is relative to the equally weighted labeled universe within
    that session, horizon and execution view. Group summaries weight days equally.
    """
    if groups not in (5, 10):
        raise ValueError("Quantile groups must be 5 or 10")
    if ranked.is_empty():
        return pl.DataFrame(schema=_OUTPUT)
    frame = _attach_labels(ranked, labels).drop("ts_code")
    returns = pl.col([f"return_{horizon}" for horizon in HORIZONS])
    if frame.select(
        pl.any_horizontal((~returns.is_finite()).fill_null(False)).any()
    ).item():
        frame = frame.with_columns(
            pl.when(returns.is_finite()).then(returns).name.keep()
        )
    if frame["entry_tradable"].null_count():
        frame = frame.with_columns(pl.col("entry_tradable").fill_null(False))
    population = pl.len().over(_DATE)
    bucket = (pl.col("rank_no") - 1) * pl.min_horizontal(
        population, pl.lit(groups)
    ) // population + 1
    frame = frame.with_columns(bucket.cast(pl.Int32).alias("quantile")).drop("rank_no")
    theoretical = _summarize(frame, regimes, "theoretical")
    no_exclusions = ~pl.col("entry_tradable") & pl.any_horizontal(returns.is_not_null())
    if not frame.select(no_exclusions.any()).item():
        executable = theoretical.with_columns(pl.lit("tradable").alias("universe"))
    else:
        executable = _summarize(frame, regimes, "tradable")
    return pl.concat([theoretical, executable]).sort(
        "universe", "scope", "segment", "horizon", "quantile"
    )
