"""Route confirmed market regimes and screen a daily workspace snapshot."""

from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import polars as pl

from quant_engine.data.store import ParquetStore, SnapshotReader
from quant_engine.factors.registry import (
    FactorRegistry,
    compute_industry_amt_share_pct,
    resolve_pit_industry,
)
from quant_engine.factors.scorer import CrossSectionalScorer
from quant_engine.regime.classifier import MarketRegime, build_market_regime
from quant_engine.regime.exposure import (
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
    target_exposure: float | None = None
    market_vol_20d: float | None = None


@dataclass(frozen=True, slots=True)
class DailyScreen:
    route: RouteDecision | None
    ranking: pl.DataFrame

    @property
    def candidates(self) -> pl.DataFrame:
        top_k = self.route.sub_strategy.top_k if self.route is not None else 0
        if top_k <= 0 or self.ranking.is_empty():
            return self.ranking.head(top_k)
        max_ind = (
            self.route.sub_strategy.max_industry_positions
            if self.route is not None
            else None
        )
        if max_ind is None or "industry_l1" not in self.ranking.columns:
            return self.ranking.head(top_k)
        selected: list[int] = []
        counts: dict[str, int] = {}
        for idx, ind in enumerate(self.ranking["industry_l1"].to_list()):
            key = str(ind) if ind is not None and str(ind) != "" else ""
            if key and counts.get(key, 0) >= max_ind:
                continue
            selected.append(idx)
            if key:
                counts[key] = counts.get(key, 0) + 1
            if len(selected) >= top_k:
                break
        return self.ranking[selected]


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
        macro_all: pl.DataFrame | None = None
        if (
            self._strategy.macro_routes is not None
            and manual_override is None
            and decision is not None
        ):
            macro_all = snapshot_macro_regime(read, end=day)
            macro = macro_all.filter(pl.col("trade_date") == day)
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
        if (
            self._strategy.exposure_overlay is not None
            and manual_override is None
            and decision is not None
        ):
            if macro_all is None:
                macro_all = snapshot_macro_regime(read, end=day)
            market_vol = snapshot_market_volatility(read, end=day)
            base_top_k = max(
                (branch.top_k for branch in self._strategy.sub_strategies.values()),
                default=0,
            )
            plan_row = pl.DataFrame(
                [
                    (
                        day,
                        decision.sub_strategy.top_k,
                        (
                            decision.sub_strategy.sell_rank_buffer
                            if decision.sub_strategy.sell_rank_buffer is not None
                            else decision.sub_strategy.top_k
                        ),
                        decision.sub_strategy.max_position_weight,
                    )
                ],
                schema={
                    "trade_date": pl.Date,
                    "top_k": pl.Int32,
                    "sell_rank_buffer": pl.Int32,
                    "max_position_weight": pl.Float64,
                },
                orient="row",
            )
            full_limits: pl.DataFrame | None = None
            if (
                self._strategy.macro_routes is not None
                and not macro_all.is_empty()
            ):
                route_rows = [
                    (
                        state,
                        self._strategy.sub_strategies[branch].top_k,
                        (
                            self._strategy.sub_strategies[branch].sell_rank_buffer
                            if self._strategy.sub_strategies[branch].sell_rank_buffer
                            is not None
                            else self._strategy.sub_strategies[branch].top_k
                        ),
                        self._strategy.sub_strategies[branch].max_position_weight,
                    )
                    for state, branch in self._strategy.macro_routes.items()
                ]
                route_table = pl.DataFrame(
                    route_rows,
                    schema={
                        "macro_regime": pl.String,
                        "top_k": pl.Int32,
                        "sell_rank_buffer": pl.Int32,
                        "max_position_weight": pl.Float64,
                    },
                    orient="row",
                )
                full_limits = (
                    macro_all.select("trade_date", "macro_regime")
                    .with_columns(
                        macro_regime=pl.col("macro_regime").fill_null(
                            MacroRegime.MACRO_DEFENSIVE.value
                        )
                    )
                    .join(route_table, on="macro_regime", how="inner", validate="m:1")
                    .select(
                        "trade_date",
                        "top_k",
                        "sell_rank_buffer",
                        "max_position_weight",
                    )
                    .sort("trade_date")
                )
            sched = compute_exposure_schedule(
                self._strategy.exposure_overlay,
                plan_row,
                market_vol,
                macro_all,
                base_top_k,
                full_branch_limits=full_limits,
            )
            if not sched.is_empty():
                srow = sched.row(0, named=True)
                eff_top_k = int(srow["top_k"])
                eff_buf = int(srow["sell_rank_buffer"]) if eff_top_k > 0 else None
                eff_mw = srow["max_position_weight"]
                target_exp = srow["target_exposure"]
                m_vol = srow["market_vol_20d"]
                updates: dict[str, object] = {
                    "top_k": eff_top_k,
                    "sell_rank_buffer": eff_buf,
                    "max_position_weight": (
                        float(eff_mw) if eff_mw is not None else None
                    ),
                }
                if eff_top_k == 0:
                    updates.update(
                        {
                            "max_industry_positions": None,
                            "exit_mode": None,
                            "max_holding_days": None,
                            "stop_loss_pct": None,
                            "trailing_stop_activate_pct": None,
                            "trailing_stop_drawdown_pct": None,
                            "factors": [],
                        }
                    )
                adjusted = decision.sub_strategy.model_copy(update=updates)
                decision = RouteDecision(
                    decision.auto_regime,
                    decision.effective_regime,
                    decision.is_manual_override,
                    decision.active_sub_strategy,
                    adjusted,
                    target_exposure=(
                        float(target_exp) if target_exp is not None else None
                    ),
                    market_vol_20d=(float(m_vol) if m_vol is not None else None),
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
        needs_list_days = any(
            rule.field == "list_days" for rule in effective_filters
        )
        needs_pe_ttm = any(rule.field == "pe_ttm" for rule in effective_filters)
        needs_industry = (
            any(rule.field == "industry_l1" for rule in effective_filters)
            or needs_ind_amt_pct
            or (decision.sub_strategy.max_industry_positions is not None)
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
            if (needs_pit or needs_pe_ttm)
            else None
        )
        fields_set = {
            rule.field for rule in effective_filters
        } & REFERENCE_FILTER_FIELDS
        if needs_industry:
            fields_set.add("industry_l1")
        if needs_list_days:
            fields_set.add("list_date")
        fields = sorted(fields_set)
        reference = (
            read.scan("stock_basic")
            .filter(pl.col("ts_code").is_in(codes))
            .select("ts_code", *fields)
            .collect()
            if fields
            else None
        )
        industry_history: pl.DataFrame | None = None
        if needs_industry:
            try:
                industry_history = (
                    read.scan("industry_history")
                    .filter(pl.col("ts_code").is_in(codes))
                    .filter(pl.col("effective_start") <= day)
                    .collect()
                )
            except (FileNotFoundError, KeyError, pl.exceptions.PolarsError):
                industry_history = None

        scored_day = self._registry.compute(
            daily,
            factor_ids,
            financial=financial,
            valuation=valuation,
            include_med_amount_20d=needs_med_amount_20d,
            include_one_word_limit_up=needs_one_word,
        )
        scored_day = scored_day.filter(pl.col("trade_date") == day)
        if (
            needs_pe_ttm
            and valuation is not None
            and "pe_ttm" not in scored_day.columns
        ):
            scored_day = scored_day.join(
                valuation.filter(pl.col("trade_date") == day).select(
                    "ts_code", "trade_date", "pe_ttm"
                ),
                on=["ts_code", "trade_date"],
                how="left",
                validate="1:1",
            )
        if reference is not None:
            ref_cols = [c for c in reference.columns if c != "industry_l1"]
            if len(ref_cols) > 1:
                scored_day = scored_day.join(
                    reference.select(ref_cols), on="ts_code", how="left", validate="m:1"
                )
            if needs_list_days and "list_date" in scored_day.columns:
                scored_day = scored_day.with_columns(
                    (pl.col("trade_date") - pl.col("list_date"))
                    .dt.total_days()
                    .cast(pl.Float64)
                    .alias("list_days")
                ).drop("list_date")
            if needs_industry:
                if needs_ind_amt_pct:
                    daily_ind = resolve_pit_industry(
                        daily, reference, industry_history
                    )
                    daily_with_ind = daily.join(
                        daily_ind,
                        on=["ts_code", "trade_date"],
                        how="left",
                        validate="1:1",
                    )
                    ind_day = daily_ind.filter(pl.col("trade_date") == day)
                    scored_day = scored_day.join(
                        ind_day,
                        on=["ts_code", "trade_date"],
                        how="left",
                        validate="1:1",
                    )
                    ind_pct = compute_industry_amt_share_pct(
                        daily_with_ind, reference
                    ).filter(pl.col("trade_date") == day)
                    scored_day = scored_day.join(
                        ind_pct,
                        on=["industry_l1", "trade_date"],
                        how="left",
                        validate="m:1",
                    )
                else:
                    ind_day = resolve_pit_industry(
                        scored_day, reference, industry_history
                    )
                    scored_day = scored_day.join(
                        ind_day,
                        on=["ts_code", "trade_date"],
                        how="left",
                        validate="1:1",
                    )
        ranking = self._scorer.score(
            scored_day, decision.sub_strategy, effective_filters
        )
        return DailyScreen(decision, ranking)
