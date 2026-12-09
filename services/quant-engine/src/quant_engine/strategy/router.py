"""Route confirmed market regimes and screen a daily workspace snapshot."""

from dataclasses import dataclass
from datetime import date

import polars as pl

from quant_engine.data.store import ParquetStore
from quant_engine.factors.registry import FactorRegistry
from quant_engine.factors.scorer import CrossSectionalScorer
from quant_engine.regime.classifier import MarketRegime, snapshot_market_regime
from quant_engine.strategy.schema import (
    REFERENCE_FILTER_FIELDS,
    StrategyConfig,
    SubStrategy,
)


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
            current = snapshot_market_regime(read).filter(pl.col("trade_date") == day)
            automatic = (
                current.item(0, "confirmed_regime") if not current.is_empty() else None
            )
            decision = self.route(automatic, manual_override)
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
            daily = read("daily_bars").filter(pl.col("trade_date") <= day)
            factor_ids = [weight.id for weight in decision.sub_strategy.factors]
            needs_pit = any(
                self._registry.metadata(factor_id).requires_fundamental
                for factor_id in factor_ids
            )
            financial = (
                read("financial_pit").filter(pl.col("effective_date") <= day)
                if needs_pit
                else None
            )
            valuation = (
                read("valuation_daily").filter(pl.col("trade_date") <= day)
                if needs_pit
                else None
            )
            fields = sorted(
                {rule.field for rule in self._strategy.universe_filters}
                & REFERENCE_FILTER_FIELDS
            )
            reference = (
                read("stock_basic").select("ts_code", *fields) if fields else None
            )

        scored_day = self._registry.compute(
            daily, factor_ids, financial=financial, valuation=valuation
        )
        scored_day = scored_day.filter(pl.col("trade_date") == day)
        if reference is not None:
            scored_day = scored_day.join(
                reference, on="ts_code", how="left", validate="m:1"
            )
        ranking = self._scorer.score(
            scored_day, decision.sub_strategy, self._strategy.universe_filters
        )
        return DailyScreen(decision, ranking)
