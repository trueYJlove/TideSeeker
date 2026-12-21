"""Route confirmed market regimes and screen a daily workspace snapshot."""

from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import polars as pl

from quant_engine.data.store import ParquetStore, SnapshotReader
from quant_engine.factors.registry import FactorRegistry, compute_industry_amt_share_pct
from quant_engine.factors.scorer import CrossSectionalScorer
from quant_engine.regime.classifier import MarketRegime, build_market_regime
from quant_engine.regime.macro import MacroRegime, snapshot_macro_regime
from quant_engine.regime.sentiment import ShortTermState, snapshot_short_term_sentiment
from quant_engine.strategy.schema import (
    REFERENCE_FILTER_FIELDS,
    StrategyConfig,
    SubStrategy,
)


def _derive_regime(read: SnapshotReader) -> pl.DataFrame:
    # Keep the full calendar axis and replay the complete state machine once.
    columns = {
        "daily_bars": [
            "ts_code",
            "trade_date",
            "close",
            "pre_close",
            "adj_factor",
            "down_limit",
            "amount",
            "is_st",
            "is_suspended",
        ],
        "index_daily": ["index_code", "trade_date", "close"],
        "trade_calendar": ["trade_date"],
    }
    return build_market_regime(
        lambda name: read.scan(name).select(columns[name]).collect()
    ).select("trade_date", "confirmed_regime")


@lru_cache(maxsize=4)
def _generation_regime(directory: Path) -> pl.DataFrame:
    return _derive_regime(SnapshotReader(directory))


@dataclass(frozen=True, slots=True)
class RouteDecision:
    auto_regime: MarketRegime | None
    effective_regime: MarketRegime
    is_manual_override: bool
    active_sub_strategy: str
    sub_strategy: SubStrategy


@dataclass(frozen=True, slots=True)
class DailyScreen:
    route: RouteDecision | None
    ranking: pl.DataFrame

    @property
    def candidates(self) -> pl.DataFrame:
        top_k = self.route.sub_strategy.top_k if self.route is not None else 0
        return self.ranking.head(top_k)


