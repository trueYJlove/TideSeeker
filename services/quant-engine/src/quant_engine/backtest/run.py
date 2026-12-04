"""Warm up the strategy, run both validation layers, and publish the artifacts."""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import polars as pl

from quant_engine.backtest.labels import build_labels, prepare_quotes, warmup_start
from quant_engine.backtest.portfolio import (
    PortfolioResult,
    PortfolioSettings,
    simulate_portfolio,
)
from quant_engine.backtest.quantile import quantile_statistics
from quant_engine.config import WorkspaceConfig
from quant_engine.data.store import ParquetStore
from quant_engine.factors.registry import FactorRegistry
from quant_engine.factors.scorer import CrossSectionalScorer
from quant_engine.regime.classifier import classify_market
from quant_engine.regime.indicators import compute_indicators
from quant_engine.strategy.schema import REFERENCE_FILTER_FIELDS, StrategyConfig

_RANK_SCHEMA = {
    "ts_code": pl.String,
    "trade_date": pl.Date,
    "rank_no": pl.Int32,
    "total_score": pl.Float64,
}


@dataclass(frozen=True, slots=True)
class ValidationResult:
    quantile_stats: pl.DataFrame
    portfolio: PortfolioResult


@dataclass(frozen=True, slots=True)
class BacktestRun:
    run_id: str
    artifact_dir: Path
    ranking: pl.DataFrame
    validation: ValidationResult


def validate_ranked_signals(
    bars: pl.DataFrame,
    ranked: pl.DataFrame,
    plans: pl.DataFrame,
    sessions: Sequence[date],
    *,
    start: date,
    end: date,
    stocks: pl.DataFrame | None = None,
    settings: PortfolioSettings | None = None,
    groups: int = 5,
) -> ValidationResult:
    """Validate a ranked daily panel without feeding forward labels to execution."""
    if end < start:
        raise ValueError("End date precedes start date")
    dates = tuple(sorted(set(sessions)))
    market = prepare_quotes(bars, dates)
    eligible = pl.col("trade_date").is_between(start, end)
    ranked = ranked.filter(eligible)
    plans = plans.filter(eligible)
    labels = build_labels(market, dates, stocks).filter(eligible)
    grouped = quantile_statistics(ranked, labels, plans, groups=groups)
    portfolio = simulate_portfolio(
        market,
        ranked,
        plans,
        dates,
        start=start,
        end=end,
        stocks=stocks,
        settings=settings,
    )
    return ValidationResult(grouped, portfolio)


