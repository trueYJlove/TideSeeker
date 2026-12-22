from datetime import date, timedelta

import polars as pl
from polars.testing import assert_frame_equal

from quant_engine.regime.sentiment import (
    ShortTermState,
    compute_short_term_sentiment,
    suggested_position_guidance,
)


def _dates(count: int) -> list[date]:
    return [date(2025, 1, 2) + timedelta(days=i) for i in range(count)]


def _uniform_panel(
    days: list[date],
    daily_returns: list[float],
    *,
    num_stocks: int = 100,
    lu_on_day: dict[int, int] | None = None,
    ld_on_day: dict[int, int] | None = None,
    panic_on_day: dict[int, int] | None = None,
    up_on_day: dict[int, int] | None = None,
    prev_lu_ret_on_day: dict[int, float] | None = None,
) -> pl.DataFrame:
    lu_on_day = lu_on_day or {}
    ld_on_day = ld_on_day or {}
    panic_on_day = panic_on_day or {}
    up_on_day = up_on_day or {}
    prev_lu_ret_on_day = prev_lu_ret_on_day or {}

    rows: list[dict[str, object]] = []
    prev_close = {i: 10.0 for i in range(num_stocks)}
    prev_lu: set[int] = set()
    for t, (day, base_ret) in enumerate(zip(days, daily_returns, strict=True)):
        lu_n = lu_on_day.get(t, 0)
        ld_n = ld_on_day.get(t, 0)
        panic_n = panic_on_day.get(t, 0)
        up_n = up_on_day.get(t, None)
        next_lu: set[int] = set()
        for i in range(num_stocks):
            pre = prev_close[i]
            up_lim = round(pre * 1.1, 2)
            dn_lim = round(pre * 0.9, 2)
            if i < lu_n:
                close = up_lim
                next_lu.add(i)
            elif i in prev_lu and t in prev_lu_ret_on_day:
                close = round(pre * (1.0 + prev_lu_ret_on_day[t]), 2)
            elif ld_n > 0 and i >= num_stocks - ld_n:
                close = dn_lim
            elif panic_n > 0 and i >= num_stocks - ld_n - panic_n:
                close = round(pre * 0.91, 2)
            elif up_n is not None:
                close = (
                    round(pre * 1.005, 2)
                    if i < up_n
                    else round(pre * 0.995, 2)
                )
            else:
                close = round(pre * (1.0 + base_ret), 4)
            rows.append(
                {
                    "ts_code": f"{600000 + i:06d}.SH",
                    "trade_date": day,
                    "close": close,
                    "pre_close": pre,
                    "adj_factor": 1.0,
                    "up_limit": up_lim,
                    "down_limit": dn_lim,
                    "amount": 1e7,
                    "is_st": False,
                    "is_suspended": False,
                }
            )
            prev_close[i] = close
        prev_lu = next_lu
    return pl.DataFrame(rows)


def test_short_term_ew_trend_states_and_systemic_crash_veto() -> None:
    # 0..60: uptrend -> ew_nav > ew_ma60 on days 59..60 => ST_BULL_ACTIVE at 60
    # 61..90: prolonged decline -> ew_nav < ma20 & ma60 => ST_CASH_DEFENSE
    # 91..93: rebound -> ew_nav > ew_ma20 => ST_OSC_ACTIVE after 2 days
    # 94: mild 6% panic drop (below 12% threshold) -> NOT panic veto!
    # 95: systemic crash 15% drop (>= 12%) -> panic veto => ST_CASH_DEFENSE immediately
    days = _dates(96)
    rets = [0.002] * 61 + [-0.010] * 20 + [-0.002] * 10 + [0.025] * 3 + [0.0, 0.0]
    bars = _uniform_panel(
        days,
        rets,
        num_stocks=100,
        panic_on_day={94: 6, 95: 15},
    )
    regimes = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["OSC_LARGE"] * 96,
            "is_circuit_breaker": [False] * 96,
        }
    )
    out = compute_short_term_sentiment(
        bars, regimes, pl.DataFrame({"trade_date": days})
    )
    assert out["short_term_state"][60] == ShortTermState.ST_BULL_ACTIVE.value
    assert out["short_term_state"][90] == ShortTermState.ST_CASH_DEFENSE.value
    assert out["short_term_state"][93] == ShortTermState.ST_OSC_ACTIVE.value
    assert out["is_panic_veto"][94] is False
    assert out["is_panic_veto"][95] is True
    assert out["short_term_state"][95] == ShortTermState.ST_CASH_DEFENSE.value


