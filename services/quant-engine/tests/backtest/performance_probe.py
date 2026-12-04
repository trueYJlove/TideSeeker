"""Isolated TC-10 measurement of both layers on 6.25 million signal rows."""

import ctypes
import json
import sys
from datetime import date, timedelta
from time import perf_counter

import polars as pl

from quant_engine.backtest.run import validate_ranked_signals

_ASSETS = 5000
_SESSIONS = 1250


def _peak_rss() -> int:
    if sys.platform == "win32":

        class Counters(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_uint32), ("page_faults", ctypes.c_uint32)] + [
                (name, ctypes.c_size_t)
                for name in (
                    "peak_working_set",
                    "working_set",
                    "peak_paged",
                    "paged",
                    "peak_nonpaged",
                    "nonpaged",
                    "pagefile",
                    "peak_pagefile",
                )
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        get_counters = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
        get_counters.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(Counters),
            ctypes.c_uint32,
        ]
        get_counters.restype = ctypes.c_int
        if not get_counters(ctypes.c_void_p(-1), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(counters.peak_working_set)

    import resource

    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(usage) * (1 if sys.platform == "darwin" else 1024)


def main() -> None:
    dates = [date(2020, 1, 2) + timedelta(days=i) for i in range(_SESSIONS)]
    states = ("BULL_LARGE", "BULL_SMALL", "OSC_LARGE", "OSC_SMALL", "BEAR_RISK_OFF")
    regimes = [states[(i // 50) % len(states)] for i in range(_SESSIONS)]
    plans = pl.DataFrame(
        {
            "trade_date": dates,
            "confirmed_regime": regimes,
            "top_k": [0 if state == "BEAR_RISK_OFF" else 20 for state in regimes],
        }
    )
    codes = pl.Series([f"{i:06d}.SZ" for i in range(_ASSETS)])
    i = pl.int_range(_ASSETS * _SESSIONS, dtype=pl.Int32)
    asset, session = i // _SESSIONS, i % _SESSIONS
    base = pl.select(
        pl.lit(codes).gather(asset).alias("ts_code"),
        pl.lit(pl.Series(dates)).gather(session).alias("trade_date"),
        (10 + session.cast(pl.Float64) * (_ASSETS - asset) / 100_000).alias("open"),
        (asset + 1).alias("rank_no"),
    )
    ranked = base.select("ts_code", "trade_date", "rank_no")
    bars = base.with_columns(
        close=pl.col("open"),
        adj_factor=pl.lit(1.0),
        is_suspended=pl.lit(False),
        volume=pl.lit(1_000.0),
        up_limit=pl.when(pl.col("rank_no") % 61 == 0)
        .then(pl.col("open"))
        .otherwise(float("inf")),
        down_limit=pl.lit(0.0),
    ).drop("rank_no")
    del base
    started = perf_counter()
    outcome = validate_ranked_signals(
        bars, ranked, plans, dates, start=dates[0], end=dates[-1]
    )
    elapsed = perf_counter() - started
    print(
        json.dumps(
            {
                "seconds": elapsed,
                "rss_bytes": _peak_rss(),
                "rows": bars.height,
                "quantile_rows": outcome.quantile_stats.height,
                "nav_rows": outcome.portfolio.daily_nav.height,
                "trades": outcome.portfolio.trades.height,
            }
        )
    )


if __name__ == "__main__":
    main()
