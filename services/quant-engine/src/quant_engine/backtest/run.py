"""Warm up the strategy, run both validation layers, and publish the artifacts."""

import json
import threading
from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import polars as pl

from quant_engine.backtest.etf import simulate_etf_portfolio
from quant_engine.backtest.labels import build_labels, prepare_quotes, warmup_start
from quant_engine.backtest.portfolio import (
    FactorCoverageSummary,
    PortfolioResult,
    PortfolioSettings,
    default_portfolio_settings,
    simulate_portfolio,
)
from quant_engine.backtest.quantile import quantile_statistics
from quant_engine.config import WorkspaceConfig
from quant_engine.data.store import ParquetStore, SnapshotReader
from quant_engine.factors.registry import (
    FactorRegistry,
    compute_industry_amt_share_pct,
    resolve_pit_industry,
)
from quant_engine.factors.scorer import CrossSectionalScorer
from quant_engine.regime.classifier import snapshot_market_regime
from quant_engine.regime.exposure import (
    build_branch_limits,
    compute_exposure_schedule,
    snapshot_market_volatility,
)
from quant_engine.regime.macro import MacroRegime, snapshot_macro_regime
from quant_engine.regime.sentiment import ShortTermState, snapshot_short_term_sentiment
from quant_engine.strategy.schema import (
    REFERENCE_FILTER_FIELDS,
    StrategyConfig,
    SubStrategy,
)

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


class BacktestCancelled(RuntimeError):
    """Raised when a backtest cooperatively stops before publication."""


class NoBacktestData(ValueError):
    public_message = (
        "No daily bars in the requested backtest period. "
        "Sync data or adjust the dates."
    )

    def __init__(self) -> None:
        super().__init__(self.public_message)


ProgressCallback = Callable[[float, str, str], None]


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise BacktestCancelled("Backtest cancelled")


def _clip_window(frame: pl.DataFrame, start: date, end: date) -> pl.DataFrame:
    """Avoid materializing a filtered copy when a panel is already in-window."""
    if frame.is_empty():
        return frame
    first = frame["trade_date"].min()
    last = frame["trade_date"].max()
    if isinstance(first, date) and isinstance(last, date):
        if first >= start and last <= end:
            return frame
    return frame.filter(pl.col("trade_date").is_between(start, end))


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
    factor_coverage_summary: FactorCoverageSummary | None = None,
    industry_history: pl.DataFrame | None = None,
) -> ValidationResult:
    """Validate a ranked daily panel without feeding forward labels to execution."""
    if end < start:
        raise ValueError("End date precedes start date")
    dates = tuple(sorted(set(sessions)))
    market = prepare_quotes(bars, dates)
    ranked = _clip_window(ranked, start, end)
    plans = _clip_window(plans, start, end)
    labels = _clip_window(build_labels(market, dates, stocks), start, end)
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
        factor_coverage_summary=factor_coverage_summary,
        industry_history=industry_history,
    )
    return ValidationResult(grouped, portfolio)


def _branch_plan_row(
    key: str, branch: str, sub: SubStrategy
) -> tuple[object, ...]:
    return (
        key,
        branch,
        sub.top_k,
        sub.sell_rank_buffer if sub.sell_rank_buffer is not None else sub.top_k,
        sub.max_position_weight,
        sub.max_industry_positions,
        sub.exit_mode or "rank",
        sub.max_holding_days,
        sub.stop_loss_pct,
        sub.trailing_stop_activate_pct,
        sub.trailing_stop_drawdown_pct,
    )


def _plan_schema(key_column: str) -> dict[str, pl.DataType]:
    return {
        key_column: pl.String(),
        "branch": pl.String(),
        "top_k": pl.Int32(),
        "sell_rank_buffer": pl.Int32(),
        "max_position_weight": pl.Float64(),
        "max_industry_positions": pl.Int32(),
        "exit_mode": pl.String(),
        "max_holding_days": pl.Int32(),
        "stop_loss_pct": pl.Float64(),
        "trailing_stop_activate_pct": pl.Float64(),
        "trailing_stop_drawdown_pct": pl.Float64(),
    }


