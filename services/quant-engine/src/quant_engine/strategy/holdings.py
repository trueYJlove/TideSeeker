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


def _round_trim_shares(entry_shares: int, trim_ratio: float) -> int:
    if entry_shares <= 0 or trim_ratio <= 0.0:
        return 0
    if trim_ratio >= 1.0:
        return entry_shares
    if entry_shares < 100:
        return entry_shares if trim_ratio >= 0.5 else 0
    lots = int((entry_shares * trim_ratio + 50.0) // 100) * 100
    return max(0, min(entry_shares, lots))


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


def evaluate_open_holdings(  # noqa: C901
    read: SnapshotReader,
    strategy: StrategyConfig,
    screen: DailyScreen | None,
    day: date,
    open_trades: Sequence[Mapping[str, object]],
    *,
    account_capital: float | None = None,
) -> list[dict[str, object]]:
    """Evaluate open journal holdings strictly using data on or before ``day``."""
    if not open_trades:
        return []

    capital = (
        float(account_capital)
        if account_capital is not None
        and not isinstance(account_capital, bool)
        and isfinite(account_capital)
        and account_capital > 0
        else None
    )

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

    is_etf_strategy = strategy.is_etf_allocation()
    if is_etf_strategy:
        from quant_engine.data.base import CROSS_ASSET_ETFS

        for code in codes:
            if code not in references and code in CROSS_ASSET_ETFS:
                etf_name, etf_cat = CROSS_ASSET_ETFS[code]
                references[code] = {
                    "ts_code": code,
                    "name": etf_name,
                    "industry_l1": etf_cat,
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

    if is_etf_strategy:
        missing_bar_codes = [c for c in codes if c not in bars_by_code]
        if missing_bar_codes:
            etf_bars = (
                read.scan("etf_bars", start=min_entry_date, end=day)
                .filter(pl.col("ts_code").is_in(missing_bar_codes))
                .select(
                    "ts_code",
                    "trade_date",
                    "close",
                    "adj_factor",
                    "volume",
                )
                .sort(["ts_code", "trade_date"])
                .collect()
            )
            for row in etf_bars.iter_rows(named=True):
                vol_val = _finite_float(row.get("volume"))
                bars_by_code.setdefault(str(row["ts_code"]), []).append(
                    {
                        "ts_code": row["ts_code"],
                        "trade_date": row["trade_date"],
                        "close": row["close"],
                        "adj_factor": row["adj_factor"],
                        "down_limit": None,
                        "is_suspended": (vol_val is not None and vol_val <= 0),
                        "is_st": False,
                    }
                )

    rank_lookup: dict[str, tuple[int, float | None]] = {}
    etf_weights: dict[str, float] = {}
    if screen is not None and not screen.ranking.is_empty():
        has_score = "total_score" in screen.ranking.columns
        has_tw = "target_weight" in screen.ranking.columns
        cols = [
            "ts_code",
            "rank_no",
            *(["total_score"] if has_score else []),
            *(["target_weight"] if has_tw else []),
        ]
        for row in screen.ranking.select(cols).iter_rows(named=True):
            code = str(row["ts_code"])
            rank_val = row["rank_no"]
            if rank_val is not None:
                score_val = _finite_float(row.get("total_score")) if has_score else None
                rank_lookup[code] = (int(rank_val), score_val)
            if has_tw:
                tw_val = _finite_float(row.get("target_weight"))
                if tw_val is not None and tw_val >= 0:
                    etf_weights[code] = tw_val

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
        adj_ratio = (
            cur_adj / entry_adj
            if entry_adj is not None and cur_adj is not None
            else 1.0
        )
        current_market_value = (
            round(current_close * entry_shares * adj_ratio, 2)
            if current_close is not None and entry_shares > 0
            else None
        )
        current_weight = (
            round(current_market_value / capital, 4)
            if capital is not None and current_market_value is not None
            else None
        )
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
                "current_market_value": current_market_value,
                "current_weight": current_weight,
                "target_weight": None,
                "sell_ratio": 0.0,
                "suggested_sell_shares": 0,
                "remaining_shares": entry_shares,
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

        if is_etf_strategy and strategy.etf_allocation is not None:
            tw = etf_weights.get(str(item["ts_code"]), 0.0)
            if tw <= 0.0:
                item["action"] = "SELL"
                item["reason_code"] = "OUT_OF_UNIVERSE"
                item["reason_text"] = (
                    "该 ETF 当前不在目标配置名单内或权重为 0，建议次日开盘清仓卖出。"
                )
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
    if (
        not is_etf_strategy
        and sub is not None
        and sub.top_k > 0
        and remaining_items
    ):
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

    # Set exact exit quantities for all SELL decisions.
    for item in records:
        if item["action"] == "SELL":
            shares_int = int(item["entry_shares"])  # type: ignore[call-overload]
            item["sell_ratio"] = 1.0
            item["suggested_sell_shares"] = shares_int
            item["remaining_shares"] = 0
            item["target_weight"] = 0.0

    # Pass 3: classify remaining positions as TRIM / WATCH / HOLD.
    deadband = (
        strategy.exposure_overlay.deadband
        if strategy.exposure_overlay is not None
        else 0.15
    )
    deadband_pct = round(deadband * 100)
    remaining_open_mv = sum(
        mv
        for item in records
        if item["action"] != "SELL"
        and (mv := _finite_float(item["current_market_value"])) is not None
    )
    cur_exp = (
        (remaining_open_mv / capital)
        if capital is not None and capital > 0 and remaining_open_mv > 0
        else None
    )
    default_target_w: float | None = None
    if target_exposure is not None and sub is not None and sub.top_k > 0:
        default_target_w = target_exposure / sub.top_k
        if sub.max_position_weight is not None:
            default_target_w = min(default_target_w, sub.max_position_weight)
    elif sub is not None and sub.max_position_weight is not None:
        default_target_w = sub.max_position_weight

    etf_code_weight: dict[str, float] = {}
    if is_etf_strategy and capital is not None:
        for item in records:
            if item["action"] == "SELL":
                continue
            w = _finite_float(item["current_weight"])
            if w is not None and w > 0:
                ticker = str(item["ts_code"])
                etf_code_weight[ticker] = etf_code_weight.get(ticker, 0.0) + w

    for item in records:
        if item["action"] == "SELL":
            continue
        shares_int = int(item["entry_shares"])  # type: ignore[call-overload]
        holding_days = int(item["holding_trading_days"])  # type: ignore[call-overload]
        raw_rank = item["current_rank"]
        current_rank = raw_rank if isinstance(raw_rank, int) else None
        cur_w = _finite_float(item["current_weight"])

        if is_etf_strategy and strategy.etf_allocation is not None:
            code_str = str(item["ts_code"])
            tw = etf_weights.get(code_str, 0.0)
            etf_deadband = strategy.etf_allocation.rebalance_deadband
            item["target_weight"] = round(tw, 4)
            code_w = etf_code_weight.get(code_str, cur_w)
            if (
                capital is not None
                and code_w is not None
                and code_w > 0
                and code_w - tw > etf_deadband
            ):
                trim_ratio = min(1.0, (code_w - tw) / code_w)
                sell_shares = _round_trim_shares(shares_int, trim_ratio)
                remain_shares = shares_int - sell_shares
                if sell_shares > 0 and remain_shares == 0:
                    item["action"] = "SELL"
                    item["reason_code"] = "ETF_REBALANCE_TRIM"
                    item["sell_ratio"] = 1.0
                    item["suggested_sell_shares"] = shares_int
                    item["remaining_shares"] = 0
                    item["target_weight"] = 0.0
                    item["reason_text"] = (
                        f"ETF 合计占比 {code_w * 100:.1f}% 高于目标权重 {tw * 100:.1f}%"
                        f"（超出死区 {etf_deadband * 100:.1f}%），"
                        f"受 100 股整手限制建议次日开盘清仓卖出全部 {shares_int} 股。"
                    )
                else:
                    item["action"] = "TRIM"
                    item["reason_code"] = "ETF_REBALANCE_TRIM"
                    item["sell_ratio"] = round(trim_ratio, 4)
                    item["suggested_sell_shares"] = sell_shares
                    item["remaining_shares"] = remain_shares
                    lot_note = (
                        "（受 100 股整手限制，本次无需卖出）"
                        if sell_shares == 0
                        else (
                            f"建议次日开盘卖出 {sell_shares} 股、"
                            f"保留 {remain_shares} 股。"
                        )
                    )
                    item["reason_text"] = (
                        f"ETF 合计占比 {code_w * 100:.1f}% 高于目标权重 {tw * 100:.1f}%"
                        f"（超出死区 {etf_deadband * 100:.1f}%），"
                        f"应减持约 {trim_ratio * 100:.0f}%，{lot_note}"
                    )
            else:
                item["action"] = "HOLD"
                item["reason_code"] = "HOLD_IN_BUFFER"
                item["sell_ratio"] = 0.0
                item["suggested_sell_shares"] = 0
                item["remaining_shares"] = shares_int
                if code_w is not None:
                    item["reason_text"] = (
                        f"ETF 当前占比 {code_w * 100:.1f}%，目标权重 {tw * 100:.1f}%，"
                        "未超再平衡死区，建议继续持有。"
                    )
                else:
                    item["reason_text"] = (
                        f"目标风险平价权重 {tw * 100:.1f}%"
                        "（关联实盘账户后可核算减仓股数），建议继续持有。"
                    )
            continue

        vol_prop_in_deadband = False
        if exposure_mode == "vol_prop" and target_exposure is not None:
            if capital is not None and cur_exp is not None:
                if cur_exp - target_exposure > deadband and cur_exp > 0:
                    trim_ratio = min(1.0, (cur_exp - target_exposure) / cur_exp)
                    sell_shares = _round_trim_shares(shares_int, trim_ratio)
                    remain_shares = shares_int - sell_shares
                    if sell_shares > 0 and remain_shares == 0:
                        item["action"] = "SELL"
                        item["reason_code"] = "VOL_PROP_TRIM"
                        item["sell_ratio"] = 1.0
                        item["suggested_sell_shares"] = shares_int
                        item["remaining_shares"] = 0
                        item["target_weight"] = 0.0
                        item["reason_text"] = (
                            f"当前总权益仓位 {cur_exp * 100:.1f}% 高于建议总仓位 "
                            f"{round(target_exposure * 100)}%"
                            f"（超出死区 {deadband_pct}%），"
                            "受 100 股整手限制建议次日开盘清仓卖出"
                            f"全部 {shares_int} 股。"
                        )
                    else:
                        item["action"] = "TRIM"
                        item["reason_code"] = "VOL_PROP_TRIM"
                        item["sell_ratio"] = round(trim_ratio, 4)
                        item["suggested_sell_shares"] = sell_shares
                        item["remaining_shares"] = remain_shares
                        item["target_weight"] = (
                            round(cur_w * (1.0 - trim_ratio), 4)
                            if cur_w is not None
                            else (
                                round(default_target_w, 4)
                                if default_target_w is not None
                                else None
                            )
                        )
                        lot_note = (
                            "（受 100 股整手限制，本次可暂不卖出）"
                            if sell_shares == 0
                            else (
                                f"建议次日开盘卖出 {sell_shares} 股、"
                                f"保留 {remain_shares} 股。"
                            )
                        )
                        item["reason_text"] = (
                            f"当前总权益仓位 {cur_exp * 100:.1f}% 高于建议总仓位 "
                            f"{round(target_exposure * 100)}%"
                            f"（超出死区 {deadband_pct}%），"
                            f"按比例需减仓约 {trim_ratio * 100:.0f}%，{lot_note}"
                        )
                    continue
                vol_prop_in_deadband = True
            elif target_exposure < 0.95:
                trim_ratio = round(max(0.0, 1.0 - target_exposure), 4)
                item["action"] = "TRIM"
                item["reason_code"] = "VOL_PROP_TRIM"
                item["sell_ratio"] = trim_ratio
                item["suggested_sell_shares"] = None
                item["remaining_shares"] = None
                item["target_weight"] = (
                    round(default_target_w, 4)
                    if default_target_w is not None
                    else None
                )
                item["reason_text"] = (
                    f"波动率控仓生效（建议总仓位 {round(target_exposure * 100)}%）："
                    f"若当前满仓，约需减仓 {round(trim_ratio * 100)}%（超出死区 "
                    f"{deadband_pct}% 时触发）。"
                    "关联实盘账户后可按实际净资产精确计算减仓股数。"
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
            item["sell_ratio"] = 0.0
            item["suggested_sell_shares"] = 0
            item["remaining_shares"] = shares_int
            item["target_weight"] = (
                round(default_target_w, 4) if default_target_w is not None else None
            )
            item["reason_text"] = (
                f"{rank_desc}，但尚未到 {rebalance_days} 日调仓周期"
                f"（已持 {holding_days} 日，还差 {remain} 日），"
                "按纪律暂观察、到期再决定。"
            )
            continue

        item["action"] = "HOLD"
        item["reason_code"] = "HOLD_IN_BUFFER"
        item["sell_ratio"] = 0.0
        item["suggested_sell_shares"] = 0
        item["remaining_shares"] = shares_int
        item["target_weight"] = (
            round(default_target_w, 4) if default_target_w is not None else None
        )
        deadband_suffix = (
            f"当前总权益仓位 {cur_exp * 100:.1f}% "
            f"在目标 {round(target_exposure * 100)}% "
            f"与死区（+{deadband_pct}%）内，暂无需减仓。"
            if vol_prop_in_deadband
            and cur_exp is not None
            and target_exposure is not None
            else ""
        )
        if isinstance(current_rank, int) and sell_rank_buffer is not None:
            item["reason_text"] = (
                f"当前排名 #{current_rank} 位于卖出缓冲线（#{sell_rank_buffer}）内"
                f"（已持 {holding_days}/{rebalance_days} 日），建议继续持有。"
                + (f" {deadband_suffix}" if deadband_suffix else "")
            )
        else:
            item["reason_text"] = (
                f"已持 {holding_days}/{rebalance_days} 日，"
                "暂未触发卖出条件，建议继续持有。"
                + (f" {deadband_suffix}" if deadband_suffix else "")
            )

    # Annotate deep unrealized loss as a risk warning without altering sell discipline.
    has_stop_loss = sub is not None and sub.stop_loss_pct is not None
    for item in records:
        if item["action"] in ("HOLD", "WATCH") and not has_stop_loss:
            unrealized = _finite_float(item["unrealized_return_pct"])
            if unrealized is not None and unrealized <= -0.10:
                warnings = item["risk_warnings"]
                assert isinstance(warnings, list)
                if "DEEP_LOSS" not in warnings:
                    warnings.append("DEEP_LOSS")
                item["reason_text"] = (
                    f"{item['reason_text']}"
                    "（当前浮亏较大，策略未设单票止损，按纪律暂不卖出，请结合风险承受度人工复核）"
                )

    advisories: list[dict[str, object]] = [
        {key: value for key, value in item.items() if not key.startswith("_")}
        for item in records
    ]
    advisories.sort(
        key=lambda row: (
            _ACTION_ORDER.get(str(row["action"]), 9),
            str(row["entry_date"]),
            int(row["trade_id"]),  # type: ignore[call-overload]
        )
    )
    return advisories


def annotate_candidate_plan(  # noqa: C901
    strategy: StrategyConfig | None,
    candidates: Sequence[Mapping[str, object]],
    holding_advisories: Sequence[Mapping[str, object]],
    *,
    target_positions: int | None,
    target_exposure: float | None,
    max_position_weight: float | None,
    max_industry_positions: int | None,
    account_capital: float | None = None,
    account_id: int | None = None,
    account_name: str | None = None,
    ledger_cash: float | None = None,
    last_calibration_date: date | None = None,
    etf_target_weights: Mapping[str, float] | None = None,
    limit_up_codes: set[str] | None = None,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    """Annotate screening candidates with actionable next-day buy/backup sizing."""
    capital = (
        float(account_capital)
        if account_capital is not None
        and not isinstance(account_capital, bool)
        and isfinite(account_capital)
        and account_capital > 0
        else None
    )
    is_etf = strategy is not None and strategy.is_etf_allocation()
    sell_count = 0
    trim_count = 0
    retained_codes: set[str] = set()
    retained_industries: dict[str, int] = {}
    held_mv_by_code: dict[str, float] = {}
    open_mv = 0.0
    post_sell_mv = 0.0

    for adv in holding_advisories:
        action = str(adv.get("action") or "")
        code = str(adv.get("ts_code") or "")
        mv = _finite_float(adv.get("current_market_value"))
        if mv is not None and mv > 0:
            open_mv += mv
        if action == "SELL":
            sell_count += 1
            continue
        rem_shares = adv.get("remaining_shares")
        if (
            action == "TRIM"
            and isinstance(rem_shares, int)
            and not isinstance(rem_shares, bool)
            and rem_shares == 0
        ):
            sell_count += 1
            continue
        if action == "TRIM":
            trim_count += 1
        if code:
            if code not in retained_codes:
                retained_codes.add(code)
                industry = adv.get("industry_l1")
                if isinstance(industry, str) and industry:
                    retained_industries[industry] = (
                        retained_industries.get(industry, 0) + 1
                    )
            entry_shares_raw = adv.get("entry_shares")
            close_val = _positive_float(adv.get("current_close"))
            raw_shares = (
                int(rem_shares)
                if isinstance(rem_shares, int) and not isinstance(rem_shares, bool)
                else int(entry_shares_raw)
                if isinstance(entry_shares_raw, int)
                and not isinstance(entry_shares_raw, bool)
                else 0
            )
            if raw_shares > 0:
                if (
                    mv is not None
                    and mv > 0
                    and isinstance(entry_shares_raw, int)
                    and not isinstance(entry_shares_raw, bool)
                    and entry_shares_raw > 0
                ):
                    kept_mv = mv * (raw_shares / entry_shares_raw)
                elif close_val is not None:
                    kept_mv = close_val * raw_shares
                else:
                    kept_mv = 0.0
                if kept_mv > 0:
                    post_sell_mv += kept_mv
                    held_mv_by_code[code] = held_mv_by_code.get(code, 0.0) + kept_mv

    eff_target_positions = (
        int(target_positions)
        if target_positions is not None and target_positions > 0
        else 0
    )
    if target_exposure is not None and isfinite(target_exposure):
        eff_target_exposure = max(0.0, min(1.0, float(target_exposure)))
    elif eff_target_positions == 0:
        eff_target_exposure = 0.0
    elif max_position_weight is not None and isfinite(max_position_weight):
        eff_target_exposure = max(
            0.0, min(1.0, eff_target_positions * float(max_position_weight))
        )
    else:
        eff_target_exposure = 1.0

    current_exposure = (
        round(open_mv / capital, 4)
        if capital is not None and holding_advisories
        else (0.0 if capital is not None else None)
    )
    post_sell_exposure = (
        round(post_sell_mv / capital, 4)
        if capital is not None and holding_advisories
        else (0.0 if capital is not None else None)
    )

    available_buy_slots = max(0, eff_target_positions - len(retained_codes))
    base_slot_weight = (
        eff_target_exposure / eff_target_positions if eff_target_positions > 0 else 0.0
    )
    if max_position_weight is not None and isfinite(max_position_weight):
        base_slot_weight = min(base_slot_weight, float(max_position_weight))

    if capital is not None and available_buy_slots > 0:
        remaining_exp = max(0.0, eff_target_exposure - (post_sell_exposure or 0.0))
        per_buy_weight = min(base_slot_weight, remaining_exp / available_buy_slots)
    else:
        per_buy_weight = base_slot_weight

    def _lot_info(
        weight: float, close_val: float | None
    ) -> tuple[int | None, float | None]:
        if capital is None or close_val is None or close_val <= 0 or weight <= 0:
            return None, None
        shares = int((capital * weight) // (close_val * 100.0)) * 100
        amount = round(shares * close_val, 2) if shares > 0 else 0.0
        return shares, amount

    def _etf_weight_for(item: Mapping[str, object], code: str) -> float:
        if etf_target_weights is not None and code in etf_target_weights:
            w = _finite_float(etf_target_weights[code])
            if w is not None and w >= 0:
                return min(1.0, w)
        fb = item.get("factor_breakdown")
        if isinstance(fb, Mapping):
            vol_entry = fb.get("vol_20d")
            if isinstance(vol_entry, Mapping):
                pct = _finite_float(vol_entry.get("percentile"))
                if pct is not None and 0.0 < pct <= 1.0:
                    return pct
        return per_buy_weight

    ordered_indices = sorted(
        range(len(candidates)),
        key=lambda idx: (
            int(candidates[idx]["rank_no"])  # type: ignore[call-overload]
            if isinstance(candidates[idx].get("rank_no"), int)
            else 10**9,
            idx,
        ),
    )

    industry_counts = dict(retained_industries)
    planned_buy_count = 0
    results: list[dict[str, object]] = [dict(c) for c in candidates]
    etf_deadband = (
        strategy.etf_allocation.rebalance_deadband
        if strategy is not None and strategy.etf_allocation is not None
        else 0.05
    )

    for idx in ordered_indices:
        row = results[idx]
        code = str(row.get("ts_code") or "")
        raw_tags = row.get("risk_tags")
        tags = list(raw_tags) if isinstance(raw_tags, list) else []
        if limit_up_codes and code in limit_up_codes and "CLOSE_LIMIT_UP" not in tags:
            tags.append("CLOSE_LIMIT_UP")
        row["risk_tags"] = tags

        close_val = _positive_float(row.get("close"))
        industry = row.get("industry_l1")
        ind_key = str(industry) if isinstance(industry, str) and industry else ""

        if is_etf:
            tw = _etf_weight_for(row, code)
            if code in retained_codes:
                held_w = (
                    (held_mv_by_code.get(code, 0.0) / capital)
                    if capital is not None
                    else None
                )
                if held_w is not None and tw - held_w > etf_deadband:
                    delta_w = tw - held_w
                    shares, amount = _lot_info(delta_w, close_val)
                    planned_buy_count += 1
                    row["suggested_action"] = "BUY"
                    row["suggested_weight"] = round(tw, 4)
                    row["suggested_shares"] = shares
                    row["suggested_amount"] = amount
                    row["action_reason"] = (
                        f"当前占比 {held_w * 100:.1f}% 低于目标 {tw * 100:.1f}%"
                        f"（差额 {delta_w * 100:.1f}%），建议增配。"
                        + (" 参考资金不足 1 手。" if shares == 0 else "")
                    )
                else:
                    row["suggested_action"] = "HELD"
                    row["suggested_weight"] = round(tw, 4)
                    row["suggested_shares"] = 0
                    row["suggested_amount"] = 0.0
                    row["action_reason"] = (
                        f"已在持仓中，目标风险平价权重 {tw * 100:.1f}%，"
                        "未超再平衡死区。"
                    )
            elif tw > 0:
                shares, amount = _lot_info(tw, close_val)
                planned_buy_count += 1
                row["suggested_action"] = "BUY"
                row["suggested_weight"] = round(tw, 4)
                row["suggested_shares"] = shares
                row["suggested_amount"] = amount
                row["action_reason"] = (
                    f"目标风险平价权重 {tw * 100:.1f}%，建议按比例配置。"
                    + (" 参考资金不足 1 手。" if shares == 0 else "")
                )
            else:
                row["suggested_action"] = "SKIP_FULL"
                row["suggested_weight"] = 0.0
                row["suggested_shares"] = 0
                row["suggested_amount"] = 0.0
                row["action_reason"] = "当前目标权重为 0，暂不配置。"
            continue

        if code in retained_codes:
            row["suggested_action"] = "HELD"
            row["suggested_weight"] = round(base_slot_weight, 4)
            row["suggested_shares"] = 0
            row["suggested_amount"] = 0.0
            row["action_reason"] = "当前已在持仓中，按持仓提醒管理去留。"
            continue

        if (
            max_industry_positions is not None
            and max_industry_positions > 0
            and ind_key
            and industry_counts.get(ind_key, 0) >= max_industry_positions
        ):
            row["suggested_action"] = "SKIP_INDUSTRY"
            row["suggested_weight"] = 0.0
            row["suggested_shares"] = 0
            row["suggested_amount"] = 0.0
            row["action_reason"] = (
                f"同行业（{ind_key}）已达上限 {max_industry_positions} 只。"
            )
            continue

        if available_buy_slots == 0:
            row["suggested_action"] = "SKIP_FULL"
            row["suggested_weight"] = 0.0
            row["suggested_shares"] = 0
            row["suggested_amount"] = 0.0
            row["action_reason"] = (
                f"当前保留持仓已达目标上限（{len(retained_codes)}/"
                f"{eff_target_positions} 只），暂不新开仓。"
            )
            continue

        if planned_buy_count < available_buy_slots:
            if per_buy_weight > 1e-4:
                planned_buy_count += 1
                if ind_key:
                    industry_counts[ind_key] = industry_counts.get(ind_key, 0) + 1
                shares, amount = _lot_info(per_buy_weight, close_val)
                row["suggested_action"] = "BUY"
                row["suggested_weight"] = round(per_buy_weight, 4)
                row["suggested_shares"] = shares
                row["suggested_amount"] = amount
                if shares == 0:
                    row["action_reason"] = (
                        f"建议买入（目标仓位 {per_buy_weight * 100:.1f}%），"
                        "但参考资金不足 1 手（100 股）。"
                    )
                else:
                    row["action_reason"] = (
                        f"建议买入（目标仓位 {per_buy_weight * 100:.1f}%）；"
                        "若次日一字涨停或停牌无法成交，请顺延替补。"
                    )
            else:
                row["suggested_action"] = "SKIP_FULL"
                row["suggested_weight"] = 0.0
                row["suggested_shares"] = 0
                row["suggested_amount"] = 0.0
                row["action_reason"] = "当前持仓已用尽策略建议总仓位预算，暂不新开仓。"
            continue

        shares, amount = _lot_info(per_buy_weight, close_val)
        row["suggested_action"] = "BACKUP"
        row["suggested_weight"] = round(per_buy_weight, 4)
        row["suggested_shares"] = shares
        row["suggested_amount"] = amount
        row["action_reason"] = (
            "顺延替补（仅当前排次日一字涨停或停牌无法成交时按序递补）。"
        )

    capital_warning: str | None = None
    if capital is not None and (
        capital < open_mv - 0.01
        or (ledger_cash is not None and ledger_cash < -0.01)
    ):
        capital_warning = (
            "账户净资产低于当前持仓市值或现金为负，请前往账户区核对出入金或校准净资产。"
        )
    summary: dict[str, object] = {
        "account_id": account_id,
        "account_name": account_name,
        "account_capital": capital,
        "current_market_value": (
            round(open_mv, 2) if (holding_advisories or capital is not None) else None
        ),
        "current_cash": (
            round(ledger_cash, 2)
            if ledger_cash is not None
            else (round(capital - open_mv, 2) if capital is not None else None)
        ),
        "estimated_sell_proceeds": (
            round(max(0.0, open_mv - post_sell_mv), 2) if holding_advisories else 0.0
        ),
        "available_buy_budget": (
            round(max(0.0, capital * eff_target_exposure - post_sell_mv), 2)
            if capital is not None
            else None
        ),
        "last_calibration_date": last_calibration_date,
        "capital_warning": capital_warning,
        "open_holdings_count": len(holding_advisories),
        "sell_holdings_count": sell_count,
        "trim_holdings_count": trim_count,
        "retained_holdings_count": len(retained_codes),
        "available_buy_slots": available_buy_slots,
        "planned_buy_count": planned_buy_count,
        "current_exposure": current_exposure,
        "post_sell_exposure": post_sell_exposure,
        "target_exposure": round(eff_target_exposure, 4),
        "per_buy_target_weight": (
            round(per_buy_weight, 4) if eff_target_positions > 0 else 0.0
        ),
    }
    return results, summary