class StrategyRouter:
    def __init__(self, strategy: StrategyConfig, registry: FactorRegistry) -> None:
        strategy.check_registry(registry)
        self._strategy = strategy
        self._registry = registry
        self._scorer = CrossSectionalScorer(registry)

    def route(
        self,
        confirmed_regime: MarketRegime | str | None,
        manual_override: MarketRegime | str | None = None,
    ) -> RouteDecision | None:
        auto = MarketRegime(confirmed_regime) if confirmed_regime is not None else None
        effective = (
            MarketRegime(manual_override) if manual_override is not None else auto
        )
        if effective is None:
            return None
        selected = self._strategy.routes[effective.value]
        return RouteDecision(
            auto,
            effective,
            manual_override is not None,
            selected,
            self._strategy.sub_strategies[selected],
        )

    def screen_day(
        self,
        store: ParquetStore,
        day: date,
        *,
        manual_override: MarketRegime | str | None = None,
    ) -> DailyScreen:
        """Return the full ranked pool using inputs known by this session's close."""
        with store.read_snapshot() as read:
            return self.screen_snapshot(read, day, manual_override=manual_override)

    def screen_snapshot(
        self,
        read: SnapshotReader,
        day: date,
        *,
        manual_override: MarketRegime | str | None = None,
    ) -> DailyScreen:
        regimes = read.scan("market_regime_daily")
        current = (
            regimes.filter(pl.col("trade_date") == day)
            .select("confirmed_regime")
            .collect()
        )
        if current.is_empty() and regimes.limit(1).collect().is_empty():
            fallback = (
                _generation_regime(read.directory)
                if read.immutable
                else _derive_regime(read)
            )
            current = fallback.filter(pl.col("trade_date") == day)
        automatic = (
            current.item(0, "confirmed_regime") if not current.is_empty() else None
        )
        decision = self.route(automatic, manual_override)
        if (
            self._strategy.macro_routes is not None
            and manual_override is None
            and decision is not None
        ):
            macro = snapshot_macro_regime(read, end=day).filter(
                pl.col("trade_date") == day
            )
            macro_state = (
                str(macro.item(0, "macro_regime"))
                if not macro.is_empty()
                else MacroRegime.MACRO_DEFENSIVE.value
            )
            selected = self._strategy.macro_routes[macro_state]
            decision = RouteDecision(
                decision.auto_regime,
                decision.effective_regime,
                False,
                selected,
                self._strategy.sub_strategies[selected],
            )
        elif (
            self._strategy.sentiment_routes is not None
            and manual_override is None
            and decision is not None
        ):
            sentiment = snapshot_short_term_sentiment(read, end=day).filter(
                pl.col("trade_date") == day
            )
            raw_st_state = (
                sentiment.item(0, "short_term_state")
                if not sentiment.is_empty()
                else None
            )
            st_state = (
                str(raw_st_state)
                if raw_st_state is not None
                else ShortTermState.ST_CASH_DEFENSE.value
            )
            selected = self._strategy.sentiment_routes[st_state]
            decision = RouteDecision(
                decision.auto_regime,
                decision.effective_regime,
                False,
                selected,
                self._strategy.sub_strategies[selected],
            )
        if decision is None or decision.sub_strategy.top_k == 0:
            empty = pl.DataFrame(
                schema={
                    "ts_code": pl.String,
                    "trade_date": pl.Date,
                    "rank_no": pl.Int32,
                    "total_score": pl.Float64,
                }
            )
            return DailyScreen(decision, empty)
        effective_filters = self._strategy.branch_filters(
            decision.active_sub_strategy
        )
        factor_ids = [weight.id for weight in decision.sub_strategy.factors]
        needs_med_amount_20d = any(
            rule.field == "med_amount_20d" for rule in effective_filters
        )
        needs_one_word = any(
            rule.field == "is_one_word_limit_up" for rule in effective_filters
        )
        needs_ind_amt_pct = any(
            rule.field == "industry_amt_share_pct" for rule in effective_filters
        )
        window = self._registry.builtin_window(factor_ids)
        if window is not None and needs_med_amount_20d:
            window = max(window, 20)
        if window is not None and needs_ind_amt_pct:
            window = max(window, 5)
        daily = (
            read.factor_history(day, window)
            if window is not None
            else read.scan("daily_bars", end=day)
            .sort("ts_code", "trade_date")
            .collect()
        )
        codes = daily["ts_code"].unique().to_list()
        needs_pit = any(
            self._registry.metadata(factor_id).requires_fundamental
            for factor_id in factor_ids
        )
        financial = (
            read.scan("financial_pit", end=day)
            .filter(pl.col("ts_code").is_in(codes))
            .collect()
            if needs_pit
            else None
        )
        first_date = daily["trade_date"].min()
        assert first_date is None or isinstance(first_date, date)
        valuation = (
            read.scan("valuation_daily", start=first_date, end=day)
            .filter(pl.col("ts_code").is_in(codes))
            .select("ts_code", "trade_date", "pe_ttm")
            .collect()
            if needs_pit
            else None
        )
        fields_set = {
            rule.field for rule in effective_filters
        } & REFERENCE_FILTER_FIELDS
        if needs_ind_amt_pct:
            fields_set.add("industry_l1")
        fields = sorted(fields_set)
        reference = (
            read.scan("stock_basic")
            .filter(pl.col("ts_code").is_in(codes))
            .select("ts_code", *fields)
            .collect()
            if fields
            else None
        )

        scored_day = self._registry.compute(
            daily,
            factor_ids,
            financial=financial,
            valuation=valuation,
            include_med_amount_20d=needs_med_amount_20d,
            include_one_word_limit_up=needs_one_word,
        )
        scored_day = scored_day.filter(pl.col("trade_date") == day)
        if reference is not None:
            scored_day = scored_day.join(
                reference, on="ts_code", how="left", validate="m:1"
            )
            if needs_ind_amt_pct:
                ind_pct = compute_industry_amt_share_pct(daily, reference).filter(
                    pl.col("trade_date") == day
                )
                scored_day = scored_day.join(
                    ind_pct,
                    on=["industry_l1", "trade_date"],
                    how="left",
                    validate="m:1",
                )
        ranking = self._scorer.score(
            scored_day, decision.sub_strategy, effective_filters
        )
        return DailyScreen(decision, ranking)