def _rank_signals(
    strategy: StrategyConfig,
    registry: FactorRegistry,
    regimes: pl.DataFrame,
    daily: pl.DataFrame,
    financial: pl.DataFrame | None,
    valuation: pl.DataFrame | None,
    stocks: pl.DataFrame,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    routes = pl.DataFrame(
        [
            (state, branch, strategy.sub_strategies[branch].top_k)
            for state, branch in strategy.routes.items()
        ],
        schema={"confirmed_regime": pl.String, "_branch": pl.String, "top_k": pl.Int32},
        orient="row",
    )
    plans = regimes.select("trade_date", "confirmed_regime").join(
        routes,
        on="confirmed_regime",
        how="inner",
        validate="m:1",
    )
    active = plans.filter(pl.col("top_k") > 0)
    if active.is_empty():
        return pl.DataFrame(schema=_RANK_SCHEMA), plans.drop("_branch")
    active_names = set(active["_branch"].to_list())
    branches = [strategy.sub_strategies[name] for name in sorted(active_names)]
    ids = list(
        dict.fromkeys(factor.id for branch in branches for factor in branch.factors)
    )
    scored = registry.compute(
        daily, ids, financial=financial, valuation=valuation
    ).join(
        active.select("trade_date", "_branch"),
        on="trade_date",
        how="inner",
        validate="m:1",
    )
    fields = sorted(
        {rule.field for rule in strategy.universe_filters} & REFERENCE_FILTER_FIELDS
    )
    if fields:
        scored = scored.join(
            stocks.select("ts_code", *fields), on="ts_code", how="left", validate="m:1"
        )
    scorer = CrossSectionalScorer(registry)
    ranked = [
        scorer.score(
            scored.filter(pl.col("_branch") == name), branch, strategy.universe_filters
        ).select(_RANK_SCHEMA.keys())
        for name, branch in strategy.sub_strategies.items()
        if name in active_names
    ]
    return pl.concat(ranked), plans.drop("_branch")


def _publish(
    root: Path,
    result: ValidationResult,
    strategy: StrategyConfig,
    start: date,
    end: date,
    settings: PortfolioSettings,
    groups: int,
    pit_mode: str | None,
    has_delisted_data: bool,
) -> tuple[str, Path]:
    run_id = str(uuid4())
    root = root.resolve()
    destination = root / run_id
    root.mkdir(parents=True, exist_ok=True)
    strategy_hash = sha256(
        json.dumps(strategy.model_dump(mode="json"), sort_keys=True).encode("utf-8")
    ).hexdigest()
    with TemporaryDirectory(prefix=".backtest-", dir=root) as staging:
        directory = Path(staging)
        result.quantile_stats.write_parquet(directory / "quantile_stats.parquet")
        result.portfolio.daily_nav.write_parquet(directory / "daily_nav.parquet")
        result.portfolio.trades.write_parquet(directory / "trades.parquet")
        with (directory / "audit_summary.json").open("w", encoding="utf-8") as file:
            json.dump(
                {
                    "run_id": run_id,
                    "strategy": strategy.id,
                    "strategy_version": strategy.version,
                    "strategy_hash": strategy_hash,
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                    "portfolio_settings": asdict(settings),
                    "quantile_groups": groups,
                    "pit_mode": pit_mode,
                    "has_delisted_data": has_delisted_data,
                    **result.portfolio.audit,
                },
                file,
                indent=2,
                ensure_ascii=False,
                allow_nan=False,
            )
        if directory.resolve().parent != root or destination.resolve().parent != root:
            raise RuntimeError(
                "Artifact publication path escapes the backtest directory"
            )
        directory.rename(destination)
    return run_id, destination


def run_backtest(
    config: WorkspaceConfig,
    strategy: StrategyConfig,
    registry: FactorRegistry,
    start: date,
    end: date,
    *,
    settings: PortfolioSettings | None = None,
    groups: int = 5,
) -> BacktestRun:
    """Load a warmed local snapshot and run the M5 research workflow."""
    if end < start:
        raise ValueError("End date precedes start date")
    settings = settings or PortfolioSettings()
    strategy.check_registry(registry)
    metadata = [
        registry.metadata(weight.id)
        for branch in strategy.sub_strategies.values()
        for weight in branch.factors
    ]
    begins = warmup_start(
        start, max((item.lookback_days for item in metadata), default=0)
    )
    needs_pit = any(item.requires_fundamental for item in metadata)
    store = ParquetStore(config.data_dir)
    with store.read_snapshot(start=begins) as read:
        bars = read("daily_bars")
        indices = read("index_daily")
        calendar = read("trade_calendar")
        stocks = read("stock_basic")
        financial = read("financial_pit") if needs_pit else None
        valuation = read("valuation_daily") if needs_pit else None
    if bars.is_empty():
        raise ValueError("No daily bars are available for the backtest")
    observed = bars["trade_date"].unique()
    last_observed = observed.max()
    assert isinstance(last_observed, date)
    sessions = sorted(
        set(observed.to_list())
        | {day for day in calendar["trade_date"].to_list() if day <= last_observed}
    )
    past = pl.col("trade_date") <= end
    warm_bars = bars.filter(past)
    regimes = classify_market(
        compute_indicators(warm_bars, indices.filter(past), calendar.filter(past))
    )
    ranked, plans = _rank_signals(
        strategy,
        registry,
        regimes.filter(pl.col("trade_date") >= start),
        warm_bars,
        financial,
        valuation,
        stocks,
    )
    visible_pit = (
        financial.filter(pl.col("effective_date") <= end)
        if financial is not None
        else None
    )
    pit_mode = None
    if visible_pit is not None and not visible_pit.is_empty():
        pit_mode = (
            "STATUTORY_FALLBACK"
            if visible_pit["is_statutory_fallback"].any()
            else "EXACT_ANN_DATE"
        )
    delisted = stocks.filter(pl.col("delist_date").is_between(start, end)).select(
        "ts_code"
    )
    has_delisted_data = (
        not warm_bars.select("ts_code")
        .join(delisted, on="ts_code", how="semi")
        .is_empty()
    )
    result = validate_ranked_signals(
        bars,
        ranked,
        plans,
        sessions,
        start=start,
        end=end,
        stocks=stocks,
        settings=settings,
        groups=groups,
    )
    run_id, artifact_dir = _publish(
        config.root / "backtest_artifacts",
        result,
        strategy,
        start,
        end,
        settings,
        groups,
        pit_mode,
        has_delisted_data,
    )
    return BacktestRun(run_id, artifact_dir, ranked, result)
