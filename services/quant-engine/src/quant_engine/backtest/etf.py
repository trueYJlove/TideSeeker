"""Strictly causal cross-asset ETF risk-parity/equal-weight engine."""

from __future__ import annotations

import bisect
import math
import statistics
from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

import polars as pl

from quant_engine.backtest.portfolio import (
    _NAV_SCHEMA,
    _TRADE_SCHEMA,
    PortfolioAudit,
    PortfolioResult,
    PortfolioSettings,
    entry_regime_attribution,
)
from quant_engine.backtest.quantile import _OUTPUT as _QUANTILE_SCHEMA
from quant_engine.data.store import SnapshotReader
from quant_engine.regime.classifier import MarketRegime
from quant_engine.strategy.schema import EtfAllocationConfig, StrategyConfig

if TYPE_CHECKING:
    from quant_engine.backtest.run import ValidationResult
    from quant_engine.strategy.router import DailyScreen

_LIMIT_EPSILON = 1e-4


def _round_etf_limit(pre_close: float, multiplier: float) -> float:
    return float(
        (Decimal(str(pre_close)) * Decimal(str(multiplier))).quantize(
            Decimal("0.001"), rounding=ROUND_HALF_UP
        )
    )


def _cap_weights(raw: dict[str, float], max_w: float) -> dict[str, float]:
    """Iteratively cap weights at max_w and redistribute excess proportionally."""
    keys = list(raw.keys())
    if not keys:
        return {}
    if max_w * len(keys) < 1.0 - 1e-9:
        return {k: 1.0 / len(keys) for k in keys}
    total = sum(raw.values())
    if total <= 0:
        return {k: 1.0 / len(keys) for k in keys}
    weights = {k: v / total for k, v in raw.items()}
    locked: set[str] = set()
    for _ in range(len(keys) + 2):
        over = [k for k in keys if k not in locked and weights[k] > max_w + 1e-12]
        if not over:
            break
        for k in over:
            locked.add(k)
            weights[k] = max_w
        rem = 1.0 - sum(weights[k] for k in locked)
        free = [k for k in keys if k not in locked]
        free_sum = sum(weights[k] for k in free)
        if not free or free_sum <= 0:
            break
        for k in free:
            weights[k] = weights[k] / free_sum * rem
    norm = sum(weights.values())
    return {k: v / norm for k, v in weights.items()} if norm > 0 else {}


class _EtfBook:
    """In-memory, strictly causal index of adjusted ETF OHLCV quotes."""

    def __init__(self, etf_bars: pl.DataFrame) -> None:
        self._quotes: dict[
            str, dict[date, tuple[float, float, float, float, float, float]]
        ] = {}
        self._series: dict[str, tuple[list[date], list[float]]] = {}
        if etf_bars.is_empty():
            return
        ordered = etf_bars.sort("ts_code", "trade_date").with_columns(
            adj_close=pl.col("close") * pl.col("adj_factor"),
        )
        ordered = ordered.with_columns(
            prev_adj_close=pl.col("adj_close").shift(1).over("ts_code")
        ).with_columns(
            eff_pre_close=pl.when(pl.col("prev_adj_close").is_not_null())
            .then(pl.col("prev_adj_close") / pl.col("adj_factor"))
            .otherwise(pl.col("open"))
        )
        for code in ordered["ts_code"].unique().sort().to_list():
            sub = ordered.filter(pl.col("ts_code") == code)
            dmap: dict[date, tuple[float, float, float, float, float, float]] = {}
            dlist: list[date] = []
            clist: list[float] = []
            for row in sub.select(
                "trade_date",
                "open",
                "close",
                "adj_factor",
                "volume",
                "eff_pre_close",
                "adj_close",
            ).iter_rows():
                dt, open_p, close_p, af, vol, eff_pc, adj_c = row
                if (
                    open_p is None
                    or close_p is None
                    or af is None
                    or vol is None
                    or eff_pc is None
                    or adj_c is None
                ):
                    continue
                if open_p <= 0 or close_p <= 0 or af <= 0:
                    continue
                dmap[dt] = (
                    float(open_p),
                    float(close_p),
                    float(af),
                    float(vol),
                    float(eff_pc),
                    float(adj_c),
                )
                dlist.append(dt)
                clist.append(float(adj_c))
            self._quotes[str(code)] = dmap
            self._series[str(code)] = (dlist, clist)

    def get(
        self, code: str, dt: date
    ) -> tuple[float, float, float, float, float, float] | None:
        return self._quotes.get(code, {}).get(dt)

    def trailing_closes(self, code: str, dt: date, count: int) -> list[float]:
        dlist, clist = self._series.get(code, ([], []))
        if not dlist:
            return []
        idx = bisect.bisect_right(dlist, dt)
        if idx == 0:
            return []
        return clist[max(0, idx - count) : idx]