def test_bear_ice_point_and_hot_money_pulse_unlock_rebound() -> None:
    days = _dates(70)
    # Sustained decline so ew_nav <= ew_ma20 and ew_nav <= ew_ma60 at days 65..69
    rets = [-0.005] * 65 + [0.0, 0.0, 0.0, 0.0, 0.0]
    # Day 65: quiet bear -> ST_CASH_DEFENSE
    # Day 66: ice-point surge (lu>=1, lud>=2, brd5<=0.38, up>=0.65) -> ST_BEAR_REBOUND
    # Day 67: hot-money pulse (lu>=25, lud>=3, prem>=1.5%, up>=0.55) -> ST_BEAR_REBOUND
    bars = _uniform_panel(
        days,
        rets,
        num_stocks=100,
        lu_on_day={66: 3, 67: 30},
        up_on_day={65: 20, 66: 75, 67: 60},
        prev_lu_ret_on_day={67: 0.04},
    )
    regimes = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["BEAR_RISK_OFF"] * 70,
            "is_circuit_breaker": [False] * 70,
        }
    )
    out = compute_short_term_sentiment(
        bars, regimes, pl.DataFrame({"trade_date": days})
    )
    assert out["short_term_state"][65] == ShortTermState.ST_CASH_DEFENSE.value
    assert out["is_bear_pulse_active"][66] is True
    assert out["short_term_state"][66] == ShortTermState.ST_BEAR_REBOUND.value
    assert out["is_bear_pulse_active"][67] is True
    assert out["short_term_state"][67] == ShortTermState.ST_BEAR_REBOUND.value


def test_short_term_sentiment_is_strictly_causal() -> None:
    days = _dates(80)
    rets = [0.003 if i < 40 else -0.004 for i in range(80)]
    bars = _uniform_panel(
        days,
        rets,
        num_stocks=40,
        lu_on_day={30: 3, 68: 5},
        prev_lu_ret_on_day={31: 0.04, 69: -0.05},
        panic_on_day={75: 10},
    )
    regimes = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": [
                "BULL_SMALL" if i < 45 else "BEAR_RISK_OFF" for i in range(80)
            ],
            "is_circuit_breaker": [False] * 80,
        }
    )
    calendar = pl.DataFrame({"trade_date": days})
    cutoff = days[65]
    full = compute_short_term_sentiment(bars, regimes, calendar).filter(
        pl.col("trade_date") <= cutoff
    )
    truncated = compute_short_term_sentiment(
        bars.filter(pl.col("trade_date") <= cutoff),
        regimes.filter(pl.col("trade_date") <= cutoff),
        calendar.filter(pl.col("trade_date") <= cutoff),
    )
    assert_frame_equal(full, truncated)


def test_ma120_guard_prevents_bull_pullback_liquidation() -> None:
    # 0..119: long steady uptrend so ew_nav > ew_ma120 strongly
    # 120..125: quick sharp pullback -> below ma20 & ma60, STILL above ma120
    #   => ST_OSC_ACTIVE (protected from bull-dip whipsaw liquidation!)
    # 126..155: prolonged bear drop -> below ma20, ma60, AND ma120
    #   => ST_CASH_DEFENSE
    days = _dates(156)
    rets = [0.004] * 120 + [-0.025] * 6 + [-0.015] * 30
    bars = _uniform_panel(days, rets, num_stocks=50)
    regimes = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["OSC_LARGE"] * 156,
            "is_circuit_breaker": [False] * 156,
        }
    )
    out = compute_short_term_sentiment(
        bars, regimes, pl.DataFrame({"trade_date": days})
    )
    assert out["short_term_state"][119] == ShortTermState.ST_BULL_ACTIVE.value
    assert out["short_term_state"][125] == ShortTermState.ST_OSC_ACTIVE.value
    assert out["short_term_state"][155] == ShortTermState.ST_CASH_DEFENSE.value