def _rank_signals(
    strategy: StrategyConfig,
    registry: FactorRegistry,
    regimes: pl.DataFrame,
    daily: pl.DataFrame,
    financial: pl.DataFrame | None,
    valuation: pl.DataFrame | None,
    stocks: pl.DataFrame,
    *,
    macro_regimes: pl.DataFrame | None = None,
    sentiment_regimes: pl.DataFrame | None = None,
    industry_history: pl.DataFrame | None = None,
    market_vol: pl.DataFrame | None = None,
    full_regimes: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame, FactorCoverageSummary]:
    if strategy.macro_routes is not None:
        macro_table = pl.DataFrame(
            [
                _branch_plan_row(state, branch, strategy.sub_strategies[branch])
                for state, branch in strategy.macro_routes.items()
            ],
            schema=_plan_schema("macro_regime"),
            orient="row",
        )
        base = regimes.select("trade_date", "confirmed_regime")
        if macro_regimes is not None and not macro_regimes.is_empty():
            base = base.join(
                macro_regimes.select("trade_date", "macro_regime"),
                on="trade_date",
                how="left",
                validate="1:1",
            )
        else:
            base = base.with_columns(
                macro_regime=pl.lit(MacroRegime.MACRO_DEFENSIVE.value)
            )
        plans = (
            base.with_columns(
                macro_regime=pl.col("macro_regime").fill_null(
                    MacroRegime.MACRO_DEFENSIVE.value
                )
            )
            .join(macro_table, on="macro_regime", how="inner", validate="m:1")
            .drop("macro_regime")
        )
    elif strategy.sentiment_routes is not None:
        sentiment_table = pl.DataFrame(
            [
                _branch_plan_row(state, branch, strategy.sub_strategies[branch])
                for state, branch in strategy.sentiment_routes.items()
            ],
            schema=_plan_schema("short_term_state"),
            orient="row",
        )
        base = regimes.select("trade_date", "confirmed_regime")
        if sentiment_regimes is not None and not sentiment_regimes.is_empty():
            base = base.join(
                sentiment_regimes.select(
                    "trade_date", "short_term_state", "is_panic_veto"
                ),
                on="trade_date",
                how="left",
                validate="1:1",
            )
        else:
            base = base.with_columns(
                short_term_state=pl.lit(ShortTermState.ST_CASH_DEFENSE.value),
                is_panic_veto=pl.lit(False),
            )
        plans = (
            base.with_columns(
                short_term_state=pl.col("short_term_state").fill_null(
                    ShortTermState.ST_CASH_DEFENSE.value
                ),
                is_panic_veto=pl.col("is_panic_veto").fill_null(False),
            )
            .join(sentiment_table, on="short_term_state", how="inner", validate="m:1")
            .drop("short_term_state")
        )
    else:
        routes = pl.DataFrame(
            [
                _branch_plan_row(state, branch, strategy.sub_strategies[branch])
                for state, branch in strategy.routes.items()
            ],
            schema=_plan_schema("confirmed_regime"),
            orient="row",
        )
        plans = regimes.select("trade_date", "confirmed_regime").join(
            routes,
            on="confirmed_regime",
            how="inner",
            validate="m:1",
        )
    if strategy.exposure_overlay is not None and market_vol is not None:
        base_top_k = max(
            (branch.top_k for branch in strategy.sub_strategies.values()),
            default=0,
        )
        if strategy.macro_routes is not None:
            full_branch_limits = build_branch_limits(
                macro_regimes,
                "macro_regime",
                strategy.macro_routes,
                strategy.sub_strategies,
                fill_state=MacroRegime.MACRO_DEFENSIVE.value,
            )
        elif strategy.sentiment_routes is not None:
            full_branch_limits = build_branch_limits(
                sentiment_regimes,
                "short_term_state",
                strategy.sentiment_routes,
                strategy.sub_strategies,
                fill_state=ShortTermState.ST_CASH_DEFENSE.value,
            )
        else:
            full_branch_limits = build_branch_limits(
                full_regimes if full_regimes is not None else regimes,
                "confirmed_regime",
                strategy.routes,
                strategy.sub_strategies,
            )
        plans = compute_exposure_schedule(
            strategy.exposure_overlay,
            plans,
            market_vol,
            macro_regimes,
            base_top_k,
            full_branch_limits=full_branch_limits,
        )
    active = plans.filter(pl.col("top_k") > 0)
    if active.is_empty():
        return (
            pl.DataFrame(schema=_RANK_SCHEMA),
            plans,
            {
                factor.id: {"average": None, "minimum": None, "sample_days": 0}
                for branch in strategy.sub_strategies.values()
                for factor in branch.factors
            },
        )
    active_names = set(active["branch"].to_list())
    branches = [strategy.sub_strategies[name] for name in sorted(active_names)]
    ids = list(
        dict.fromkeys(factor.id for branch in branches for factor in branch.factors)
    )
    filter_fields = strategy.all_filter_fields()
    needs_med_amount_20d = "med_amount_20d" in filter_fields
    needs_one_word = "is_one_word_limit_up" in filter_fields
    needs_ind_amt_pct = "industry_amt_share_pct" in filter_fields
    needs_list_days = "list_days" in filter_fields
    needs_pe_ttm = "pe_ttm" in filter_fields
    needs_industry = ("industry_l1" in filter_fields) or needs_ind_amt_pct
    scored = registry.compute(
        daily,
        ids,
        financial=financial,
        valuation=valuation,
        include_med_amount_20d=needs_med_amount_20d,
        include_one_word_limit_up=needs_one_word,
    ).join(
        active.select("trade_date", "branch"),
        on="trade_date",
        how="inner",
        validate="m:1",
    )
    if needs_pe_ttm and valuation is not None and "pe_ttm" not in scored.columns:
        scored = scored.join(
            valuation.select("ts_code", "trade_date", "pe_ttm"),
            on=["ts_code", "trade_date"],
            how="left",
            validate="1:1",
        )
    fields_set = filter_fields & REFERENCE_FILTER_FIELDS
    if needs_list_days and "list_date" in stocks.columns:
        fields_set.add("list_date")
    static_fields = sorted(fields_set - {"industry_l1"})
    if static_fields:
        scored = scored.join(
            stocks.select("ts_code", *static_fields),
            on="ts_code",
            how="left",
            validate="m:1",
        )
    if needs_list_days and "list_date" in scored.columns:
        scored = scored.with_columns(
            (pl.col("trade_date") - pl.col("list_date"))
            .dt.total_days()
            .cast(pl.Float64)
            .alias("list_days")
        ).drop("list_date")
    elif needs_list_days:
        scored = scored.with_columns(pl.lit(None, dtype=pl.Float64).alias("list_days"))
    if needs_industry:
        if needs_ind_amt_pct:
            daily_ind = resolve_pit_industry(daily, stocks, industry_history)
            daily_with_ind = daily.join(
                daily_ind,
                on=["ts_code", "trade_date"],
                how="left",
                validate="1:1",
            )
            scored = scored.join(
                daily_ind,
                on=["ts_code", "trade_date"],
                how="left",
                validate="m:1",
            )
            ind_pct = compute_industry_amt_share_pct(daily_with_ind, stocks)
            scored = scored.join(
                ind_pct, on=["industry_l1", "trade_date"], how="left", validate="m:1"
            )
        else:
            ind_panel = resolve_pit_industry(scored, stocks, industry_history)
            scored = scored.join(
                ind_panel,
                on=["ts_code", "trade_date"],
                how="left",
                validate="m:1",
            )
    # Count only quoted sessions up to each signal, including loaded prehistory.
    quote_days = sorted(daily["trade_date"].unique().to_list())
    factor_coverages: dict[str, list[float]] = {}
    warmup_lows: dict[str, int] = {}
    no_universe: dict[str, int] = {}
    for name in sorted(active_names):
        branch = strategy.sub_strategies[name]
        branch_filters = strategy.branch_filters(name)
        count_columns = {
            factor.id: f"_coverage_count_{index}"
            for index, factor in enumerate(branch.factors)
        }
        raw_columns = {
            factor.id: registry.metadata(factor.id).raw_column
            for factor in branch.factors
        }
        coverage_columns = list(
            dict.fromkeys(
                (
                    "trade_date",
                    *raw_columns.values(),
                    *(rule.field for rule in branch_filters),
                )
            )
        )
        branch_panel = (
            scored.filter(pl.col("branch") == name)
            .select(coverage_columns)
            .filter(*(rule.expression() for rule in branch_filters))
        )
        daily_coverage = branch_panel.group_by("trade_date").agg(
            pl.len().alias("_eligible_count"),
            *(
                pl.col(raw_columns[factor.id])
                .is_finite()
                .fill_null(False)
                .cast(pl.UInt32)
                .sum()
                .alias(count_columns[factor.id])
                for factor in branch.factors
            ),
        )
        active_days = active.filter(pl.col("branch") == name).select("trade_date")
        coverage_panel = active_days.join(
            daily_coverage, on="trade_date", how="left"
        ).with_columns(
            pl.col("_eligible_count").fill_null(0),
            *(
                pl.col(count_columns[factor.id]).fill_null(0)
                for factor in branch.factors
            ),
        )
        days = coverage_panel["trade_date"].to_list()
        eligible = coverage_panel["_eligible_count"].to_list()
        for factor in branch.factors:
            ratio = coverage_panel.select(
                pl.when(pl.col("_eligible_count") > 0)
                .then(
                    pl.col(count_columns[factor.id]).cast(pl.Float64)
                    / pl.col("_eligible_count")
                )
                .otherwise(0.0)
                .alias("coverage")
            )["coverage"].to_list()
            factor_coverages.setdefault(factor.id, []).extend(
                float(value) for value in ratio
            )
            window = registry.metadata(factor.id).lookback_days
            warmup_lows[factor.id] = warmup_lows.get(factor.id, 0) + sum(
                count > 0 and value < 0.10 and bisect_right(quote_days, day) < window
                for day, count, value in zip(days, eligible, ratio, strict=True)
            )
            no_universe[factor.id] = no_universe.get(factor.id, 0) + eligible.count(0)
        del branch_panel, daily_coverage, active_days, coverage_panel
    scorer = CrossSectionalScorer(registry)
    ranked = [
        scorer.score(
            scored.filter(pl.col("branch") == name),
            branch,
            strategy.branch_filters(name),
        ).select(_RANK_SCHEMA.keys())
        for name, branch in strategy.sub_strategies.items()
        if name in active_names
    ]
    del scored
    factor_ids = dict.fromkeys(
        factor.id
        for branch in strategy.sub_strategies.values()
        for factor in branch.factors
    )
    factor_coverage_summary: FactorCoverageSummary = {}
    for factor_id in factor_ids:
        values = factor_coverages.get(factor_id, [])
        factor_coverage_summary[factor_id] = {
            "average": sum(values) / len(values) if values else None,
            "minimum": min(values) if values else None,
            "sample_days": len(values),
            "low_days": sum(value < 0.10 for value in values),
            "warmup_low_days": warmup_lows.get(factor_id, 0),
            "empty_universe_days": no_universe.get(factor_id, 0),
            "lookback_days": registry.metadata(factor_id).lookback_days,
        }
    return pl.concat(ranked), plans, factor_coverage_summary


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
    daily_quote_coverage: dict[str, str | int],
    market_generation: str,
    cancel_event: threading.Event | None = None,
    progress_callback: ProgressCallback | None = None,
) -> tuple[str, Path]:
    _check_cancel(cancel_event)
    run_id = str(uuid4())
    root = root.resolve()
    destination = root / run_id
    root.mkdir(parents=True, exist_ok=True)
    strategy_hash = sha256(
        json.dumps(strategy.model_dump(mode="json"), sort_keys=True).encode("utf-8")
    ).hexdigest()
    with TemporaryDirectory(prefix=".backtest-", dir=root) as staging:
        directory = Path(staging)
        if progress_callback is not None:
            progress_callback(90.0, "PUBLISH", "Writing backtest artifacts")
        result.quantile_stats.write_parquet(directory / "quantile_stats.parquet")
        _check_cancel(cancel_event)
        result.portfolio.daily_nav.write_parquet(directory / "daily_nav.parquet")
        _check_cancel(cancel_event)
        result.portfolio.trades.write_parquet(directory / "trades.parquet")
        _check_cancel(cancel_event)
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
                    "daily_quote_coverage": daily_quote_coverage,
                    "market_generation": market_generation,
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
        _check_cancel(cancel_event)
        directory.rename(destination)
    return run_id, destination