def _annualized_vol(closes: list[float], window: int) -> float | None:
    if len(closes) < window + 1:
        return None
    sub = closes[-(window + 1) :]
    rets = [
        sub[i] / sub[i - 1] - 1.0
        for i in range(1, len(sub))
        if sub[i - 1] > 0 and math.isfinite(sub[i] / sub[i - 1])
    ]
    if len(rets) < window:
        return None
    sd = statistics.stdev(rets)
    return sd * math.sqrt(252.0) if sd > 1e-8 else None


def _weights_from_book(
    book: _EtfBook, alloc: EtfAllocationConfig, day: date
) -> list[dict[str, object]]:
    avail: list[str] = []
    vols: dict[str, float | None] = {}
    for symbol in alloc.symbols:
        quote = book.get(symbol, day)
        if quote is None or quote[1] <= 0 or quote[2] <= 0 or quote[3] <= 0:
            continue
        avail.append(symbol)
        closes = book.trailing_closes(symbol, day, alloc.vol_window_days + 5)
        vols[symbol] = _annualized_vol(closes, alloc.vol_window_days)
    if not avail:
        return []
    if alloc.mode == "equal_weight":
        weights = {symbol: 1.0 / len(avail) for symbol in avail}
    else:
        inv: dict[str, float] = {}
        for symbol in avail:
            vol = vols[symbol]
            if vol is not None and vol > 0:
                inv[symbol] = 1.0 / vol
        if not inv:
            weights = {symbol: 1.0 / len(avail) for symbol in avail}
        else:
            weights = _cap_weights(inv, alloc.max_weight)
    ordered = sorted(
        weights.items(),
        key=lambda item: (-item[1], item[0]),
    )
    rows: list[dict[str, object]] = []
    for rank_no, (symbol, weight) in enumerate(ordered, start=1):
        vol_val = vols.get(symbol)
        score = round(weight * 100.0, 2)
        rows.append(
            {
                "ts_code": symbol,
                "rank_no": rank_no,
                "target_weight": weight,
                "total_score": score,
                "vol_annualized": vol_val,
                "raw_vol_20d": vol_val,
                "pct_vol_20d": weight,
                "contrib_vol_20d": score,
            }
        )
    return rows


def compute_etf_weights(
    etf_bars: pl.DataFrame, alloc: EtfAllocationConfig, day: date
) -> list[dict[str, object]]:
    """Compute strictly causal ETF target weights using only quotes on or before day."""
    book = _EtfBook(etf_bars.filter(pl.col("trade_date") <= day))
    return _weights_from_book(book, alloc, day)


def _ranking_frame(rows: list[dict[str, object]]) -> pl.DataFrame:
    schema = {
        "ts_code": pl.String,
        "rank_no": pl.Int32,
        "target_weight": pl.Float64,
        "total_score": pl.Float64,
        "raw_vol_20d": pl.Float64,
        "pct_vol_20d": pl.Float64,
        "contrib_vol_20d": pl.Float64,
    }
    if not rows:
        return pl.DataFrame(schema=schema)
    return pl.DataFrame(
        [
            {
                "ts_code": r["ts_code"],
                "rank_no": r["rank_no"],
                "target_weight": r["target_weight"],
                "total_score": r["total_score"],
                "raw_vol_20d": r["raw_vol_20d"],
                "pct_vol_20d": r["pct_vol_20d"],
                "contrib_vol_20d": r["contrib_vol_20d"],
            }
            for r in rows
        ],
        schema=schema,
    )