def test_hysteresis_rebound_hold_panic_cooldown_and_bull_breaker_dampening() -> None:
    # Days 0..61: uptrend so bull confirmed; day 62: mild V0.1 breaker during bull trend
    # must NOT liquidate to cash.
    days_bull = _dates(65)
    bars_bull = _uniform_panel(days_bull, [0.003] * 65, num_stocks=50)
    regimes_bull = pl.DataFrame(
        {
            "trade_date": days_bull,
            "confirmed_regime": ["OSC_LARGE"] * 65,
            "is_circuit_breaker": [i == 62 for i in range(65)],
        }
    )
    out_bull = compute_short_term_sentiment(
        bars_bull, regimes_bull, pl.DataFrame({"trade_date": days_bull})
    )
    assert out_bull["short_term_state"][61] == ShortTermState.ST_BULL_ACTIVE.value
    assert out_bull["is_panic_veto"][62] is False
    assert out_bull["short_term_state"][62] == ShortTermState.ST_BULL_ACTIVE.value

    # Bear rebound hold (3 sessions) prevents 1-day churn back to cash,
    # and systemic crash imposes a 2-session cooldown before re-entry.
    days = _dates(75)
    bars = _uniform_panel(
        days,
        [-0.005] * 65 + [0.0] * 10,
        num_stocks=100,
        lu_on_day={66: 3, 72: 3},
        up_on_day={65: 20, 66: 75, 67: 20, 68: 20, 69: 20, 72: 75},
        panic_on_day={70: 15},
    )
    regimes = pl.DataFrame(
        {
            "trade_date": days,
            "confirmed_regime": ["BEAR_RISK_OFF"] * 75,
            "is_circuit_breaker": [False] * 75,
        }
    )
    out = compute_short_term_sentiment(
        bars, regimes, pl.DataFrame({"trade_date": days})
    )
    assert out["short_term_state"][65] == ShortTermState.ST_CASH_DEFENSE.value
    # Day 66 pulse enters ST_BEAR_REBOUND, holds 67-68 (3 sessions), exits 69
    assert out["short_term_state"][66] == ShortTermState.ST_BEAR_REBOUND.value
    assert out["short_term_state"][67] == ShortTermState.ST_BEAR_REBOUND.value
    assert out["short_term_state"][68] == ShortTermState.ST_BEAR_REBOUND.value
    assert out["short_term_state"][69] == ShortTermState.ST_CASH_DEFENSE.value
    # Day 70 systemic crash sets 2-day cooldown (71, 72 stay cash even on pulse)
    assert out["short_term_state"][70] == ShortTermState.ST_CASH_DEFENSE.value
    assert out["short_term_state"][71] == ShortTermState.ST_CASH_DEFENSE.value
    assert out["short_term_state"][72] == ShortTermState.ST_CASH_DEFENSE.value


def test_position_guidance_mapping() -> None:
    assert suggested_position_guidance(ShortTermState.ST_BULL_ACTIVE.value) == (
        3,
        0.3334,
        1.0,
    )
    assert suggested_position_guidance(ShortTermState.ST_OSC_ACTIVE.value) == (
        2,
        0.3334,
        0.6668,
    )
    assert suggested_position_guidance(ShortTermState.ST_BEAR_REBOUND.value) == (
        2,
        0.25,
        0.5,
    )
    assert suggested_position_guidance(ShortTermState.ST_CASH_DEFENSE.value) == (
        0,
        0.0,
        0.0,
    )
    assert suggested_position_guidance(None) == (0, 0.0, 0.0)
