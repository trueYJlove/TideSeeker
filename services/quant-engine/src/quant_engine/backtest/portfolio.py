"""Daily portfolio simulation with raw-price checks and adjusted-share accounting."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from math import floor, fsum, isfinite
from typing import TYPE_CHECKING

import polars as pl

from quant_engine.backtest.labels import LIMIT_EPSILON

if TYPE_CHECKING:
    from quant_engine.strategy.schema import StrategyConfig

_QUOTE_COLUMNS = (
    "_session",
    "open",
    "close",
    "adj_factor",
    "volume",
    "is_suspended",
    "up_limit",
    "down_limit",
)
_TRADE_SCHEMA = {
    "trade_date": pl.Date,
    "signal_date": pl.Date,
    "ts_code": pl.String,
    "side": pl.String,
    "reason": pl.String,
    "rank_no": pl.Int32,
    "adj_shares": pl.Float64,
    "raw_open": pl.Float64,
    "fill_price": pl.Float64,
    "gross_value": pl.Float64,
    "commission": pl.Float64,
    "stamp_duty": pl.Float64,
    "cash_change": pl.Float64,
}
_NAV_SCHEMA = {
    "trade_date": pl.Date,
    "signal_date": pl.Date,
    "confirmed_regime": pl.String,
    "cash": pl.Float64,
    "market_value": pl.Float64,
    "equity": pl.Float64,
    "nav": pl.Float64,
    "positions": pl.Int32,
    "pending_sells": pl.Int32,
}
FactorCoverageSummary = dict[str, dict[str, float | int | None]]
RegimeAttribution = dict[str, dict[str, float | int]]
PortfolioAudit = dict[str, int | float | FactorCoverageSummary | RegimeAttribution]


_MULTI_FACTOR_20D = ("a_share_mf_focus_v3", "cross_asset_etf_rp_v1")
_MACRO_NO_FORCE_REBALANCE: tuple[str, ...] = ("cross_asset_etf_rp_v1",)


def rebalance_interval(strategy_id: str, override: int | None = None) -> int:
    if override is not None:
        return override
    if strategy_id in _MULTI_FACTOR_20D:
        return 20
    return 5


def default_regime_rebalance(strategy_id: str, override: bool | None = None) -> bool:
    if override is not None:
        return override
    return strategy_id not in _MACRO_NO_FORCE_REBALANCE


def default_portfolio_settings(
    strategy: StrategyConfig,
    overrides: Mapping[str, object] | None = None,
) -> PortfolioSettings:
    """Build PortfolioSettings with asset-class defaults for ETF vs stock."""
    values: dict[str, object] = dict(overrides) if overrides else {}
    if strategy.is_etf_allocation():
        values.setdefault("rebalance_period_days", 20)
        values.setdefault("rebalance_on_regime_change", False)
        values.setdefault("slippage_bps", 5.0)
        values.setdefault("commission_rate", 0.00025)
        values.setdefault("stamp_duty_rate", 0.0)
        values.setdefault("lot_size_100", True)
        values.setdefault("minimum_commission", 5.0)
    else:
        values.setdefault("rebalance_period_days", rebalance_interval(strategy.id))
        values.setdefault(
            "rebalance_on_regime_change", default_regime_rebalance(strategy.id)
        )
    return PortfolioSettings(**values)  # type: ignore[arg-type]


def entry_regime_attribution(
    daily: pl.DataFrame, trades: pl.DataFrame
) -> RegimeAttribution:
    """Pair full exits with their entry regime, handling partial risk trims."""
    if trades.is_empty():
        return {}
    regimes = dict(daily.select("trade_date", "confirmed_regime").iter_rows())
    positions: dict[str, list[object]] = {}
    result: RegimeAttribution = {}
    for day, code, side, shares, cash in trades.select(
        "trade_date", "ts_code", "side", "adj_shares", "cash_change"
    ).iter_rows():
        qty = float(shares)
        delta_cash = float(cash)
        if side == "BUY":
            regime = regimes.get(day) or "UNKNOWN"
            if code in positions:
                state = positions[code]
                assert isinstance(state[1], float) and isinstance(state[2], float)
                state[1] += qty
                state[2] += delta_cash
            else:
                positions[code] = [regime, qty, delta_cash]
                bucket = result.setdefault(
                    regime, {"closed": 0, "open": 0, "realized_pnl": 0.0}
                )
                bucket["open"] += 1
        else:
            existing = positions.get(code)
            if existing is None:
                continue
            regime = str(existing[0])
            assert isinstance(existing[1], float) and isinstance(existing[2], float)
            existing[1] -= qty
            existing[2] += delta_cash
            if existing[1] <= 1e-6:
                positions.pop(code)
                bucket = result[regime]
                bucket["open"] -= 1
                bucket["closed"] += 1
                bucket["realized_pnl"] += existing[2]
    return result


@dataclass(frozen=True, slots=True)
class PortfolioSettings:
    initial_cash: float = 100_000.0
    rebalance_period_days: int = 5
    rebalance_on_regime_change: bool = True
    slippage_bps: float = 10.0
    commission_rate: float = 0.00025
    stamp_duty_rate: float = 0.0005
    lot_size_100: bool = False
    minimum_commission: float = 0.0
    delist_haircut: float = 0.0

    def __post_init__(self) -> None:
        if not isfinite(self.initial_cash) or self.initial_cash <= 0:
            raise ValueError("initial_cash must be positive and finite")
        if (
            type(self.rebalance_period_days) is not int
            or self.rebalance_period_days < 1
        ):
            raise ValueError("rebalance_period_days must be a positive integer")
        if not 0 <= self.slippage_bps < 10_000:
            raise ValueError("slippage_bps must be in [0, 10000)")
        if not (0 <= self.commission_rate < 1 and 0 <= self.stamp_duty_rate < 1):
            raise ValueError("Commission and stamp duty rates must be in [0, 1)")
        if not isfinite(self.minimum_commission) or self.minimum_commission < 0:
            raise ValueError("minimum_commission must be finite and nonnegative")
        if not 0 <= self.delist_haircut <= 1:
            raise ValueError("delist_haircut must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class PortfolioResult:
    daily_nav: pl.DataFrame
    trades: pl.DataFrame
    audit: PortfolioAudit


def _positive(value: float | None) -> bool:
    return value is not None and isfinite(value) and value > 0


@dataclass(frozen=True, slots=True)
class _Quote:
    open: float | None
    close: float | None
    adj_factor: float | None
    volume: float | None
    suspended: bool
    up_limit: float | None
    down_limit: float | None

    def mark(self, price: float | None) -> float | None:
        if self.suspended is not False or not (
            _positive(price) and _positive(self.adj_factor) and _positive(self.volume)
        ):
            return None
        assert price is not None and self.adj_factor is not None
        adjusted = price * self.adj_factor
        return adjusted if isfinite(adjusted) else None


class _QuoteBook:
    """Index compact quote ranges by ticker, without materializing Python rows."""

    def __init__(self, market: pl.DataFrame) -> None:
        self._quotes = market.select(_QUOTE_COLUMNS)
        self._sessions = self._quotes["_session"]
        self._ranges: dict[str, tuple[int, int, int, int]] = {}
        offsets = market.group_by("ts_code", maintain_order=True).agg(
            pl.len().alias("size"),
            pl.col("_session").first().alias("first"),
            pl.col("_session").last().alias("last"),
        )
        offset = 0
        for code, length, first, last in offsets.iter_rows():
            self._ranges[code] = (offset, length, first, last)
            offset += length

    def get(self, ticker: str, session: int) -> _Quote | None:
        section = self._ranges.get(ticker)
        if section is None:
            return None
        offset, length, first, last = section
        if not first <= session <= last:
            return None
        if length == last - first + 1:
            row = offset + session - first
        else:
            row = offset + int(
                self._sessions.slice(offset, length).search_sorted(session)
            )
        index, *quote = self._quotes.row(row)
        return _Quote(*quote) if index == session else None


@dataclass(slots=True)
class _Position:
    shares: float
    bought: date
    entry_session: int
    entry_price: float
    peak_close: float
    last_close: float
    pending_sell: bool = False
    exit_mode: str = "rank"
    max_holding_days: int | None = None
    stop_loss_pct: float | None = None
    trailing_stop_activate_pct: float | None = None
    trailing_stop_drawdown_pct: float | None = None


@dataclass(frozen=True, slots=True)
class _RouteSpec:
    regime: str | None
    route_key: str | None
    top_k: int
    sell_buffer: int
    max_position_weight: float | None = None
    max_industry_positions: int | None = None
    exit_mode: str = "rank"
    max_holding_days: int | None = None
    stop_loss_pct: float | None = None
    trailing_stop_activate_pct: float | None = None
    trailing_stop_drawdown_pct: float | None = None
    is_panic_veto: bool = False
    has_panic_flag: bool = False
    target_exposure: float | None = None
    exposure_mode: str | None = None
    exposure_deadband: float = 0.15


@dataclass(slots=True)
class _Portfolio:
    settings: PortfolioSettings
    cash: float
    holdings: dict[str, _Position] = field(default_factory=dict)
    trades: list[tuple[object, ...]] = field(default_factory=list)
    counters: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(
            (
                "blocked_buy_limit_up",
                "blocked_buy_suspended",
                "blocked_sell_limit_down",
                "blocked_sell_suspended",
                "blocked_sell_t_plus_1",
                "delist_liquidations",
            ),
            0,
        )
    )

    def _commission(self, gross: float) -> float:
        return max(
            gross * self.settings.commission_rate, self.settings.minimum_commission
        )

    def _sell(
        self,
        day: date,
        signal_day: date | None,
        ticker: str,
        fill: float,
        opening: float | None,
        reason: str,
    ) -> None:
        held = self.holdings.pop(ticker)
        gross = fill * held.shares
        commission = self._commission(gross) if gross > 0 else 0.0
        tax = gross * self.settings.stamp_duty_rate
        cash_change = gross - commission - tax
        self.cash += cash_change
        self.trades.append(
            (
                day,
                signal_day,
                ticker,
                "SELL",
                reason,
                None,
                held.shares,
                opening,
                fill,
                gross,
                commission,
                tax,
                cash_change,
            )
        )

    def sell_open(
        self,
        day: date,
        signal_day: date | None,
        ticker: str,
        quote: _Quote | None,
        reason: str,
    ) -> None:
        held = self.holdings[ticker]
        held.pending_sell = True
        if held.bought == day:
            self.counters["blocked_sell_t_plus_1"] += 1
            return
        price = quote.mark(quote.open) if quote is not None else None
        if (
            price is None
            or quote is None
            or quote.open is None
            or quote.down_limit is None
            or not isfinite(quote.down_limit)
            or quote.down_limit < 0
        ):
            self.counters["blocked_sell_suspended"] += 1
            return
        if quote.open <= quote.down_limit + LIMIT_EPSILON:
            self.counters["blocked_sell_limit_down"] += 1
            return
        fill = price * (1 - self.settings.slippage_bps / 10_000)
        self._sell(day, signal_day, ticker, fill, quote.open, reason)

    def sell_partial_open(
        self,
        day: date,
        signal_day: date | None,
        ticker: str,
        quote: _Quote | None,
        frac_to_sell: float,
        reason: str,
    ) -> None:
        held = self.holdings[ticker]
        if held.bought == day:
            self.counters["blocked_sell_t_plus_1"] += 1
            return
        price = quote.mark(quote.open) if quote is not None else None
        if (
            price is None
            or quote is None
            or quote.open is None
            or quote.down_limit is None
            or not isfinite(quote.down_limit)
            or quote.down_limit < 0
        ):
            self.counters["blocked_sell_suspended"] += 1
            return
        if quote.open <= quote.down_limit + LIMIT_EPSILON:
            self.counters["blocked_sell_limit_down"] += 1
            return
        sell_shares = held.shares * min(1.0, max(0.0, frac_to_sell))
        if self.settings.lot_size_100:
            assert quote.adj_factor is not None
            raw_lots = floor(sell_shares * quote.adj_factor / 100)
            total_raw_lots = floor(held.shares * quote.adj_factor / 100 + 1e-6)
            if raw_lots <= 0:
                return
            if raw_lots >= total_raw_lots:
                fill = price * (1 - self.settings.slippage_bps / 10_000)
                self._sell(day, signal_day, ticker, fill, quote.open, reason)
                return
            sell_shares = raw_lots * 100 / quote.adj_factor
        if sell_shares >= held.shares * 0.999:
            fill = price * (1 - self.settings.slippage_bps / 10_000)
            self._sell(day, signal_day, ticker, fill, quote.open, reason)
            return
        fill = price * (1 - self.settings.slippage_bps / 10_000)
        gross = fill * sell_shares
        commission = self._commission(gross) if gross > 0 else 0.0
        tax = gross * self.settings.stamp_duty_rate
        cash_change = gross - commission - tax
        self.cash += cash_change
        held.shares -= sell_shares
        self.trades.append(
            (
                day,
                signal_day,
                ticker,
                "SELL",
                reason,
                None,
                sell_shares,
                quote.open,
                fill,
                gross,
                commission,
                tax,
                cash_change,
            )
        )

    def buy_open(
        self,
        day: date,
        signal_day: date,
        ticker: str,
        rank: int,
        quote: _Quote | None,
        budget: float,
        session: int,
        spec: _RouteSpec | None = None,
    ) -> None:
        price = quote.mark(quote.open) if quote is not None else None
        if (
            price is None
            or quote is None
            or quote.open is None
            or quote.up_limit is None
            or not quote.up_limit > 0
        ):
            self.counters["blocked_buy_suspended"] += 1
            return
        if quote.open >= quote.up_limit - LIMIT_EPSILON:
            self.counters["blocked_buy_limit_up"] += 1
            return
        budget = min(budget, self.cash)
        gross_cap = min(
            budget / (1 + self.settings.commission_rate),
            budget - self.settings.minimum_commission,
        )
        if gross_cap <= 0:
            return
        fill = price * (1 + self.settings.slippage_bps / 10_000)
        shares = gross_cap / fill
        if self.settings.lot_size_100:
            assert quote.adj_factor is not None
            shares = floor(shares * quote.adj_factor / 100) * 100 / quote.adj_factor
        if shares <= 0:
            return
        gross = shares * fill
        commission = self._commission(gross)
        cash_change = -(gross + commission)
        self.cash = max(0.0, self.cash + cash_change)
        self.holdings[ticker] = _Position(
            shares,
            day,
            session,
            fill,
            fill,
            price,
            exit_mode=spec.exit_mode if spec is not None else "rank",
            max_holding_days=spec.max_holding_days if spec is not None else None,
            stop_loss_pct=spec.stop_loss_pct if spec is not None else None,
            trailing_stop_activate_pct=(
                spec.trailing_stop_activate_pct if spec is not None else None
            ),
            trailing_stop_drawdown_pct=(
                spec.trailing_stop_drawdown_pct if spec is not None else None
            ),
        )
        self.trades.append(
            (
                day,
                signal_day,
                ticker,
                "BUY",
                "REBALANCE",
                rank,
                shares,
                quote.open,
                fill,
                gross,
                commission,
                0.0,
                cash_change,
            )
        )

    def close_day(
        self,
        day: date,
        signal_day: date | None,
        quotes: dict[str, _Quote | None],
        delisted: dict[str, date],
    ) -> float:
        for ticker, held in list(self.holdings.items()):
            if ticker in delisted and delisted[ticker] <= day:
                fill = held.last_close * (1 - self.settings.delist_haircut)
                self._sell(day, signal_day, ticker, fill, None, "DELIST")
                self.counters["delist_liquidations"] += 1
                continue
            quote = quotes.get(ticker)
            close = quote.mark(quote.close) if quote is not None else None
            if close is not None:
                held.last_close = close
                held.peak_close = max(held.peak_close, close)
        return fsum(held.shares * held.last_close for held in self.holdings.values())


def _candidate_lists(
    ranked: pl.DataFrame, max_scan: int
) -> dict[date, list[tuple[int, str]]]:
    candidates: dict[date, list[tuple[int, str]]] = defaultdict(list)
    for day, rank, code in (
        ranked.filter(pl.col("rank_no") <= max_scan)
        .select("trade_date", "rank_no", "ts_code")
        .sort(["trade_date", "rank_no", "ts_code"])
        .iter_rows()
    ):
        candidates[day].append((rank, code))
    return candidates


def _should_rebalance(
    route: tuple[str | None, int] | None,
    last_rebalance: int | None,
    last_route_key: str | None,
    session: int,
    settings: PortfolioSettings,
) -> bool:
    if route is None:
        return False
    route_key, limit = route
    return (
        limit == 0
        or last_rebalance is None
        or (settings.rebalance_on_regime_change and route_key != last_route_key)
        or session - last_rebalance >= settings.rebalance_period_days
    )


def _rule_exit_reason(
    held: _Position, spec: _RouteSpec, session: int
) -> str | None:
    sl_candidates = [
        value for value in (held.stop_loss_pct, spec.stop_loss_pct) if value is not None
    ]
    stop_loss = min(sl_candidates) if sl_candidates else None
    if stop_loss is not None and held.last_close <= held.entry_price * (
        1.0 - stop_loss
    ):
        return "STOP_LOSS"
    trail_act: float | None
    trail_dd: float | None
    if (
        spec.trailing_stop_activate_pct is not None
        and spec.trailing_stop_drawdown_pct is not None
    ):
        trail_act = spec.trailing_stop_activate_pct
        trail_dd = spec.trailing_stop_drawdown_pct
    else:
        trail_act = held.trailing_stop_activate_pct
        trail_dd = held.trailing_stop_drawdown_pct
    if (
        trail_act is not None
        and trail_dd is not None
        and held.peak_close >= held.entry_price * (1.0 + trail_act)
        and held.last_close <= held.peak_close * (1.0 - trail_dd)
    ):
        return "TRAILING_STOP"
    hold_candidates = [
        value
        for value in (held.max_holding_days, spec.max_holding_days)
        if value is not None
    ]
    max_hold = min(hold_candidates) if hold_candidates else None
    if max_hold is not None and session - held.entry_session >= max_hold:
        return "MAX_HOLD"
    return None


def _execute_session_orders(
    portfolio: _Portfolio,
    book: _QuoteBook,
    delisted: dict[str, date],
    session: int,
    day: date,
    previous: date | None,
    spec: _RouteSpec,
    can_rebalance: bool,
    ranked_today: list[tuple[int, str]],
    industry_lookup: _IndustryLookup | None = None,
) -> dict[str, _Quote | None]:
    limit = spec.top_k
    keep_targets = (
        {code for rank, code in ranked_today if rank <= spec.sell_buffer}
        if limit > 0
        else set()
    )
    quotes = {ticker: book.get(ticker, session) for ticker in portfolio.holdings}
    sold_today: set[str] = set()
    for ticker, held in list(portfolio.holdings.items()):
        if ticker in delisted and delisted[ticker] <= day:
            continue
        reason: str | None = None
        uses_rules = held.exit_mode == "rules" or spec.exit_mode == "rules"
        if held.pending_sell:
            reason = "PENDING"
        elif can_rebalance and limit == 0:
            if uses_rules and spec.has_panic_flag:
                if spec.is_panic_veto:
                    reason = "REGIME_EXIT"
            else:
                reason = (
                    "REGIME_EXIT"
                    if (uses_rules or spec.has_panic_flag)
                    else "REBALANCE"
                )
        if reason is None and previous is not None and held.bought != day:
            reason = _rule_exit_reason(held, spec, session)
        if (
            reason is None
            and can_rebalance
            and spec.exit_mode != "rules"
            and held.exit_mode != "rules"
        ):
            if ticker not in keep_targets:
                reason = "REBALANCE"
        if reason is not None:
            portfolio.sell_open(day, previous, ticker, quotes[ticker], reason)
            sold_today.add(ticker)
    if can_rebalance and limit > 0 and len(portfolio.holdings) > limit:
        if spec.exit_mode == "rules":
            trimmable = [
                (
                    held.entry_session,
                    held.last_close / held.entry_price
                    if held.entry_price > 0
                    else 0.0,
                    ticker,
                )
                for ticker, held in portfolio.holdings.items()
                if not held.pending_sell
                and held.bought != day
                and not (ticker in delisted and delisted[ticker] <= day)
            ]
            trimmable.sort()
            excess = len(portfolio.holdings) - limit
            for _, _, ticker in trimmable[:excess]:
                portfolio.sell_open(
                    day, previous, ticker, quotes[ticker], "REGIME_TRIM"
                )
                sold_today.add(ticker)
        else:
            rank_lookup = {code: rank for rank, code in ranked_today}
            rank_trimmable = [
                (-rank_lookup.get(ticker, 10**9), ticker)
                for ticker, held in portfolio.holdings.items()
                if not held.pending_sell
                and held.bought != day
                and not (ticker in delisted and delisted[ticker] <= day)
            ]
            rank_trimmable.sort()
            excess = len(portfolio.holdings) - limit
            for _, ticker in rank_trimmable[:excess]:
                portfolio.sell_open(
                    day, previous, ticker, quotes[ticker], "REGIME_TRIM"
                )
                sold_today.add(ticker)
    if (
        can_rebalance
        and previous is not None
        and limit > len(portfolio.holdings)
        and portfolio.cash > 0
    ):
        _buy_candidates(
            portfolio,
            book,
            quotes,
            ranked_today,
            delisted,
            session,
            day,
            previous,
            limit,
            max_position_weight=spec.max_position_weight,
            max_industry_positions=spec.max_industry_positions,
            industry_lookup=industry_lookup,
            exclude_tickers=sold_today,
            spec=spec,
        )
    return quotes


def _estimate_slippage_cost(
    trades: pl.DataFrame, book: _QuoteBook, sessions: Sequence[date]
) -> float:
    if trades.is_empty():
        return 0.0
    cost = 0.0
    session_by_date = {day: index for index, day in enumerate(sessions)}
    for ticker, trade_day, opening, fill, shares in trades.select(
        "ts_code", "trade_date", "raw_open", "fill_price", "adj_shares"
    ).iter_rows():
        trade_session = session_by_date.get(trade_day)
        if opening is None or trade_session is None:
            continue
        quote = book.get(ticker, trade_session)
        if quote is None or not _positive(quote.adj_factor):
            continue
        assert quote.adj_factor is not None
        cost += abs(fill - opening * quote.adj_factor) * shares
    return cost


def _build_portfolio_audit(
    portfolio: _Portfolio,
    daily: pl.DataFrame,
    trades: pl.DataFrame,
    plans: pl.DataFrame,
    candidates: dict[date, list[tuple[int, str]]],
    book: _QuoteBook,
    sessions: Sequence[date],
    settings: PortfolioSettings,
    start: date,
    end: date,
    factor_coverage_summary: FactorCoverageSummary | None,
) -> PortfolioAudit:
    final_equity = (
        float(daily["equity"][-1]) if not daily.is_empty() else settings.initial_cash
    )
    active_dates = set(
        plans.filter(
            pl.col("trade_date").is_between(start, end) & (pl.col("top_k") > 0)
        )["trade_date"].to_list()
    )
    # Ranked signals start at rank 1, which is always within a positive route's
    # candidate scan. Reuse the compact candidate-date index instead of copying
    # the full ranking panel to derive unique signal dates.
    active_signal_days = sum(day in candidates for day in active_dates)
    empty_signal_days = len(active_dates) - active_signal_days
    total_commission = (
        float(trades["commission"].sum()) if not trades.is_empty() else 0.0
    )
    total_stamp_duty = (
        float(trades["stamp_duty"].sum()) if not trades.is_empty() else 0.0
    )
    mean_equity = daily["equity"].mean() if not daily.is_empty() else None
    average_equity = (
        float(mean_equity)
        if isinstance(mean_equity, (int, float))
        else settings.initial_cash
    )
    total_turnover = (
        float(trades["gross_value"].sum()) / average_equity
        if average_equity > 0 and not trades.is_empty()
        else 0.0
    )
    return {
        **portfolio.counters,
        "trade_count": trades.height,
        "initial_cash": settings.initial_cash,
        "final_equity": final_equity,
        "total_return": final_equity / settings.initial_cash - 1,
        "total_commission": total_commission,
        "total_stamp_duty": total_stamp_duty,
        "estimated_slippage_cost": _estimate_slippage_cost(trades, book, sessions),
        "total_turnover": total_turnover,
        "entry_regime_attribution": entry_regime_attribution(daily, trades),
        "active_signal_days": active_signal_days,
        "empty_signal_days": empty_signal_days,
        "factor_coverage_summary": factor_coverage_summary or {},
    }


class _IndustryLookup:
    """Point-in-time industry lookup with fallback to static stock_basic."""

    def __init__(
        self,
        stocks: pl.DataFrame | None,
        industry_history: pl.DataFrame | None,
    ) -> None:
        self._static: dict[str, str] = (
            {
                str(code): str(ind)
                for code, ind in stocks.select("ts_code", "industry_l1")
                .drop_nulls()
                .iter_rows()
                if str(ind) != ""
            }
            if stocks is not None and "industry_l1" in stocks.columns
            else {}
        )
        self._dates: dict[str, list[date]] = {}
        self._names: dict[str, list[str]] = {}
        if (
            industry_history is not None
            and not industry_history.is_empty()
            and {"ts_code", "effective_start", "industry_name"}.issubset(
                industry_history.columns
            )
        ):
            sort_cols = ["ts_code", "effective_start"]
            if "snapshot_version" in industry_history.columns:
                sort_cols.append("snapshot_version")
            valid_hist = (
                industry_history.filter(
                    pl.col("effective_start").is_not_null()
                    & pl.col("industry_name").is_not_null()
                    & (pl.col("industry_name").cast(pl.String) != "")
                )
                .sort(sort_cols)
                .unique(
                    subset=["ts_code", "effective_start"],
                    keep="last",
                    maintain_order=True,
                )
                .sort(["ts_code", "effective_start"])
                .select(
                    pl.col("ts_code").cast(pl.String),
                    pl.col("effective_start").cast(pl.Date),
                    pl.col("industry_name").cast(pl.String),
                )
            )
            for code, eff, name in valid_hist.iter_rows():
                if not isinstance(eff, date):
                    continue
                self._dates.setdefault(str(code), []).append(eff)
                self._names.setdefault(str(code), []).append(str(name))

    def resolve(self, code: str, as_of: date | None) -> str:
        dates = self._dates.get(code)
        if dates and as_of is not None:
            idx = bisect_right(dates, as_of) - 1
            if idx >= 0:
                return self._names[code][idx]
        return self._static.get(code, "")


def simulate_portfolio(
    market: pl.DataFrame,
    ranked: pl.DataFrame,
    plans: pl.DataFrame,
    sessions: Sequence[date],
    *,
    start: date,
    end: date,
    stocks: pl.DataFrame | None = None,
    settings: PortfolioSettings | None = None,
    factor_coverage_summary: FactorCoverageSummary | None = None,
    industry_history: pl.DataFrame | None = None,
) -> PortfolioResult:
    """Simulate opening orders from the immediately preceding in-window close."""
    settings = settings or PortfolioSettings()
    portfolio = _Portfolio(settings, settings.initial_cash)
    book = _QuoteBook(market)
    has_buffer = "sell_rank_buffer" in plans.columns
    has_branch = "branch" in plans.columns
    has_panic_flag = "is_panic_veto" in plans.columns
    optional_cols = (
        "max_position_weight",
        "max_industry_positions",
        "exit_mode",
        "max_holding_days",
        "stop_loss_pct",
        "trailing_stop_activate_pct",
        "trailing_stop_drawdown_pct",
        "is_panic_veto",
        "target_exposure",
        "exposure_mode",
        "exposure_deadband",
    )
    cols = ["trade_date", "confirmed_regime", "top_k"]
    if has_branch:
        cols.append("branch")
    if has_buffer:
        cols.append("sell_rank_buffer")
    cols.extend(col for col in optional_cols if col in plans.columns)
    route_plans: dict[date, _RouteSpec] = {}
    for row in plans.select(cols).iter_rows(named=True):
        day = row["trade_date"]
        regime = row["confirmed_regime"]
        slots = int(row["top_k"])
        route_key = row["branch"] if has_branch else regime
        buf = row["sell_rank_buffer"] if has_buffer else None
        sell_buffer = int(buf) if buf is not None and slots > 0 else slots
        exit_mode = str(row.get("exit_mode") or "rank")
        max_weight = row.get("max_position_weight")
        max_ind = row.get("max_industry_positions")
        max_hold = row.get("max_holding_days")
        stop_loss = row.get("stop_loss_pct")
        trail_act = row.get("trailing_stop_activate_pct")
        trail_dd = row.get("trailing_stop_drawdown_pct")
        target_exp = row.get("target_exposure")
        exp_mode = row.get("exposure_mode")
        exp_deadband = row.get("exposure_deadband")
        route_plans[day] = _RouteSpec(
            regime=regime,
            route_key=route_key,
            top_k=slots,
            sell_buffer=sell_buffer,
            max_position_weight=float(max_weight) if max_weight is not None else None,
            max_industry_positions=int(max_ind) if max_ind is not None else None,
            exit_mode=exit_mode,
            max_holding_days=int(max_hold) if max_hold is not None else None,
            stop_loss_pct=float(stop_loss) if stop_loss is not None else None,
            trailing_stop_activate_pct=float(trail_act)
            if trail_act is not None
            else None,
            trailing_stop_drawdown_pct=float(trail_dd)
            if trail_dd is not None
            else None,
            is_panic_veto=bool(row.get("is_panic_veto") or False),
            has_panic_flag=has_panic_flag,
            target_exposure=float(target_exp) if target_exp is not None else None,
            exposure_mode=str(exp_mode) if exp_mode is not None else None,
            exposure_deadband=float(exp_deadband)
            if exp_deadband is not None
            else 0.15,
        )
    top = max((spec.top_k for spec in route_plans.values()), default=0)
    max_buf = max((spec.sell_buffer for spec in route_plans.values()), default=0)
    has_ind_cap = any(
        spec.max_industry_positions is not None for spec in route_plans.values()
    )
    scan_depth = max(min(2 * top, top + 15), max_buf)
    if has_ind_cap:
        scan_depth = max(scan_depth, top * 4)
    candidates = _candidate_lists(ranked, scan_depth)
    delisted = (
        dict(stocks.select("ts_code", "delist_date").drop_nulls().iter_rows())
        if stocks is not None
        else {}
    )
    industry_lookup = _IndustryLookup(stocks, industry_history)
    last_rebalance: int | None = None
    last_route_key: str | None = None
    empty_spec = _RouteSpec(regime=None, route_key=None, top_k=0, sell_buffer=0)
    nav: list[tuple[object, ...]] = []
    for session, day in enumerate(sessions):
        if day < start or day > end:
            continue
        previous = (
            sessions[session - 1]
            if session and sessions[session - 1] >= start
            else None
        )
        full_route = route_plans.get(previous) if previous is not None else None
        if full_route is not None:
            spec = full_route
            route: tuple[str | None, int] | None = (spec.route_key, spec.top_k)
        else:
            spec = empty_spec
            route = None
        if spec.exposure_mode is None:
            can_rebalance = _should_rebalance(
                route, last_rebalance, last_route_key, session, settings
            )
        elif route is None:
            can_rebalance = False
        else:
            route_key, _ = route
            can_rebalance = (
                last_rebalance is None
                or (settings.rebalance_on_regime_change and route_key != last_route_key)
                or session - last_rebalance >= settings.rebalance_period_days
            )
        ranked_today = (
            candidates.get(previous, [])
            if previous is not None
            and (
                can_rebalance
                or (
                    spec.exposure_mode == "vol_slot"
                    and len(portfolio.holdings) > spec.top_k
                )
            )
            else []
        )
        quotes = _execute_session_orders(
            portfolio,
            book,
            delisted,
            session,
            day,
            previous,
            spec,
            can_rebalance,
            ranked_today,
            industry_lookup=(
                industry_lookup if spec.max_industry_positions is not None else None
            ),
        )
        if (
            not can_rebalance
            and spec.exposure_mode == "vol_slot"
            and previous is not None
            and len(portfolio.holdings) > spec.top_k
        ):
            rank_lookup = {code: rank for rank, code in ranked_today}
            trimmable = [
                (-rank_lookup.get(ticker, 10**9), ticker)
                for ticker, held in portfolio.holdings.items()
                if not held.pending_sell
                and held.bought != day
                and not (ticker in delisted and delisted[ticker] <= day)
            ]
            trimmable.sort()
            excess = len(portfolio.holdings) - spec.top_k
            for _, ticker in trimmable[:excess]:
                portfolio.sell_open(
                    day, previous, ticker, quotes[ticker], "RISK_TRIM"
                )
        if (
            spec.exposure_mode == "vol_prop"
            and spec.target_exposure is not None
            and previous is not None
            and portfolio.holdings
        ):
            mark_values: dict[str, float] = {}
            for ticker, held in portfolio.holdings.items():
                if ticker not in quotes:
                    quotes[ticker] = book.get(ticker, session)
                quote = quotes[ticker]
                mark = quote.mark(quote.open) if quote is not None else None
                mark_values[ticker] = held.shares * (
                    mark if mark is not None else held.last_close
                )
            open_mv = fsum(mark_values.values())
            open_eq = portfolio.cash + open_mv
            cur_exp = open_mv / open_eq if open_eq > 0 else 0.0
            if cur_exp - spec.target_exposure > spec.exposure_deadband and cur_exp > 0:
                trim_ratio = (cur_exp - spec.target_exposure) / cur_exp
                for ticker in list(portfolio.holdings.keys()):
                    portfolio.sell_partial_open(
                        day,
                        previous,
                        ticker,
                        quotes[ticker],
                        trim_ratio,
                        "RISK_TRIM",
                    )
        if can_rebalance and previous is not None:
            last_rebalance = session
        if full_route is not None:
            last_route_key = full_route.route_key
        market_value = portfolio.close_day(day, previous, quotes, delisted)
        equity = portfolio.cash + market_value
        nav.append(
            (
                day,
                previous,
                spec.regime,
                portfolio.cash,
                market_value,
                equity,
                equity / settings.initial_cash,
                len(portfolio.holdings),
                sum(held.pending_sell for held in portfolio.holdings.values()),
            )
        )

    daily = pl.DataFrame(nav, schema=_NAV_SCHEMA, orient="row")
    trades = pl.DataFrame(portfolio.trades, schema=_TRADE_SCHEMA, orient="row")
    audit = _build_portfolio_audit(
        portfolio,
        daily,
        trades,
        plans,
        candidates,
        book,
        sessions,
        settings,
        start,
        end,
        factor_coverage_summary,
    )
    return PortfolioResult(daily, trades, audit)


def _buy_candidates(
    portfolio: _Portfolio,
    book: _QuoteBook,
    quotes: dict[str, _Quote | None],
    candidates: list[tuple[int, str]],
    delisted: dict[str, date],
    session: int,
    day: date,
    previous: date,
    limit: int,
    *,
    max_position_weight: float | None = None,
    max_industry_positions: int | None = None,
    industry_lookup: _IndustryLookup | None = None,
    exclude_tickers: set[str] | None = None,
    spec: _RouteSpec | None = None,
) -> None:
    values = []
    for ticker, held in portfolio.holdings.items():
        quote = quotes[ticker]
        mark = quote.mark(quote.open) if quote is not None else None
        values.append(held.shares * (mark if mark is not None else held.last_close))
    equity = portfolio.cash + fsum(values)
    per_slot = equity / limit
    if max_position_weight is not None:
        per_slot = min(per_slot, equity * max_position_weight)
    budget = min(portfolio.cash / (limit - len(portfolio.holdings)), per_slot)
    scan = (
        max(min(2 * limit, limit + 15), limit * 4)
        if max_industry_positions is not None
        else min(2 * limit, limit + 15)
    )
    excluded = exclude_tickers or set()
    ind_counts: dict[str, int] = {}
    if max_industry_positions is not None and industry_lookup is not None:
        for held_ticker in portfolio.holdings:
            ind = industry_lookup.resolve(held_ticker, previous)
            if ind:
                ind_counts[ind] = ind_counts.get(ind, 0) + 1
    for rank, ticker in candidates:
        if rank > scan or len(portfolio.holdings) == limit or portfolio.cash <= 0:
            break
        if (
            ticker in portfolio.holdings
            or ticker in excluded
            or (ticker in delisted and delisted[ticker] <= day)
        ):
            continue
        ind = (
            industry_lookup.resolve(ticker, previous)
            if max_industry_positions is not None and industry_lookup is not None
            else ""
        )
        if (
            max_industry_positions is not None
            and ind
            and ind_counts.get(ind, 0) >= max_industry_positions
        ):
            continue
        if ticker not in quotes:
            quotes[ticker] = book.get(ticker, session)
        before_count = len(portfolio.holdings)
        portfolio.buy_open(
            day, previous, ticker, rank, quotes[ticker], budget, session, spec
        )
        if (
            max_industry_positions is not None
            and ind
            and len(portfolio.holdings) > before_count
        ):
            ind_counts[ind] = ind_counts.get(ind, 0) + 1
