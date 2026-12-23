from datetime import date, timedelta

import polars as pl
from polars.testing import assert_frame_equal

from quant_engine.regime.macro import MacroRegime, compute_macro_regime


def _days(count: int, start: date = date(2024, 1, 2)) -> list[date]:
    out: list[date] = []
    cur = start
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur)
        cur += timedelta(days=1)
    return out


def _synth_data(
    days: list[date],
    *,
    index_code: str = "000985.CSI",
    index_closes: list[float],
    index_amounts: list[float],
    stock_closes: list[float],
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    idx = pl.DataFrame(
        {
            "index_code": [index_code] * len(days),
            "trade_date": days,
            "close": index_closes,
            "amount": index_amounts,
        }
    )
    bars = pl.DataFrame(
        {
            "ts_code": ["600001.SH"] * len(days),
            "trade_date": days,
            "close": stock_closes,
            "adj_factor": [1.0] * len(days),
            "is_suspended": [False] * len(days),
        }
    )
    cal = pl.DataFrame({"trade_date": days})
    return idx, bars, cal


def test_macro_regime_strict_causality_on_truncation() -> None:
    days = _days(160)
    idx_c = [100.0 + i * 0.2 for i in range(130)] + [126.0 - i * 2.0 for i in range(30)]
    idx_a = [1e10] * 160
    stk_c = [10.0 + i * 0.05 for i in range(130)] + [16.5 - i * 0.5 for i in range(30)]
    idx, bars, cal = _synth_data(
        days, index_closes=idx_c, index_amounts=idx_a, stock_closes=stk_c
    )
    full = compute_macro_regime(idx, bars, cal)
    cut = 135
    truncated = compute_macro_regime(
        idx.filter(pl.col("trade_date") <= days[cut - 1]),
        bars.filter(pl.col("trade_date") <= days[cut - 1]),
        cal.filter(pl.col("trade_date") <= days[cut - 1]),
    )
    assert_frame_equal(full.head(cut), truncated)


def test_macro_regime_breadth_thrust_fast_unlock_and_5day_hysteresis() -> None:
    days = _days(140)
    # 125 flat/weak days (MACRO_DEFENSIVE), 1 thrust day (brd20=1.0, amt_ratio>=1.05),
    # then 6 weak days (4 days stay MACRO_BULL, 5th day flips to MACRO_DEFENSIVE).
    idx_c = [100.0] * 125 + [101.0] + [90.0] * 14
    idx_a = [1e10] * 125 + [3e10] + [1e10] * 14
    stk_c = [10.0] * 125 + [12.0] + [8.0] * 14
    idx, bars, cal = _synth_data(
        days, index_closes=idx_c, index_amounts=idx_a, stock_closes=stk_c
    )
    out = compute_macro_regime(idx, bars, cal)
    states = out["macro_regime"].to_list()
    assert states[124] == MacroRegime.MACRO_DEFENSIVE.value
    # Instant unlock on thrust day 125
    assert states[125] == MacroRegime.MACRO_BULL.value
    # First 4 weak days (126..129) keep MACRO_BULL via 5-day hysteresis
    assert states[126:130] == [MacroRegime.MACRO_BULL.value] * 4
    # 5th weak day (130) confirms transition to MACRO_DEFENSIVE
    assert states[130] == MacroRegime.MACRO_DEFENSIVE.value


def test_macro_regime_falls_back_to_000300_when_000985_missing() -> None:
    days = _days(130)
    idx_c = [100.0 + i * 0.5 for i in range(130)]
    idx_a = [1e10] * 130
    stk_c = [10.0 + i * 0.1 for i in range(130)]
    idx, bars, cal = _synth_data(
        days,
        index_code="000300.SH",
        index_closes=idx_c,
        index_amounts=idx_a,
        stock_closes=stk_c,
    )
    out = compute_macro_regime(idx, bars, cal)
    assert out.height == 130
    assert out["macro_regime"][-1] == MacroRegime.MACRO_BULL.value


def test_macro_regime_causal_when_primary_index_starts_later_than_fallback() -> None:
    days = _days(160)
    idx_300 = pl.DataFrame(
        {
            "index_code": ["000300.SH"] * 160,
            "trade_date": days,
            "close": [100.0 + i * 0.5 for i in range(160)],
            "amount": [1e10] * 160,
        }
    )
    idx_985 = pl.DataFrame(
        {
            "index_code": ["000985.CSI"] * 20,
            "trade_date": days[140:],
            "close": [100.0] * 20,
            "amount": [1e10] * 20,
        }
    )
    idx_all = pl.concat([idx_300, idx_985])
    bars = pl.DataFrame(
        {
            "ts_code": ["600001.SH"] * 160,
            "trade_date": days,
            "close": [10.0 + i * 0.1 for i in range(160)],
            "adj_factor": [1.0] * 160,
            "is_suspended": [False] * 160,
        }
    )
    cal = pl.DataFrame({"trade_date": days})
    cut = 135
    full = compute_macro_regime(idx_all, bars, cal).head(cut)
    truncated = compute_macro_regime(
        idx_all.filter(pl.col("trade_date") <= days[cut - 1]),
        bars.filter(pl.col("trade_date") <= days[cut - 1]),
        cal.filter(pl.col("trade_date") <= days[cut - 1]),
    )
    assert_frame_equal(full, truncated)