def screen_etf_snapshot(
    read: SnapshotReader,
    strategy: StrategyConfig,
    day: date,
    *,
    manual_override: MarketRegime | str | None = None,
) -> DailyScreen:
    """Produce a DailyScreen for a cross-asset ETF allocation strategy."""
    from quant_engine.strategy.router import DailyScreen, RouteDecision

    alloc = strategy.etf_allocation
    assert alloc is not None
    etf_bars = (
        read.scan("etf_bars", end=day)
        .filter(pl.col("ts_code").is_in(alloc.symbols))
        .collect()
    )
    regimes = (
        read.scan("market_regime_daily")
        .filter(pl.col("trade_date") == day)
        .select("confirmed_regime")
        .collect()
    )
    auto_raw = regimes.item(0, "confirmed_regime") if not regimes.is_empty() else None
    auto_regime = (
        MarketRegime(auto_raw) if auto_raw is not None else MarketRegime.OSC_LARGE
    )
    effective = (
        MarketRegime(manual_override) if manual_override is not None else auto_regime
    )
    branch_name = strategy.routes[effective.value]
    sub = strategy.sub_strategies[branch_name]
    rows = compute_etf_weights(etf_bars, alloc, day)
    ranking = _ranking_frame(rows)
    decision = RouteDecision(
        auto_regime=auto_regime,
        effective_regime=effective,
        is_manual_override=manual_override is not None,
        active_sub_strategy=branch_name,
        sub_strategy=sub,
        target_exposure=1.0 if rows else 0.0,
        market_vol_20d=None,
    )
    return DailyScreen(route=decision, ranking=ranking)


def _commission(gross: float, settings: PortfolioSettings) -> float:
    return (
        max(gross * settings.commission_rate, settings.minimum_commission)
        if gross > 0
        else 0.0
    )


def _plan_orders(
    book: _EtfBook,
    holdings: dict[str, tuple[float, date]],
    last_adj_close: dict[str, float],
    target_w: dict[str, float],
    day: date,
    cash: float,
    deadband: float,
    counters: dict[str, int],
) -> tuple[list[tuple[str, float, bool]], list[tuple[str, float]]]:
    cur_val: dict[str, float] = {}
    for code, (adj_sh, _bought) in holdings.items():
        quote = book.get(code, day)
        px = (
            quote[0] * quote[2]
            if (quote is not None and quote[0] > 0 and quote[3] > 0)
            else last_adj_close.get(code, 0.0)
        )
        cur_val[code] = adj_sh * px
    est_eq = cash + sum(cur_val.values())
    sells: list[tuple[str, float, bool]] = []
    buys: list[tuple[str, float]] = []
    for code in sorted(set(holdings.keys()) | set(target_w.keys())):
        tw = target_w.get(code, 0.0)
        cw = cur_val.get(code, 0.0) / est_eq if est_eq > 0 else 0.0
        diff = tw - cw
        if tw == 0.0 and code in holdings:
            sells.append((code, holdings[code][0], True))
        elif diff < -deadband and code in holdings:
            quote = book.get(code, day)
            if quote is not None and quote[0] > 0 and quote[3] > 0:
                adj_open = quote[0] * quote[2]
                sell_sh = min(holdings[code][0], abs(diff) * est_eq / adj_open)
                sells.append((code, sell_sh, False))
            else:
                counters["blocked_sell_suspended"] += 1
        elif diff > deadband:
            buys.append((code, diff * est_eq))
    return sells, buys


