"""Strictly-causal post-close advisory evaluation for open manual holdings."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from math import isfinite
from typing import Literal

import polars as pl

from quant_engine.backtest.labels import LIMIT_EPSILON
from quant_engine.backtest.portfolio import rebalance_interval
from quant_engine.data.store import SnapshotReader
from quant_engine.strategy.router import DailyScreen
from quant_engine.strategy.schema import StrategyConfig

AdvisoryAction = Literal["SELL", "TRIM", "WATCH", "HOLD"]

_ACTION_ORDER: dict[str, int] = {
    "SELL": 0,
    "TRIM": 1,
    "WATCH": 2,
    "HOLD": 3,
}


def _positive_float(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = float(value)
        if isfinite(parsed) and parsed > 0:
            return parsed
    return None


def _finite_float(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = float(value)
        if isfinite(parsed):
            return parsed
    return None


def _as_date(value: object) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _filters_out_st(strategy: StrategyConfig, branch_name: str | None) -> bool:
    rules = (
        strategy.branch_filters(branch_name)
        if branch_name is not None and branch_name in strategy.sub_strategies
        else list(strategy.universe_filters)
    )
    return any(
        rule.field == "is_st" and rule.op == "eq" and rule.value is False
        for rule in rules
    )


def evaluate_open_holdings(
    read: SnapshotReader,
    strategy: StrategyConfig,
    screen: DailyScreen | None,
    day: date,
    open_trades: Sequence[Mapping[str, object]],
) -> list[dict[str, object]]:
    """Evaluate open journal holdings strictly using data on or before ``day``."""
    if not open_trades:
        return []

    codes = sorted({str(trade["ts_code"]) for trade in open_trades})
    entry_dates = [_as_date(trade["entry_date"]) for trade in open_trades]
    min_entry_date = min(entry_dates)

    calendar_dates = (
        read.scan("trade_calendar", end=day)
        .filter(pl.col("trade_date") > min_entry_date)
        .select("trade_date")
        .collect()
        .get_column("trade_date")
        .to_list()
    )
    calendar_dates = sorted(
        d for d in calendar_dates if isinstance(d, date) and d <= day
    )

    stock_basic = (
        read.scan("stock_basic")
        .filter(pl.col("ts_code").is_in(codes))
        .select("ts_code", "name", "industry_l1")
        .collect()
    )
    references: dict[str, dict[str, object]] = {
        str(row["ts_code"]): row for row in stock_basic.iter_rows(named=True)
    }

    bars = (
        read.scan("daily_bars", start=min_entry_date, end=day)
        .filter(pl.col("ts_code").is_in(codes))
        .select(
            "ts_code",
            "trade_date",
            "close",
            "adj_factor",
            "down_limit",
            "is_suspended",
            "is_st",
        )
        .sort(["ts_code", "trade_date"])
        .collect()
    )
    bars_by_code: dict[str, list[dict[str, object]]] = {}
    for row in bars.iter_rows(named=True):
        bars_by_code.setdefault(str(row["ts_code"]), []).append(row)

    rank_lookup: dict[str, tuple[int, float | None]] = {}
    if screen is not None and not screen.ranking.is_empty():
        has_score = "total_score" in screen.ranking.columns
        cols = ["ts_code", "rank_no", *(["total_score"] if has_score else [])]
        for row in screen.ranking.select(cols).iter_rows(named=True):
            rank_val = row["rank_no"]
            if rank_val is None:
                continue
            score_val = _finite_float(row.get("total_score")) if has_score else None
            rank_lookup[str(row["ts_code"])] = (int(rank_val), score_val)

    decision = screen.route if screen is not None else None
    sub = decision.sub_strategy if decision is not None else None
    branch_name = decision.active_sub_strategy if decision is not None else None
    filters_st = _filters_out_st(strategy, branch_name)
    rebalance_days = rebalance_interval(strategy.id)
    sell_rank_buffer = (
        sub.sell_rank_buffer if sub.sell_rank_buffer is not None else sub.top_k
    ) if sub is not None else None
    exposure_mode = (
        strategy.exposure_overlay.mode
        if strategy.exposure_overlay is not None
        else None
    )
    target_exposure = decision.target_exposure if decision is not None else None

    records: list[dict[str, object]] = []
    for trade in open_trades:
        trade_id = int(trade["id"])  # type: ignore[call-overload]
        ts_code = str(trade["ts_code"])
        entry_date = _as_date(trade["entry_date"])
        entry_price = float(trade["entry_price"])  # type: ignore[arg-type]
        entry_shares = int(trade["entry_shares"])  # type: ignore[call-overload]
        linked_strategy = trade.get("linked_strategy_id")
        strategy_linked = linked_strategy == strategy.id

        holding_days = sum(1 for d in calendar_dates if entry_date < d <= day)
        is_rebalance_due = holding_days >= rebalance_days

        code_bars = [
            b
            for b in bars_by_code.get(ts_code, [])
            if isinstance(b["trade_date"], date)
            and entry_date <= b["trade_date"] <= day
        ]
        bar_on_day = next(
            (b for b in reversed(code_bars) if b["trade_date"] == day),
            None,
        )
        bar_on_entry = next(
            (b for b in code_bars if b["trade_date"] == entry_date),
            None,
        )
        latest_valid_bar = next(
            (b for b in reversed(code_bars) if _positive_float(b["close"]) is not None),
            None,
        )

        current_close = (
            _positive_float(bar_on_day["close"])
            if bar_on_day is not None
            else None
        )
        if current_close is None and latest_valid_bar is not None:
            current_close = _positive_float(latest_valid_bar["close"])

        is_suspended = (
            bool(bar_on_day["is_suspended"]) if bar_on_day is not None else False
        )
        is_st = bool(bar_on_day["is_st"]) if bar_on_day is not None else False
        down_limit = (
            _positive_float(bar_on_day["down_limit"])
            if bar_on_day is not None
            else None
        )
        close_on_day = (
            _positive_float(bar_on_day["close"]) if bar_on_day is not None else None
        )
        is_limit_down = (
            not is_suspended
            and close_on_day is not None
            and down_limit is not None
            and close_on_day <= down_limit + LIMIT_EPSILON
        )

        entry_adj = (
            _positive_float(bar_on_entry["adj_factor"])
            if bar_on_entry is not None
            else None
        )
        cur_adj_bar = bar_on_day if bar_on_day is not None else latest_valid_bar
        cur_adj = (
            _positive_float(cur_adj_bar["adj_factor"])
            if cur_adj_bar is not None
            else None
        )
        unrealized_return_pct: float | None = None
        if current_close is not None and entry_price > 0:
            if entry_adj is not None and cur_adj is not None:
                unrealized_return_pct = (current_close * cur_adj) / (
                    entry_price * entry_adj
                ) - 1.0
            else:
                unrealized_return_pct = current_close / entry_price - 1.0

        peak_return_from_entry: float | None = None
        drawdown_from_peak: float | None = None
        if current_close is not None and entry_price > 0:
            if entry_adj is not None and cur_adj is not None:
                adj_series = [
                    c * a
                    for b in code_bars
                    if (c := _positive_float(b["close"])) is not None
                    and (a := _positive_float(b["adj_factor"])) is not None
                ]
                if adj_series:
                    peak_adj = max(adj_series)
                    cur_adj_px = current_close * cur_adj
                    entry_adj_px = entry_price * entry_adj
                    peak_return_from_entry = peak_adj / entry_adj_px - 1.0
                    if peak_adj > 0:
                        drawdown_from_peak = 1.0 - cur_adj_px / peak_adj
            else:
                raw_series = [
                    c
                    for b in code_bars
                    if (c := _positive_float(b["close"])) is not None
                ]
                if raw_series:
                    peak_raw = max(raw_series)
                    peak_return_from_entry = peak_raw / entry_price - 1.0
                    if peak_raw > 0:
                        drawdown_from_peak = 1.0 - current_close / peak_raw

        rank_info = rank_lookup.get(ts_code)
        current_rank = rank_info[0] if rank_info is not None else None
        current_score = rank_info[1] if rank_info is not None else None

        risk_warnings: list[str] = []
        if is_suspended:
            risk_warnings.append("SUSPENDED")
        if is_limit_down:
            risk_warnings.append("LIMIT_DOWN")
        if is_st:
            risk_warnings.append("ST")

        ref = references.get(ts_code, {})
        records.append(
            {
                "trade_id": trade_id,
                "ts_code": ts_code,
                "name": ref.get("name"),
                "industry_l1": ref.get("industry_l1"),
                "entry_date": entry_date,
                "entry_price": entry_price,
                "entry_shares": entry_shares,
                "holding_trading_days": holding_days,
                "rebalance_period_days": rebalance_days,
                "is_rebalance_due": is_rebalance_due,
                "current_close": current_close,
                "unrealized_return_pct": unrealized_return_pct,
                "current_rank": current_rank,
                "current_score": current_score,
                "sell_rank_buffer": sell_rank_buffer,
                "action": "HOLD",
                "reason_code": "HOLD_IN_BUFFER",
                "reason_text": "",
                "risk_warnings": risk_warnings,
                "strategy_linked": strategy_linked,
                "_is_st": is_st,
                "_peak_gain": peak_return_from_entry,
                "_dd_from_peak": drawdown_from_peak,
            }
        )

    # Pass 1: per-position hard exits aligned with portfolio.py.
    for item in records:
        holding_days = int(item["holding_trading_days"])  # type: ignore[call-overload]
        unrealized = _finite_float(item["unrealized_return_pct"])
        raw_rank = item["current_rank"]
        current_rank = raw_rank if isinstance(raw_rank, int) else None
        peak_gain = _finite_float(item["_peak_gain"])
        dd_from_peak = _finite_float(item["_dd_from_peak"])

        if sub is not None and sub.top_k == 0:
            item["action"] = "SELL"
            item["reason_code"] = "CASH_ONLY"
            item["reason_text"] = "当前市场状态策略切换为空仓，建议次日开盘清仓卖出。"
            continue

        if bool(item["_is_st"]) and filters_st:
            item["action"] = "SELL"
            item["reason_code"] = "RISK_ST"
            item["reason_text"] = (
                "标的已被标记 ST，不符合策略过滤条件，建议次日开盘卖出。"
            )
            continue

        if sub is not None:
            if (
                sub.stop_loss_pct is not None
                and unrealized is not None
                and unrealized <= -sub.stop_loss_pct
            ):
                item["action"] = "SELL"
                item["reason_code"] = "STOP_LOSS"
                item["reason_text"] = (
                    f"浮亏达到止损阈值（-{sub.stop_loss_pct * 100:.1f}%），"
                    "建议次日开盘止损卖出。"
                )
                continue
            if (
                sub.trailing_stop_activate_pct is not None
                and sub.trailing_stop_drawdown_pct is not None
                and peak_gain is not None
                and dd_from_peak is not None
                and peak_gain >= sub.trailing_stop_activate_pct
                and dd_from_peak >= sub.trailing_stop_drawdown_pct
            ):
                item["action"] = "SELL"
                item["reason_code"] = "TRAILING_STOP"
                item["reason_text"] = (
                    f"触发移动止盈（峰值盈利 +{peak_gain * 100:.1f}% 后"
                    f"回撤 {dd_from_peak * 100:.1f}%），建议次日开盘卖出锁定利润。"
                )
                continue
            if (
                sub.max_holding_days is not None
                and holding_days >= sub.max_holding_days
            ):
                item["action"] = "SELL"
                item["reason_code"] = "MAX_HOLD"
                item["reason_text"] = (
                    f"已持 {holding_days} 个交易日，达到最大持有天数"
                    f"（{sub.max_holding_days} 日），建议次日开盘卖出。"
                )
                continue

        if (
            sub is not None
            and sub.exit_mode != "rules"
            and holding_days >= rebalance_days
        ):
            if current_rank is None:
                item["action"] = "SELL"
                item["reason_code"] = "OUT_OF_UNIVERSE"
                item["reason_text"] = (
                    f"已持 {holding_days} 个交易日"
                    f"（达到 {rebalance_days} 日调仓周期），"
                    "已移出当前可投股票池，建议次日开盘卖出换仓。"
                )
                continue
            if (
                sell_rank_buffer is not None
                and isinstance(current_rank, int)
                and current_rank > sell_rank_buffer
            ):
                item["action"] = "SELL"
                item["reason_code"] = "RANK_BUFFER_EXIT"
                item["reason_text"] = (
                    f"已持 {holding_days} 个交易日"
                    f"（达到 {rebalance_days} 日调仓周期），"
                    f"当前排名 #{current_rank}"
                    f" 已跌出卖出缓冲线（#{sell_rank_buffer}），"
                    "建议次日开盘卖出换仓。"
                )
                continue

    # Pass 2: portfolio-level slot trim (vol_slot or regime top_k reduction).
    remaining_items = [item for item in records if item["action"] != "SELL"]
    if sub is not None and sub.top_k > 0 and remaining_items:
        rank_by_ticker: dict[str, int | None] = {}
        for item in remaining_items:
            code = str(item["ts_code"])
            rank_val = item["current_rank"]
            rank_by_ticker[code] = rank_val if isinstance(rank_val, int) else None
        remaining_count = len(rank_by_ticker)
        if remaining_count > sub.top_k:
            excess = remaining_count - sub.top_k
            ordered_tickers = sorted(
                rank_by_ticker.keys(),
                key=lambda code: (
                    -(
                        r
                        if (r := rank_by_ticker[code]) is not None
                        else 10**9
                    ),
                    code,
                ),
            )
            trim_tickers = set(ordered_tickers[:excess])
            reason_code = (
                "VOL_SLOT_TRIM" if exposure_mode == "vol_slot" else "REGIME_TRIM"
            )
            for item in remaining_items:
                if str(item["ts_code"]) in trim_tickers:
                    item["action"] = "SELL"
                    item["reason_code"] = reason_code
                    item["reason_text"] = (
                        f"当前建议持股上限缩减至 {sub.top_k} 只（你当前持有 "
                        f"{remaining_count} 只），该股当前排名最弱，"
                        "建议次日开盘卖出降仓（暂不换新股）。"
                    )

    # Pass 3: classify remaining positions as TRIM / WATCH / HOLD.
    deadband_pct = round(
        (
            strategy.exposure_overlay.deadband
            if strategy.exposure_overlay is not None
            else 0.15
        )
        * 100
    )
    for item in records:
        if item["action"] == "SELL":
            continue
        holding_days = int(item["holding_trading_days"])  # type: ignore[call-overload]
        raw_rank = item["current_rank"]
        current_rank = raw_rank if isinstance(raw_rank, int) else None
        if (
            exposure_mode == "vol_prop"
            and target_exposure is not None
            and target_exposure < 0.95
        ):
            item["action"] = "TRIM"
            item["reason_code"] = "VOL_PROP_TRIM"
            item["reason_text"] = (
                f"波动率控仓生效（建议总仓位 {round(target_exposure * 100)}%）："
                f"若账户实际权益仓位高出建议值 {deadband_pct}% 以上，"
                "建议次日开盘按比例减仓。"
            )
            continue

        if (
            sub is not None
            and sub.exit_mode != "rules"
            and holding_days < rebalance_days
            and (
                current_rank is None
                or (
                    sell_rank_buffer is not None
                    and isinstance(current_rank, int)
                    and current_rank > sell_rank_buffer
                )
            )
        ):
            remain = rebalance_days - holding_days
            rank_desc = (
                "当前已移出可投股票池"
                if current_rank is None
                else f"当前排名 #{current_rank}（缓冲线 #{sell_rank_buffer}）"
            )
            item["action"] = "WATCH"
            item["reason_code"] = "RANK_WEAKENING"
            item["reason_text"] = (
                f"{rank_desc}，但尚未到 {rebalance_days} 日调仓周期"
                f"（已持 {holding_days} 日，还差 {remain} 日），"
                "按纪律暂观察、到期再决定。"
            )
            continue

        item["action"] = "HOLD"
        item["reason_code"] = "HOLD_IN_BUFFER"
        if isinstance(current_rank, int) and sell_rank_buffer is not None:
            item["reason_text"] = (
                f"当前排名 #{current_rank} 位于卖出缓冲线（#{sell_rank_buffer}）内"
                f"（已持 {holding_days}/{rebalance_days} 日），建议继续持有。"
            )
        else:
            item["reason_text"] = (
                f"已持 {holding_days}/{rebalance_days} 日，"
                "暂未触发卖出条件，建议继续持有。"
            )

    advisories: list[dict[str, object]] = []
    for item in records:
        advisories.append(
            {
                key: value
                for key, value in item.items()
                if not key.startswith("_")
            }
        )
    advisories.sort(
        key=lambda row: (
            _ACTION_ORDER.get(str(row["action"]), 9),
            str(row["entry_date"]),
            int(row["trade_id"]),  # type: ignore[call-overload]
        )
    )
    return advisories