def _supplement_warmup(
    read: SnapshotReader,
    bars: pl.DataFrame,
    stocks: pl.DataFrame,
    begins: date,
    start: date,
    window: int,
) -> pl.DataFrame:
    """Only long gaps need observations earlier than the normal calendar buffer."""
    if window <= 1:
        return bars
    day = pl.col("trade_date")
    short = (
        bars.lazy()
        .filter(~pl.col("is_suspended"))
        .group_by("ts_code")
        .agg((day < start).sum().alias("prior"), day.max().alias("last"))
        .filter(pl.col("prior") < window - 1, pl.col("last") >= start)
        .collect()
    )
    if short.is_empty():
        return bars
    # Recent listings cannot have observations before the warmup window.
    recent = stocks.filter(pl.col("list_date") >= begins)["ts_code"]
    codes = sorted(set(short["ts_code"]) - set(recent))
    if not codes:
        return bars
    prior = read.prior_factor_bars(begins, codes, window - 1)
    return pl.concat([prior, bars]) if not prior.is_empty() else bars


def run_backtest(
    config: WorkspaceConfig,
    strategy: StrategyConfig,
    registry: FactorRegistry,
    start: date,
    end: date,
    *,
    settings: PortfolioSettings | None = None,
    groups: int = 5,
    cancel_event: threading.Event | None = None,
    progress_callback: ProgressCallback | None = None,
) -> BacktestRun:
    """Load a warmed local snapshot and run the M5 research workflow."""
    if end < start:
        raise ValueError("End date precedes start date")
    _check_cancel(cancel_event)
    if progress_callback is not None:
        progress_callback(2.0, "WARMUP", "Loading warmed market snapshot")
    settings = settings or default_portfolio_settings(strategy)
    if strategy.is_etf_allocation():
        alloc = strategy.etf_allocation
        assert alloc is not None
        store = ParquetStore(config.data_dir)
        with store.read_snapshot() as read:
            market_generation = read.directory.name if read.immutable else "flat"
            etf_bars = (
                read.scan("etf_bars", end=end)
                .filter(pl.col("ts_code").is_in(alloc.symbols))
                .collect()
            )
            calendar = read("trade_calendar")
            regimes = read.scan("market_regime_daily").collect()
        _check_cancel(cancel_event)
        quoted = {
            day
            for day in etf_bars["trade_date"].unique().to_list()
            if isinstance(day, date) and start <= day <= end
        }
        if not quoted:
            raise NoBacktestData
        etf_days = set(etf_bars["trade_date"].unique().to_list())
        cal_days = set(calendar["trade_date"].to_list())
        last_obs = max(etf_days)
        sessions = sorted(etf_days | {d for d in cal_days if d <= last_obs})
        expected = {d for d in cal_days if start <= d <= end}
        etf_coverage: dict[str, str | int] = {
            "first_date": min(quoted).isoformat(),
            "last_date": max(quoted).isoformat(),
            "quoted_sessions": len(quoted),
            "missing_sessions": len(expected - quoted),
        }
        if progress_callback is not None:
            progress_callback(70.0, "PORTFOLIO", "Simulating ETF portfolio")
        ranked, result = simulate_etf_portfolio(
            etf_bars,
            sessions,
            strategy,
            start=start,
            end=end,
            settings=settings,
            regimes=regimes,
        )
        _check_cancel(cancel_event)
        run_id, artifact_dir = _publish(
            config.root / "backtest_artifacts",
            result,
            strategy,
            start,
            end,
            settings,
            groups,
            None,
            False,
            etf_coverage,
            market_generation,
            cancel_event,
            progress_callback,
        )
        try:
            _check_cancel(cancel_event)
        except BacktestCancelled:
            import shutil

            shutil.rmtree(artifact_dir, ignore_errors=True)
            raise
        if progress_callback is not None:
            progress_callback(100.0, "DONE", "Backtest artifacts published")
        return BacktestRun(run_id, artifact_dir, ranked, result)
    strategy.check_registry(registry)
    metadata = [
        registry.metadata(weight.id)
        for branch in strategy.sub_strategies.values()
        for weight in branch.factors
    ]
    window = max((item.lookback_days for item in metadata), default=0)
    filter_fields = strategy.all_filter_fields()
    if "med_amount_20d" in filter_fields:
        window = max(window, 20)
    if "is_one_word_limit_up" in filter_fields:
        window = max(window, 1)
    if "industry_amt_share_pct" in filter_fields:
        window = max(window, 5)
    if strategy.uses_sentiment_routes():
        window = max(window, 25)
    begins = warmup_start(start, window)
    needs_pit = any(item.requires_fundamental for item in metadata)
    needs_val = needs_pit or ("pe_ttm" in filter_fields)
    needs_ind_hist = (
        ("industry_l1" in filter_fields)
        or ("industry_amt_share_pct" in filter_fields)
        or any(
            branch.max_industry_positions is not None
            for branch in strategy.sub_strategies.values()
        )
    )
    store = ParquetStore(config.data_dir)
    macro_regimes: pl.DataFrame | None = None
    sentiment_regimes: pl.DataFrame | None = None
    industry_history: pl.DataFrame | None = None
    market_vol: pl.DataFrame | None = None
    with store.read_snapshot() as read:
        # CURRENT can change during scoring. Record only the pinned input.
        market_generation = read.directory.name if read.immutable else "flat"
        regimes = snapshot_market_regime(read)
        if strategy.uses_macro_routes() or strategy.exposure_overlay is not None:
            macro_regimes = snapshot_macro_regime(read, end=end)
        if strategy.exposure_overlay is not None:
            market_vol = snapshot_market_volatility(read, end=end)
        if strategy.uses_sentiment_routes():
            sentiment_regimes = snapshot_short_term_sentiment(read, end=end)
        # Factor preparation and quote indexing sort their own narrow panels.
        # Avoid a third sort of the full-width data across yearly partitions.
        bars = read.scan("daily_bars", start=begins).collect()
        calendar = read("trade_calendar", start=begins)
        stocks = read("stock_basic")
        financial = read.scan("financial_pit", end=end).collect() if needs_pit else None
        valuation = (
            read.scan("valuation_daily", start=begins, end=end).collect()
            if needs_val
            else None
        )
        if needs_ind_hist:
            try:
                industry_history = (
                    read.scan("industry_history")
                    .filter(pl.col("effective_start") <= end)
                    .collect()
                )
            except (FileNotFoundError, KeyError, pl.exceptions.PolarsError):
                industry_history = None
        warm_bars = _supplement_warmup(
            read, _clip_window(bars, begins, end), stocks, begins, start, window
        )
    _check_cancel(cancel_event)
    # Warmup and forward-label bars alone cannot support a backtest. A real
    # suspension row still counts as data, even when the portfolio holds cash.
    observed: set[date] = set(bars["trade_date"].unique().to_list())
    quoted = {day for day in observed if start <= day <= end}
    if not quoted:
        raise NoBacktestData
    trading_days: set[date] = set(calendar["trade_date"].to_list())
    expected = {day for day in trading_days if start <= day <= end}
    coverage: dict[str, str | int] = {
        "first_date": min(quoted).isoformat(),
        "last_date": max(quoted).isoformat(),
        "quoted_sessions": len(quoted),
        "missing_sessions": len(expected - quoted),
    }
    last_observed = max(observed)
    sessions = sorted(observed | {day for day in trading_days if day <= last_observed})
    past = pl.col("trade_date") <= end
    if progress_callback is not None:
        progress_callback(18.0, "REGIME", "Classifying market regimes")
    regimes = regimes.filter(past)
    _check_cancel(cancel_event)
    if progress_callback is not None:
        progress_callback(32.0, "SCORING", "Ranking strategy candidates")
    ranked, plans, factor_coverage_summary = _rank_signals(
        strategy,
        registry,
        regimes.filter(pl.col("trade_date") >= start),
        warm_bars,
        financial,
        valuation,
        stocks,
        macro_regimes=macro_regimes,
        sentiment_regimes=sentiment_regimes,
        industry_history=industry_history,
        market_vol=market_vol,
        full_regimes=regimes,
    )
    _check_cancel(cancel_event)
    pit_mode = None
    if financial is not None and not financial.is_empty():
        pit_mode = (
            "STATUTORY_FALLBACK"
            if financial["is_statutory_fallback"].any()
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
    del warm_bars, financial, valuation
    if progress_callback is not None:
        progress_callback(52.0, "QUANTILES", "Calculating quantile statistics")
    market = prepare_quotes(bars, sessions)
    del bars
    ranked = _clip_window(ranked, start, end)
    plans = _clip_window(plans, start, end)
    labels = _clip_window(build_labels(market, sessions, stocks), start, end)
    grouped = quantile_statistics(ranked, labels, plans, groups=groups)
    _check_cancel(cancel_event)
    if progress_callback is not None:
        progress_callback(70.0, "PORTFOLIO", "Simulating portfolio")
    portfolio = simulate_portfolio(
        market,
        ranked,
        plans,
        sessions,
        start=start,
        end=end,
        stocks=stocks,
        settings=settings,
        factor_coverage_summary=factor_coverage_summary,
        industry_history=industry_history,
    )
    result = ValidationResult(grouped, portfolio)
    _check_cancel(cancel_event)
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
        coverage,
        market_generation,
        cancel_event,
        progress_callback,
    )
    try:
        _check_cancel(cancel_event)
    except BacktestCancelled:
        import shutil

        shutil.rmtree(artifact_dir, ignore_errors=True)
        raise
    if progress_callback is not None:
        progress_callback(100.0, "DONE", "Backtest artifacts published")
    return BacktestRun(run_id, artifact_dir, ranked, result)