def _execute_sell(
    code: str,
    req_adj_sh: float,
    force_full: bool,
    day: date,
    sig_day: date,
    book: _EtfBook,
    holdings: dict[str, tuple[float, date]],
    rank_map: dict[str, int],
    settings: PortfolioSettings,
    counters: dict[str, int],
    trades: list[tuple[object, ...]],
) -> float:
    adj_held, bought = holdings[code]
    if bought == day:
        counters["blocked_sell_t_plus_1"] += 1
        return 0.0
    quote = book.get(code, day)
    if quote is None or quote[0] <= 0 or quote[3] <= 0:
        counters["blocked_sell_suspended"] += 1
        return 0.0
    raw_open, _close_p, af, _vol, eff_pc, _adj_c = quote
    if raw_open <= _round_etf_limit(eff_pc, 0.90) + _LIMIT_EPSILON:
        counters["blocked_sell_limit_down"] += 1
        return 0.0
    is_full = force_full or req_adj_sh >= adj_held * 0.999
    sell_adj = adj_held if is_full else req_adj_sh
    if settings.lot_size_100 and not is_full:
        raw_lots = math.floor(sell_adj * af / 100.0)
        total_lots = math.floor(adj_held * af / 100.0 + 1e-6)
        if raw_lots <= 0:
            return 0.0
        if raw_lots >= total_lots:
            sell_adj = adj_held
            is_full = True
        else:
            sell_adj = raw_lots * 100.0 / af
    slip = settings.slippage_bps / 10_000.0
    fill_adj = raw_open * af * (1.0 - slip)
    gross = sell_adj * fill_adj
    comm = _commission(gross, settings)
    tax = gross * settings.stamp_duty_rate
    cash_change = gross - comm - tax
    trades.append(
        (
            day,
            sig_day,
            code,
            "SELL",
            "rebalance_exit" if is_full else "rebalance_trim",
            rank_map.get(code),
            sell_adj,
            raw_open,
            fill_adj,
            gross,
            comm,
            tax,
            cash_change,
        )
    )
    if is_full or adj_held - sell_adj <= 1e-6:
        holdings.pop(code, None)
    else:
        holdings[code] = (adj_held - sell_adj, bought)
    return cash_change


def _execute_buy(
    code: str,
    budget: float,
    cash: float,
    day: date,
    sig_day: date,
    book: _EtfBook,
    holdings: dict[str, tuple[float, date]],
    rank_map: dict[str, int],
    settings: PortfolioSettings,
    counters: dict[str, int],
    trades: list[tuple[object, ...]],
) -> float:
    quote = book.get(code, day)
    if quote is None or quote[0] <= 0 or quote[3] <= 0:
        counters["blocked_buy_suspended"] += 1
        return 0.0
    raw_open, _close_p, af, _vol, eff_pc, _adj_c = quote
    if raw_open >= _round_etf_limit(eff_pc, 1.10) - _LIMIT_EPSILON:
        counters["blocked_buy_limit_up"] += 1
        return 0.0
    use_cash = min(budget, cash)
    if use_cash <= settings.minimum_commission:
        return 0.0
    slip = settings.slippage_bps / 10_000.0
    fill_adj = raw_open * af * (1.0 + slip)
    est_comm = max(use_cash * settings.commission_rate, settings.minimum_commission)
    avail_cash = max(0.0, use_cash - est_comm)
    if settings.lot_size_100:
        raw_px = raw_open * (1.0 + slip)
        lots = math.floor(avail_cash / (raw_px * 100.0))
        if lots <= 0:
            return 0.0
        raw_qty = lots * 100.0
        adj_qty = raw_qty / af
        gross = raw_qty * raw_px
        comm = _commission(gross, settings)
        while lots > 0 and gross + comm > cash:
            lots -= 1
            raw_qty = lots * 100.0
            adj_qty = raw_qty / af
            gross = raw_qty * raw_px
            comm = _commission(gross, settings)
        if lots <= 0:
            return 0.0
    else:
        adj_qty = avail_cash / fill_adj
        gross = adj_qty * fill_adj
        comm = _commission(gross, settings)
        if gross + comm > cash:
            adj_qty = max(0.0, (cash - comm) / fill_adj)
            gross = adj_qty * fill_adj
    if adj_qty <= 0 or gross <= 0:
        return 0.0
    cash_change = -(gross + comm)
    prev_sh = holdings[code][0] if code in holdings else 0.0
    holdings[code] = (prev_sh + adj_qty, day)
    trades.append(
        (
            day,
            sig_day,
            code,
            "BUY",
            "rebalance_entry",
            rank_map.get(code),
            adj_qty,
            raw_open,
            fill_adj,
            gross,
            comm,
            0.0,
            cash_change,
        )
    )
    return cash_change


