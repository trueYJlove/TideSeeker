"""Strictly-causal daily mark-to-market performance engine for trade_journal."""

from __future__ import annotations

import bisect
import math
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Literal

import polars as pl

from quant_engine.data.base import CROSS_ASSET_ETFS
from quant_engine.data.store import ParquetStore
from quant_engine.db.sqlite import transaction

_COMMISSION_RATE = 0.00025
_MIN_COMMISSION = 5.0
_STAMP_DUTY_RATE = 0.0005
_ETF_RE = re.compile(r"^(51|56|58)[0-9]{4}\.SH$|^159[0-9]{3}\.SZ$")


def _finite(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    return None


def _pos(value: object) -> float | None:
    parsed = _finite(value)
    return parsed if parsed is not None and parsed > 0 else None


def _round_opt(value: float | None, digits: int = 6) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def _buy_fee(gross: float, include_fees: bool) -> float:
    if not include_fees or gross <= 0:
        return 0.0
    return max(gross * _COMMISSION_RATE, _MIN_COMMISSION)


def _sell_fee(gross: float, ts_code: str, include_fees: bool) -> float:
    if not include_fees or gross <= 0:
        return 0.0
    comm = max(gross * _COMMISSION_RATE, _MIN_COMMISSION)
    stamp = 0.0 if _ETF_RE.match(ts_code) else gross * _STAMP_DUTY_RATE
    return comm + stamp


def _empty_response(
    *,
    strategy_id: str | None,
    account_id: int | None = None,
    account_name: str | None = None,
    benchmark: Literal["000300.SH", "000985.CSI"],
    include_fees: bool,
    initial_capital: float | None,
    net_deposits: float = 0.0,
    calibration_total: float = 0.0,
    last_calibration_date: date | None = None,
    as_of_date: date | None = None,
) -> dict[str, object]:
    cap = _pos(initial_capital)
    is_account = account_id is not None and cap is not None
    cap_val = cap if cap is not None else 0.0
    net_capital = (cap_val + net_deposits) if is_account else cap_val
    current_cash = (
        (cap_val + net_deposits + calibration_total) if is_account else cap_val
    )
    total_pnl = calibration_total if is_account else 0.0
    total_return = (
        (calibration_total / net_capital)
        if is_account and net_capital > 0
        else 0.0
    )
    return {
        "has_trades": False,
        "strategy_id": strategy_id,
        "account_id": account_id,
        "account_name": account_name,
        "benchmark": benchmark,
        "include_fees": include_fees,
        "start_date": None,
        "end_date": as_of_date,
        "capital_source": "ACCOUNT" if is_account else "NONE",
        "warnings": [],
        "kpis": {
            "initial_capital": _round_opt(cap, 2) or 0.0,
            "net_deposits": round(net_deposits, 2),
            "calibration_total": round(calibration_total, 2),
            "last_calibration_date": last_calibration_date,
            "current_equity": round(current_cash, 2),
            "current_cash": round(current_cash, 2),
            "current_market_value": 0.0,
            "current_exposure": 0.0,
            "total_return": round(total_return, 6),
            "annualized_return": None,
            "max_drawdown": 0.0,
            "max_drawdown_date": None,
            "sharpe_ratio": None,
            "total_pnl": round(total_pnl, 2),
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "total_estimated_fees": 0.0,
            "benchmark_return": None,
            "excess_return": None,
            "total_trades": 0,
            "open_trades": 0,
            "closed_trades": 0,
            "win_rate": None,
            "profit_loss_ratio": None,
            "avg_holding_days": None,
            "avg_excess_vs_topk": None,
        },
        "nav_series": [],
        "monthly_returns": [],
        "open_positions": [],
        "symbol_attribution": [],
        "regime_attribution": [],
    }


def _quote_as_of(
    series: tuple[list[date], list[float], list[float | None]] | None,
    day: date,
) -> tuple[float | None, float | None]:
    if not series:
        return None, None
    dates, closes, adjs = series
    idx = bisect.bisect_right(dates, day) - 1
    if idx < 0:
        return None, None
    return closes[idx], adjs[idx]


def compute_journal_performance(  # noqa: C901
    database_path: Path,
    store: ParquetStore,
    *,
    strategy_id: str | None = None,
    account_id: int | None = None,
    initial_capital: float | None = None,
    as_of: date | None = None,
    benchmark: Literal["000300.SH", "000985.CSI"] = "000300.SH",
    include_fees: bool = True,
) -> dict[str, object]:
    """Compute rolling equity curve, KPIs, and attributions for manual trades."""
    account_row: dict[str, object] | None = None
    cash_flows: list[dict[str, object]] = []
    as_of_str = as_of.isoformat() if as_of is not None else None
    with transaction(database_path) as db:
        db.row_factory = sqlite3.Row
        if account_id is not None:
            acc = db.execute(
                "SELECT * FROM trading_accounts WHERE id = ?", (account_id,)
            ).fetchone()
            if acc is None:
                raise LookupError(f"Trading account not found: {account_id}")
            account_row = dict(acc)
            if as_of_str is not None:
                cash_flows = [
                    dict(r)
                    for r in db.execute(
                        """SELECT * FROM account_cash_flows
                        WHERE account_id = ? AND flow_date <= ?
                        ORDER BY flow_date ASC, id ASC""",
                        (account_id, as_of_str),
                    )
                ]
                rows = [
                    dict(r)
                    for r in db.execute(
                        """SELECT t.*, s.strategy_id AS linked_strategy_id
                        FROM trade_journal t
                        LEFT JOIN daily_screening_snapshots s ON s.id = t.snapshot_id
                        WHERE t.account_id = ? AND t.entry_date <= ?
                        ORDER BY t.entry_date ASC, t.id ASC""",
                        (account_id, as_of_str),
                    )
                ]
            else:
                cash_flows = [
                    dict(r)
                    for r in db.execute(
                        """SELECT * FROM account_cash_flows
                        WHERE account_id = ?
                        ORDER BY flow_date ASC, id ASC""",
                        (account_id,),
                    )
                ]
                rows = [
                    dict(r)
                    for r in db.execute(
                        """SELECT t.*, s.strategy_id AS linked_strategy_id
                        FROM trade_journal t
                        LEFT JOIN daily_screening_snapshots s ON s.id = t.snapshot_id
                        WHERE t.account_id = ?
                        ORDER BY t.entry_date ASC, t.id ASC""",
                        (account_id,),
                    )
                ]
        elif strategy_id is not None:
            rows = [
                dict(r)
                for r in db.execute(
                    """SELECT t.*, s.strategy_id AS linked_strategy_id
                    FROM trade_journal t
                    LEFT JOIN daily_screening_snapshots s ON s.id = t.snapshot_id
                    WHERE s.strategy_id = ?
                    ORDER BY t.entry_date ASC, t.id ASC""",
                    (strategy_id,),
                )
            ]
        else:
            rows = [
                dict(r)
                for r in db.execute(
                    """SELECT t.*, s.strategy_id AS linked_strategy_id
                    FROM trade_journal t
                    LEFT JOIN daily_screening_snapshots s ON s.id = t.snapshot_id
                    ORDER BY t.entry_date ASC, t.id ASC"""
                )
            ]

    account_name: str | None = (
        str(account_row["name"]) if account_row is not None else None
    )
    account_cap = (
        float(account_row["initial_capital"])  # type: ignore[arg-type]
        if account_row is not None
        else None
    )
    effective_strategy_id = (
        strategy_id
        if strategy_id is not None
        else (
            str(account_row["strategy_id"])
            if account_row is not None and account_row.get("strategy_id")
            else None
        )
    )

    net_deposits = 0.0
    calibration_total = 0.0
    last_calibration_date: date | None = None
    ext_flows_by_date: dict[date, float] = {}
    cal_flows_by_date: dict[date, float] = {}
    for cf in cash_flows:
        fd = date.fromisoformat(str(cf["flow_date"]))
        ftype = str(cf["flow_type"])
        amt = float(cf["amount"])  # type: ignore[arg-type]
        if ftype == "DEPOSIT":
            net_deposits += amt
            ext_flows_by_date[fd] = ext_flows_by_date.get(fd, 0.0) + amt
        elif ftype == "WITHDRAW":
            net_deposits -= amt
            ext_flows_by_date[fd] = ext_flows_by_date.get(fd, 0.0) - amt
        elif ftype == "CALIBRATION":
            calibration_total += amt
            cal_flows_by_date[fd] = cal_flows_by_date.get(fd, 0.0) + amt
            if last_calibration_date is None or fd > last_calibration_date:
                last_calibration_date = fd

    if not rows:
        return _empty_response(
            strategy_id=effective_strategy_id,
            account_id=account_id,
            account_name=account_name,
            benchmark=benchmark,
            include_fees=include_fees,
            initial_capital=(
                account_cap if account_row is not None else initial_capital
            ),
            net_deposits=net_deposits,
            calibration_total=calibration_total,
            last_calibration_date=last_calibration_date,
            as_of_date=as_of,
        )

    parsed_trades: list[dict[str, object]] = []
    codes_set: set[str] = set()
    event_dates: set[date] = set()
    for row in rows:
        code = str(row["ts_code"])
        entry_d = date.fromisoformat(str(row["entry_date"]))
        exit_raw = row.get("exit_date")
        exit_d = date.fromisoformat(str(exit_raw)) if exit_raw is not None else None
        # Strictly causal: trades closed after as_of are treated as still open.
        if as_of is not None and exit_d is not None and exit_d > as_of:
            exit_d = None
        codes_set.add(code)
        event_dates.add(entry_d)
        if exit_d is not None:
            event_dates.add(exit_d)
        parsed_trades.append(
            {
                **row,
                "_code": code,
                "_entry_date": entry_d,
                "_exit_date": exit_d,
                "_entry_price": float(row["entry_price"]),
                "_entry_shares": int(row["entry_shares"]),
                "_exit_price": (
                    float(row["exit_price"])
                    if exit_d is not None and row.get("exit_price") is not None
                    else None
                ),
            }
        )

    codes = sorted(codes_set)
    start_date = min(event_dates)
    max_trade_date = max(event_dates)

    references: dict[str, dict[str, object]] = {}
    quote_index: dict[str, tuple[list[date], list[float], list[float | None]]] = {}
    bench_map: dict[date, float] = {}
    regime_map: dict[date, str] = {}

    with store.read_snapshot() as read:
        cal_df = read.scan("trade_calendar").select("trade_date").collect()
        cal_dates = sorted(
            d for d in cal_df.get_column("trade_date").to_list() if isinstance(d, date)
        )
        daily_max = (
            read.scan("daily_bars")
            .select(pl.col("trade_date").max())
            .collect()
            .item()
        )
        etf_max = (
            read.scan("etf_bars")
            .select(pl.col("trade_date").max())
            .collect()
            .item()
        )
        bar_dates = [d for d in (daily_max, etf_max) if isinstance(d, date)]
        max_market_date: date | None = (
            max(bar_dates) if bar_dates else (cal_dates[-1] if cal_dates else None)
        )

        all_flow_dates = set(ext_flows_by_date) | set(cal_flows_by_date)
        end_date = (
            as_of
            if as_of is not None
            else max(
                [
                    max_trade_date,
                    *([max_market_date] if max_market_date is not None else []),
                    *([max(all_flow_dates)] if all_flow_dates else []),
                ]
            )
        )
        flow_dates_in_window = {
            d for d in all_flow_dates if start_date <= d <= end_date
        }
        sessions = sorted(
            {d for d in cal_dates if start_date <= d <= end_date}
            | event_dates
            | flow_dates_in_window
            | {end_date}
        )

        stock_basic = (
            read.scan("stock_basic")
            .filter(pl.col("ts_code").is_in(codes))
            .select("ts_code", "name", "industry_l1")
            .collect()
        )
        for r in stock_basic.iter_rows(named=True):
            references[str(r["ts_code"])] = r
        for code in codes:
            if code not in references and code in CROSS_ASSET_ETFS:
                etf_name, etf_cat = CROSS_ASSET_ETFS[code]
                references[code] = {
                    "ts_code": code,
                    "name": etf_name,
                    "industry_l1": etf_cat,
                }

        bars = (
            read.scan("daily_bars", start=start_date, end=end_date)
            .filter(pl.col("ts_code").is_in(codes))
            .select("ts_code", "trade_date", "close", "adj_factor")
            .sort(["ts_code", "trade_date"])
            .collect()
        )
        grouped: dict[str, tuple[list[date], list[float], list[float | None]]] = {}
        for r in bars.iter_rows(named=True):
            close_val = _pos(r.get("close"))
            d_val = r.get("trade_date")
            if close_val is None or not isinstance(d_val, date):
                continue
            code = str(r["ts_code"])
            bucket = grouped.setdefault(code, ([], [], []))
            bucket[0].append(d_val)
            bucket[1].append(close_val)
            bucket[2].append(_pos(r.get("adj_factor")))

        missing_codes = [c for c in codes if c not in grouped]
        if missing_codes:
            etf_bars = (
                read.scan("etf_bars", start=start_date, end=end_date)
                .filter(pl.col("ts_code").is_in(missing_codes))
                .select("ts_code", "trade_date", "close", "adj_factor")
                .sort(["ts_code", "trade_date"])
                .collect()
            )
            for r in etf_bars.iter_rows(named=True):
                close_val = _pos(r.get("close"))
                d_val = r.get("trade_date")
                if close_val is None or not isinstance(d_val, date):
                    continue
                code = str(r["ts_code"])
                bucket = grouped.setdefault(code, ([], [], []))
                bucket[0].append(d_val)
                bucket[1].append(close_val)
                bucket[2].append(_pos(r.get("adj_factor")))
        quote_index = grouped

        idx_df = (
            read.scan("index_daily", start=start_date, end=end_date)
            .filter(pl.col("index_code") == benchmark)
            .select("trade_date", "close")
            .sort("trade_date")
            .collect()
        )
        for r in idx_df.iter_rows(named=True):
            c_val = _pos(r.get("close"))
            d_val = r.get("trade_date")
            if c_val is not None and isinstance(d_val, date):
                bench_map[d_val] = c_val

        reg_df = (
            read.scan("market_regime_daily")
            .filter(
                (pl.col("trade_date") >= start_date)
                & (pl.col("trade_date") <= end_date)
            )
            .select("trade_date", "confirmed_regime")
            .collect()
        )
        for r in reg_df.iter_rows(named=True):
            d_val = r.get("trade_date")
            reg_val = r.get("confirmed_regime")
            if isinstance(d_val, date) and isinstance(reg_val, str):
                regime_map[d_val] = reg_val

    # Precompute cashflows, fees, and adj factors per trade.
    session_idx = {d: i for i, d in enumerate(sessions)}
    buy_flows: dict[date, float] = {}
    prior_sell_flows: dict[date, float] = {}
    same_day_sell_flows: dict[date, float] = {}
    sell_flows: dict[date, float] = {}
    total_estimated_fees = 0.0
    total_realized_pnl = 0.0

    for t in parsed_trades:
        code = str(t["_code"])
        t_entry = t["_entry_date"]
        assert isinstance(t_entry, date)
        t_exit = t["_exit_date"]
        entry_price = float(t["_entry_price"])  # type: ignore[arg-type]
        entry_shares = int(t["_entry_shares"])  # type: ignore[call-overload]
        exit_price = (
            float(t["_exit_price"])  # type: ignore[arg-type]
            if t["_exit_price"] is not None
            else None
        )
        _, entry_adj = _quote_as_of(quote_index.get(code), t_entry)
        cost = entry_price * entry_shares
        bfee = _buy_fee(cost, include_fees)
        total_estimated_fees += bfee
        buy_flows[t_entry] = buy_flows.get(t_entry, 0.0) + cost + bfee
        t["_cost"] = cost
        t["_buy_fee"] = bfee
        t["_entry_adj"] = entry_adj

        is_closed = isinstance(t_exit, date) and exit_price is not None
        t["_is_closed"] = is_closed
        if is_closed:
            assert isinstance(t_exit, date) and exit_price is not None
            _, exit_adj = _quote_as_of(quote_index.get(code), t_exit)
            adj_ratio = (
                exit_adj / entry_adj
                if entry_adj is not None and exit_adj is not None
                else 1.0
            )
            gross_proceeds = entry_shares * exit_price * adj_ratio
            sfee = _sell_fee(gross_proceeds, code, include_fees)
            net_proceeds = gross_proceeds - sfee
            total_estimated_fees += sfee
            sell_flows[t_exit] = sell_flows.get(t_exit, 0.0) + net_proceeds
            if t_entry < t_exit:
                prior_sell_flows[t_exit] = (
                    prior_sell_flows.get(t_exit, 0.0) + net_proceeds
                )
            else:
                same_day_sell_flows[t_exit] = (
                    same_day_sell_flows.get(t_exit, 0.0) + net_proceeds
                )
            pnl = net_proceeds - cost - bfee
            ret_pct = pnl / (cost + bfee) if (cost + bfee) > 0 else 0.0
            total_realized_pnl += pnl
            t["_sell_fee"] = sfee
            t["_realized_pnl"] = pnl
            t["_closed_return_pct"] = ret_pct
            t["_holding_days"] = max(
                1, session_idx[t_exit] - session_idx[t_entry] + 1
            )
        else:
            t["_sell_fee"] = 0.0
            t["_realized_pnl"] = None
            t["_closed_return_pct"] = None
            t["_holding_days"] = max(
                1, session_idx[end_date] - session_idx[t_entry] + 1
            )

    # Infer peak cash required so capital is always grounded even when unset.
    # Prior-day exits free cash before same-day rebalance buys; same-day round-trips
    # settle after the buy outflow so they cannot mask intraday capital needs.
    cum_outflow = 0.0
    peak_cash_needed = 0.0
    for d in sessions:
        cum_outflow -= prior_sell_flows.get(d, 0.0)
        cum_outflow += buy_flows.get(d, 0.0)
        if cum_outflow > peak_cash_needed:
            peak_cash_needed = cum_outflow
        cum_outflow -= same_day_sell_flows.get(d, 0.0)

    warnings: list[dict[str, str]] = []
    if account_row is not None and account_cap is not None:
        effective_capital = account_cap
        capital_source = "ACCOUNT"
    else:
        req_cap = _pos(initial_capital)
        if req_cap is not None:
            effective_capital = req_cap
            capital_source = "USER"
            if peak_cash_needed > effective_capital + 0.01:
                warnings.append(
                    {
                        "code": "CAPITAL_EXCEEDED",
                        "severity": "warning",
                        "message": (
                            f"历史峰值投入约 ¥{peak_cash_needed:,.0f} "
                            f"超过当前设定初始本金 ¥{effective_capital:,.0f}，"
                            "曲线中部分时段可能出现负现金。建议调高初始本金。"
                        ),
                    }
                )
        else:
            effective_capital = round(max(peak_cash_needed, 1.0), 2)
            capital_source = "INFERRED_PEAK_COST"
            warnings.append(
                {
                    "code": "CAPITAL_INFERRED",
                    "severity": "info",
                    "message": (
                        f"未关联实盘账户，已按历史峰值投入约 ¥{effective_capital:,.0f} "
                        "自动推算净值曲线。可在上方账户区新建或选择实盘账户。"
                    ),
                }
            )

    # Fold cash flows dated strictly before the first trade into opening state.
    pre_ext = sum(amt for d, amt in ext_flows_by_date.items() if d < start_date)
    pre_cal = sum(amt for d, amt in cal_flows_by_date.items() if d < start_date)
    cum_net_ext = pre_ext
    units = effective_capital + pre_ext
    cash = effective_capital + pre_ext + pre_cal
    min_cash = cash
    running_peak_nav = 1.0
    max_drawdown = 0.0
    max_drawdown_date: date | None = None
    bench_base: float | None = None
    last_bench_close: float | None = None
    nav_series: list[dict[str, object]] = []
    daily_returns: list[float] = []
    month_ext_flows: dict[str, float] = {}
    prev_nav: float | None = None

    for d in sessions:
        ext = ext_flows_by_date.get(d, 0.0)
        cal = cal_flows_by_date.get(d, 0.0)
        nav_ref = prev_nav if (prev_nav is not None and prev_nav > 0) else 1.0
        if ext != 0.0:
            cash += ext
            cum_net_ext += ext
            units += ext / nav_ref
            mk = d.strftime("%Y-%m")
            month_ext_flows[mk] = month_ext_flows.get(mk, 0.0) + ext
        if cal != 0.0:
            cash += cal
        cash -= buy_flows.get(d, 0.0)
        cash += sell_flows.get(d, 0.0)
        if cash < min_cash:
            min_cash = cash
        market_value = 0.0
        pos_count = 0
        for t in parsed_trades:
            pos_entry = t["_entry_date"]
            pos_exit = t["_exit_date"]
            assert isinstance(pos_entry, date)
            is_open_on_d = pos_entry <= d and (
                not bool(t["_is_closed"])
                or (isinstance(pos_exit, date) and d < pos_exit)
            )
            if is_open_on_d:
                code = str(t["_code"])
                entry_price = float(t["_entry_price"])  # type: ignore[arg-type]
                entry_shares = int(t["_entry_shares"])  # type: ignore[call-overload]
                entry_adj = _pos(t["_entry_adj"])
                cur_close, cur_adj = _quote_as_of(quote_index.get(code), d)
                if cur_close is None:
                    cur_close = entry_price
                    cur_adj = entry_adj
                adj_ratio = (
                    cur_adj / entry_adj
                    if entry_adj is not None and cur_adj is not None
                    else 1.0
                )
                lot_mv = entry_shares * cur_close * adj_ratio
                market_value += lot_mv
                pos_count += 1

        equity = cash + market_value
        nav = equity / units if units > 1e-6 else 1.0
        if not math.isfinite(nav):
            nav = 1.0
        if prev_nav is not None and prev_nav > 0:
            daily_returns.append(nav / prev_nav - 1.0)
        prev_nav = nav
        if nav > running_peak_nav:
            running_peak_nav = nav
        drawdown = (nav / running_peak_nav - 1.0) if running_peak_nav > 0 else 0.0
        if drawdown < max_drawdown:
            max_drawdown = drawdown
            max_drawdown_date = d
        exposure = max(0.0, market_value / equity) if equity > 0 else 0.0

        b_close = bench_map.get(d)
        if b_close is not None:
            last_bench_close = b_close
        if last_bench_close is not None:
            if bench_base is None:
                bench_base = last_bench_close
            bench_nav: float | None = (
                last_bench_close / bench_base if bench_base > 0 else None
            )
        else:
            bench_nav = None

        nav_series.append(
            {
                "trade_date": d,
                "equity": round(equity, 2),
                "cash": round(cash, 2),
                "market_value": round(market_value, 2),
                "nav": round(nav, 6),
                "cumulative_return": round(nav - 1.0, 6),
                "drawdown": round(drawdown, 6),
                "exposure": round(exposure, 4),
                "positions": pos_count,
                "benchmark_nav": _round_opt(bench_nav, 6),
                "signal_regime": regime_map.get(d),
            }
        )

    if account_row is not None and min_cash < -0.01:
        warnings.append(
            {
                "code": "CAPITAL_EXCEEDED",
                "severity": "warning",
                "message": (
                    f"账户现金一度出现负值（最低 ¥{min_cash:,.0f}），"
                    "请检查是否遗漏入金记录或前往账户区校准净资产/现金。"
                ),
            }
        )

    last_point = nav_series[-1]
    current_equity = float(last_point["equity"])  # type: ignore[arg-type]
    current_cash = float(last_point["cash"])  # type: ignore[arg-type]
    current_mv = float(last_point["market_value"])  # type: ignore[arg-type]
    current_exposure = float(last_point["exposure"])  # type: ignore[arg-type]
    last_nav = float(last_point["nav"])  # type: ignore[arg-type]
    total_return = last_nav - 1.0
    total_pnl = current_equity - (effective_capital + cum_net_ext)

    # Open positions & unrealized PnL.
    open_positions: list[dict[str, object]] = []
    total_unrealized_pnl = 0.0
    for t in parsed_trades:
        if bool(t["_is_closed"]):
            continue
        code = str(t["_code"])
        open_entry = t["_entry_date"]
        assert isinstance(open_entry, date)
        entry_price = float(t["_entry_price"])  # type: ignore[arg-type]
        entry_shares = int(t["_entry_shares"])  # type: ignore[call-overload]
        cost_basis = float(t["_cost"]) + float(t["_buy_fee"])  # type: ignore[arg-type]
        entry_adj = _pos(t["_entry_adj"])
        cur_close, cur_adj = _quote_as_of(quote_index.get(code), end_date)
        if cur_close is None:
            cur_close = entry_price
            cur_adj = entry_adj
        adj_ratio = (
            cur_adj / entry_adj
            if entry_adj is not None and cur_adj is not None
            else 1.0
        )
        mv = entry_shares * cur_close * adj_ratio
        unr_pnl = mv - cost_basis
        unr_ret = unr_pnl / cost_basis if cost_basis > 0 else None
        total_unrealized_pnl += unr_pnl
        ref = references.get(code, {})
        weight = (mv / current_equity) if current_equity > 0 else None
        open_positions.append(
            {
                "trade_id": int(t["id"]),  # type: ignore[call-overload]
                "ts_code": code,
                "name": ref.get("name"),
                "industry_l1": ref.get("industry_l1"),
                "strategy_id": t.get("linked_strategy_id"),
                "entry_date": open_entry,
                "entry_price": entry_price,
                "entry_shares": entry_shares,
                "current_close": round(cur_close, 4),
                "market_value": round(mv, 2),
                "cost_basis": round(cost_basis, 2),
                "weight": _round_opt(weight, 4),
                "unrealized_pnl": round(unr_pnl, 2),
                "unrealized_return_pct": _round_opt(unr_ret, 6),
                "holding_trading_days": int(t["_holding_days"]),  # type: ignore[call-overload]
            }
        )
    open_positions.sort(key=lambda r: -(float(r["market_value"] or 0.0)))  # type: ignore[arg-type]

    # Risk & trade-quality stats.
    n_sessions = len(sessions)
    ann_return: float | None = None
    if n_sessions >= 5 and last_nav > 0:
        exponent = math.log(last_nav) * (252.0 / max(n_sessions - 1, 1))
        if exponent < 700.0:
            ann_return = _round_opt(math.expm1(exponent), 6)
    sharpe: float | None = None
    if len(daily_returns) >= 4:
        mean_r = sum(daily_returns) / len(daily_returns)
        var_r = sum((r - mean_r) ** 2 for r in daily_returns) / (
            len(daily_returns) - 1
        )
        std_r = math.sqrt(var_r)
        if std_r > 1e-12:
            sharpe = _round_opt((mean_r / std_r) * math.sqrt(252.0), 4)

    last_bench_nav = _finite(last_point.get("benchmark_nav"))
    benchmark_return = (
        _round_opt(last_bench_nav - 1.0, 6) if last_bench_nav is not None else None
    )
    excess_return = (
        _round_opt(total_return - benchmark_return, 6)
        if benchmark_return is not None
        else None
    )

    closed_trades = [t for t in parsed_trades if bool(t["_is_closed"])]
    wins = [
        float(t["_realized_pnl"])  # type: ignore[arg-type]
        for t in closed_trades
        if float(t["_realized_pnl"]) > 0  # type: ignore[arg-type]
    ]
    losses = [
        abs(float(t["_realized_pnl"]))  # type: ignore[arg-type]
        for t in closed_trades
        if float(t["_realized_pnl"]) < 0  # type: ignore[arg-type]
    ]
    win_rate = (len(wins) / len(closed_trades)) if closed_trades else None
    profit_loss_ratio: float | None = None
    if wins and losses:
        profit_loss_ratio = (sum(wins) / len(wins)) / (sum(losses) / len(losses))
    avg_hold = (
        sum(int(t["_holding_days"]) for t in closed_trades) / len(closed_trades)  # type: ignore[call-overload]
        if closed_trades
        else None
    )
    excess_topk_list = [
        float(t["realized_return_pct"]) - float(t["benchmark_topk_return_pct"])  # type: ignore[arg-type]
        for t in closed_trades
        if _finite(t.get("realized_return_pct")) is not None
        and _finite(t.get("benchmark_topk_return_pct")) is not None
    ]
    avg_excess_topk = (
        sum(excess_topk_list) / len(excess_topk_list) if excess_topk_list else None
    )

    # Monthly returns.
    month_buckets: dict[str, list[dict[str, object]]] = {}
    for pt in nav_series:
        dt = pt["trade_date"]
        assert isinstance(dt, date)
        month_buckets.setdefault(dt.strftime("%Y-%m"), []).append(pt)
    month_trade_counts: dict[str, int] = {}
    for t in parsed_trades:
        ed = t["_entry_date"]
        assert isinstance(ed, date)
        mk = ed.strftime("%Y-%m")
        month_trade_counts[mk] = month_trade_counts.get(mk, 0) + 1

    monthly_returns: list[dict[str, object]] = []
    prev_month_nav = 1.0
    prev_month_equity = effective_capital + pre_ext + pre_cal
    prev_month_bench: float | None = None
    for mk in sorted(month_buckets):
        last_m = month_buckets[mk][-1]
        end_nav = float(last_m["nav"])  # type: ignore[arg-type]
        end_eq = float(last_m["equity"])  # type: ignore[arg-type]
        end_bench = _finite(last_m.get("benchmark_nav"))
        if prev_month_bench is None:
            first_m_bench = next(
                (
                    val
                    for pt in month_buckets[mk]
                    if (val := _finite(pt.get("benchmark_nav"))) is not None
                ),
                None,
            )
            prev_month_bench = first_m_bench
        m_ret = (end_nav / prev_month_nav - 1.0) if prev_month_nav > 0 else 0.0
        m_bench_ret = (
            (end_bench / prev_month_bench - 1.0)
            if end_bench is not None
            and prev_month_bench is not None
            and prev_month_bench > 0
            else None
        )
        m_excess = (m_ret - m_bench_ret) if m_bench_ret is not None else None
        monthly_returns.append(
            {
                "month": mk,
                "portfolio_return": round(m_ret, 6),
                "benchmark_return": _round_opt(m_bench_ret, 6),
                "excess_return": _round_opt(m_excess, 6),
                "pnl": round(
                    (end_eq - prev_month_equity) - month_ext_flows.get(mk, 0.0), 2
                ),
                "trade_count": month_trade_counts.get(mk, 0),
            }
        )
        prev_month_nav = end_nav
        prev_month_equity = end_eq
        if end_bench is not None:
            prev_month_bench = end_bench

    # Symbol attribution.
    sym_stats: dict[str, dict[str, object]] = {}
    open_unr_by_code: dict[str, float] = {}
    for pos in open_positions:
        c = str(pos["ts_code"])
        open_unr_by_code[c] = open_unr_by_code.get(c, 0.0) + float(
            pos["unrealized_pnl"]  # type: ignore[arg-type]
        )
    for t in parsed_trades:
        c = str(t["_code"])
        ref = references.get(c, {})
        sym_bucket = sym_stats.setdefault(
            c,
            {
                "ts_code": c,
                "name": ref.get("name"),
                "trade_count": 0,
                "closed_count": 0,
                "open_count": 0,
                "wins": 0,
                "realized_pnl": 0.0,
            },
        )
        sym_bucket["trade_count"] = int(sym_bucket["trade_count"]) + 1  # type: ignore[call-overload]
        if bool(t["_is_closed"]):
            rpnl = float(t["_realized_pnl"])  # type: ignore[arg-type]
            sym_bucket["closed_count"] = int(sym_bucket["closed_count"]) + 1  # type: ignore[call-overload]
            sym_bucket["realized_pnl"] = float(sym_bucket["realized_pnl"]) + rpnl  # type: ignore[arg-type]
            if rpnl > 0:
                sym_bucket["wins"] = int(sym_bucket["wins"]) + 1  # type: ignore[call-overload]
        else:
            sym_bucket["open_count"] = int(sym_bucket["open_count"]) + 1  # type: ignore[call-overload]

    symbol_attribution: list[dict[str, object]] = []
    for c, st in sym_stats.items():
        realized_c = float(st["realized_pnl"])  # type: ignore[arg-type]
        unrealized_c = open_unr_by_code.get(c, 0.0)
        closed_c = int(st["closed_count"])  # type: ignore[call-overload]
        wins_c = int(st["wins"])  # type: ignore[call-overload]
        symbol_attribution.append(
            {
                "ts_code": c,
                "name": st["name"],
                "trade_count": int(st["trade_count"]),  # type: ignore[call-overload]
                "closed_count": closed_c,
                "open_count": int(st["open_count"]),  # type: ignore[call-overload]
                "realized_pnl": round(realized_c, 2),
                "unrealized_pnl": round(unrealized_c, 2),
                "total_pnl": round(realized_c + unrealized_c, 2),
                "win_rate": _round_opt(wins_c / closed_c, 4) if closed_c > 0 else None,
            }
        )
    symbol_attribution.sort(key=lambda r: -(float(r["total_pnl"])))  # type: ignore[arg-type]

    # Regime attribution (by regime_at_entry).
    open_unr_by_trade = {
        int(p["trade_id"]): float(p["unrealized_pnl"])  # type: ignore[call-overload, arg-type]
        for p in open_positions
    }
    reg_stats: dict[str, dict[str, object]] = {}
    for t in parsed_trades:
        reg_key = str(t.get("regime_at_entry") or "UNKNOWN")
        reg_bucket = reg_stats.setdefault(
            reg_key,
            {
                "regime": reg_key,
                "trade_count": 0,
                "closed_count": 0,
                "wins": 0,
                "returns": [],
                "total_pnl": 0.0,
            },
        )
        reg_bucket["trade_count"] = int(reg_bucket["trade_count"]) + 1  # type: ignore[call-overload]
        if bool(t["_is_closed"]):
            rpnl = float(t["_realized_pnl"])  # type: ignore[arg-type]
            reg_bucket["closed_count"] = int(reg_bucket["closed_count"]) + 1  # type: ignore[call-overload]
            reg_bucket["total_pnl"] = float(reg_bucket["total_pnl"]) + rpnl  # type: ignore[arg-type]
            if rpnl > 0:
                reg_bucket["wins"] = int(reg_bucket["wins"]) + 1  # type: ignore[call-overload]
            r_list = reg_bucket["returns"]
            assert isinstance(r_list, list)
            r_list.append(float(t["_closed_return_pct"]))  # type: ignore[arg-type]
        else:
            reg_bucket["total_pnl"] = float(reg_bucket["total_pnl"]) + (  # type: ignore[arg-type]
                open_unr_by_trade.get(int(t["id"]), 0.0)  # type: ignore[call-overload]
            )

    regime_attribution: list[dict[str, object]] = []
    for reg_key, st in reg_stats.items():
        closed_r = int(st["closed_count"])  # type: ignore[call-overload]
        wins_r = int(st["wins"])  # type: ignore[call-overload]
        out_returns = st["returns"]
        assert isinstance(out_returns, list)
        regime_attribution.append(
            {
                "regime": reg_key,
                "trade_count": int(st["trade_count"]),  # type: ignore[call-overload]
                "closed_count": closed_r,
                "win_rate": _round_opt(wins_r / closed_r, 4) if closed_r > 0 else None,
                "avg_return_pct": (
                    _round_opt(sum(out_returns) / len(out_returns), 6)
                    if out_returns
                    else None
                ),
                "total_pnl": round(float(st["total_pnl"]), 2),  # type: ignore[arg-type]
            }
        )
    regime_attribution.sort(key=lambda r: -(float(r["total_pnl"])))  # type: ignore[arg-type]

    return {
        "has_trades": True,
        "strategy_id": effective_strategy_id,
        "account_id": account_id,
        "account_name": account_name,
        "benchmark": benchmark,
        "include_fees": include_fees,
        "start_date": start_date,
        "end_date": end_date,
        "capital_source": capital_source,
        "warnings": warnings,
        "kpis": {
            "initial_capital": round(effective_capital, 2),
            "net_deposits": round(net_deposits, 2),
            "calibration_total": round(calibration_total, 2),
            "last_calibration_date": last_calibration_date,
            "current_equity": round(current_equity, 2),
            "current_cash": round(current_cash, 2),
            "current_market_value": round(current_mv, 2),
            "current_exposure": round(current_exposure, 4),
            "total_return": round(total_return, 6),
            "annualized_return": ann_return,
            "max_drawdown": round(max_drawdown, 6),
            "max_drawdown_date": max_drawdown_date,
            "sharpe_ratio": sharpe,
            "total_pnl": round(total_pnl, 2),
            "realized_pnl": round(total_realized_pnl, 2),
            "unrealized_pnl": round(total_unrealized_pnl, 2),
            "total_estimated_fees": round(total_estimated_fees, 2),
            "benchmark_return": benchmark_return,
            "excess_return": excess_return,
            "total_trades": len(parsed_trades),
            "open_trades": len(open_positions),
            "closed_trades": len(closed_trades),
            "win_rate": _round_opt(win_rate, 4),
            "profit_loss_ratio": _round_opt(profit_loss_ratio, 4),
            "avg_holding_days": _round_opt(avg_hold, 2),
            "avg_excess_vs_topk": _round_opt(avg_excess_topk, 6),
        },
        "nav_series": nav_series,
        "monthly_returns": monthly_returns,
        "open_positions": open_positions,
        "symbol_attribution": symbol_attribution,
        "regime_attribution": regime_attribution,
    }


def compute_account_summary(
    database_path: Path,
    store: ParquetStore,
    account_row: dict[str, object],
    *,
    as_of: date | None = None,
) -> dict[str, object]:
    """Compute a unified derived net-asset summary for one trading account."""
    acc_id = int(account_row["id"])  # type: ignore[call-overload]
    include_fees = bool(account_row["include_fees"])
    perf = compute_journal_performance(
        database_path,
        store,
        account_id=acc_id,
        include_fees=include_fees,
        as_of=as_of,
    )
    kpis = perf["kpis"]
    assert isinstance(kpis, dict)
    init_cap = float(account_row["initial_capital"])  # type: ignore[arg-type]
    net_dep = float(kpis["net_deposits"])
    return {
        "id": acc_id,
        "name": str(account_row["name"]),
        "initial_capital": round(init_cap, 2),
        "strategy_id": (
            str(account_row["strategy_id"])
            if account_row.get("strategy_id")
            else None
        ),
        "include_fees": include_fees,
        "is_default": bool(account_row["is_default"]),
        "note": (
            str(account_row["note"]) if account_row.get("note") is not None else None
        ),
        "created_at": str(account_row["created_at"]),
        "updated_at": str(account_row["updated_at"]),
        "as_of_date": perf.get("end_date"),
        "net_deposits": round(net_dep, 2),
        "net_capital": round(init_cap + net_dep, 2),
        "calibration_total": round(float(kpis["calibration_total"]), 2),
        "last_calibration_date": kpis.get("last_calibration_date"),
        "current_equity": round(float(kpis["current_equity"]), 2),
        "current_cash": round(float(kpis["current_cash"]), 2),
        "current_market_value": round(float(kpis["current_market_value"]), 2),
        "current_exposure": round(float(kpis["current_exposure"]), 4),
        "total_pnl": round(float(kpis["total_pnl"]), 2),
        "total_return": round(float(kpis["total_return"]), 6),
        "open_trades_count": int(kpis["open_trades"]),
        "total_trades_count": int(kpis["total_trades"]),
    }