def _estimate_etf_slippage_cost(trades: pl.DataFrame, book: _EtfBook) -> float:
    if trades.is_empty():
        return 0.0
    cost = 0.0
    for code, trade_day, opening, fill, shares in trades.select(
        "ts_code", "trade_date", "raw_open", "fill_price", "adj_shares"
    ).iter_rows():
        if opening is None or not isinstance(trade_day, date):
            continue
        quote = book.get(str(code), trade_day)
        if quote is None:
            continue
        af = quote[2]
        if af <= 0:
            continue
        cost += abs(float(fill) - float(opening) * af) * float(shares)
    return cost


def simulate_etf_portfolio(
    etf_bars: pl.DataFrame,
    sessions: Sequence[date],
    strategy: StrategyConfig,
    *,
    start: date,
    end: date,
    settings: PortfolioSettings,
    regimes: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame, ValidationResult]:
    """Run a strictly causal T-close -> T+1-open ETF portfolio simulation."""
    from quant_engine.backtest.run import ValidationResult

    alloc = strategy.etf_allocation
    assert alloc is not None
    eval_days = sorted({day for day in sessions if start <= day <= end})
    rank_schema = {
        "ts_code": pl.String,
        "trade_date": pl.Date,
        "rank_no": pl.Int32,
        "total_score": pl.Float64,
    }
    if not eval_days:
        empty_audit: PortfolioAudit = {
            "initial_cash": settings.initial_cash,
            "final_equity": settings.initial_cash,
            "total_return": 0.0,
            "total_commission": 0.0,
            "total_stamp_duty": 0.0,
            "estimated_slippage_cost": 0.0,
            "total_turnover": 0.0,
            "trade_count": 0,
            "active_signal_days": 0,
            "empty_signal_days": 0,
            "factor_coverage_summary": {},
            "entry_regime_attribution": {},
        }
        return (
            pl.DataFrame(schema=rank_schema),
            ValidationResult(
                pl.DataFrame(schema=_QUANTILE_SCHEMA),
                PortfolioResult(
                    pl.DataFrame(schema=_NAV_SCHEMA),
                    pl.DataFrame(schema=_TRADE_SCHEMA),
                    empty_audit,
                ),
            ),
        )

    book = _EtfBook(etf_bars.filter(pl.col("ts_code").is_in(alloc.symbols)))
    regime_map: dict[date, str] = {}
    if regimes is not None and not regimes.is_empty():
        for d, r in regimes.select("trade_date", "confirmed_regime").iter_rows():
            if isinstance(d, date) and r is not None:
                regime_map[d] = str(r)

    cash = settings.initial_cash
    holdings: dict[str, tuple[float, date]] = {}
    last_adj_close: dict[str, float] = {}
    pending_target: tuple[date, dict[str, float], dict[str, int]] | None = None
    counters: dict[str, int] = dict.fromkeys(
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
    trades: list[tuple[object, ...]] = []
    nav_rows: list[tuple[object, ...]] = []
    rank_rows: list[tuple[object, ...]] = []
    last_signal_day: date | None = None
    active_signal_days = 0
    empty_signal_days = 0

    for idx, day in enumerate(eval_days):
        if pending_target is not None:
            sig_day, target_w, rank_map = pending_target
            pending_target = None
            sells, buys = _plan_orders(
                book,
                holdings,
                last_adj_close,
                target_w,
                day,
                cash,
                alloc.rebalance_deadband,
                counters,
            )
            for code, req_adj_sh, force_full in sells:
                cash += _execute_sell(
                    code,
                    req_adj_sh,
                    force_full,
                    day,
                    sig_day,
                    book,
                    holdings,
                    rank_map,
                    settings,
                    counters,
                    trades,
                )
            for code, budget in buys:
                cash += _execute_buy(
                    code,
                    budget,
                    cash,
                    day,
                    sig_day,
                    book,
                    holdings,
                    rank_map,
                    settings,
                    counters,
                    trades,
                )

        mv = 0.0
        for code, (adj_sh, _bought) in holdings.items():
            quote = book.get(code, day)
            if quote is not None and quote[1] > 0 and quote[3] > 0:
                last_adj_close[code] = quote[5]
            mv += adj_sh * last_adj_close.get(code, 0.0)
        equity = cash + mv
        nav_rows.append(
            (
                day,
                last_signal_day,
                regime_map.get(day, MarketRegime.OSC_LARGE.value),
                cash,
                mv,
                equity,
                equity / settings.initial_cash,
                len(holdings),
                0,
            )
        )

        if idx % settings.rebalance_period_days == 0:
            rows = _weights_from_book(book, alloc, day)
            if rows:
                active_signal_days += 1
            else:
                empty_signal_days += 1
            rank_rows.extend(
                (
                    str(r["ts_code"]),
                    day,
                    int(str(r["rank_no"])),
                    float(str(r["total_score"])),
                )
                for r in rows
            )
            if idx < len(eval_days) - 1 and rows:
                target_w = {
                    str(r["ts_code"]): float(str(r["target_weight"])) for r in rows
                }
                rank_map = {str(r["ts_code"]): int(str(r["rank_no"])) for r in rows}
                pending_target = (day, target_w, rank_map)
                last_signal_day = day

    daily_nav = pl.DataFrame(nav_rows, schema=_NAV_SCHEMA, orient="row")
    trade_frame = (
        pl.DataFrame(trades, schema=_TRADE_SCHEMA, orient="row")
        if trades
        else pl.DataFrame(schema=_TRADE_SCHEMA)
    )
    ranking = (
        pl.DataFrame(rank_rows, schema=rank_schema, orient="row")
        if rank_rows
        else pl.DataFrame(schema=rank_schema)
    )
    final_equity = (
        float(daily_nav["equity"][-1])
        if not daily_nav.is_empty()
        else settings.initial_cash
    )
    total_commission = (
        float(trade_frame["commission"].sum()) if not trade_frame.is_empty() else 0.0
    )
    total_stamp_duty = (
        float(trade_frame["stamp_duty"].sum()) if not trade_frame.is_empty() else 0.0
    )
    mean_equity = daily_nav["equity"].mean() if not daily_nav.is_empty() else None
    average_equity = (
        float(mean_equity)
        if isinstance(mean_equity, (int, float))
        else settings.initial_cash
    )
    total_turnover = (
        float(trade_frame["gross_value"].sum()) / average_equity
        if average_equity > 0 and not trade_frame.is_empty()
        else 0.0
    )
    audit: PortfolioAudit = {
        **counters,
        "trade_count": len(trades),
        "initial_cash": settings.initial_cash,
        "final_equity": final_equity,
        "total_return": final_equity / settings.initial_cash - 1.0,
        "total_commission": total_commission,
        "total_stamp_duty": total_stamp_duty,
        "estimated_slippage_cost": _estimate_etf_slippage_cost(trade_frame, book),
        "total_turnover": total_turnover,
        "active_signal_days": active_signal_days,
        "empty_signal_days": empty_signal_days,
        "factor_coverage_summary": {},
        "entry_regime_attribution": entry_regime_attribution(daily_nav, trade_frame),
    }
    return ranking, ValidationResult(
        pl.DataFrame(schema=_QUANTILE_SCHEMA),
        PortfolioResult(daily_nav, trade_frame, audit),
    )
