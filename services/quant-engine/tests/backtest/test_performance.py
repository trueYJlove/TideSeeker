import json
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest


def test_tc10_performance_budget() -> None:
    probe = Path(__file__).with_name("performance_probe.py")
    result = subprocess.run(
        [sys.executable, str(probe)],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    metrics = json.loads(result.stdout)
    assert metrics["rows"] == 6_250_000 and metrics["nav_rows"] == 1250
    assert metrics["quantile_rows"] > 0 and metrics["trades"] > 0
    assert metrics["seconds"] <= 5.0 and metrics["rss_bytes"] <= 1_500_000_000, metrics


def test_end_to_end_flagship_backtest_with_pit_financials_and_gil_jitter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from quant_engine.backtest.run import run_backtest
    from quant_engine.config import initialize_workspace
    from quant_engine.data.store import ParquetStore
    from quant_engine.factors.registry import FactorRegistry
    from quant_engine.strategy.schema import BUILTIN_STRATEGIES, load_strategy

    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(tmp_path))
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    n_stocks, n_days = 500, 400
    sessions: list[date] = []
    cur = date(2022, 1, 4)
    while len(sessions) < n_days:
        if cur.weekday() < 5:
            sessions.append(cur)
        cur += timedelta(days=1)
    codes = [
        f"{600000 + i:06d}.SH" if i < 250 else f"{1 + i - 250:06d}.SZ"
        for i in range(n_stocks)
    ]
    store.write("trade_calendar", pl.DataFrame({"trade_date": sessions}))
    store.write(
        "stock_basic",
        pl.DataFrame(
            {
                "ts_code": codes,
                "name": [f"S{i}" for i in range(n_stocks)],
                "exchange": ["SH" if c.endswith(".SH") else "SZ" for c in codes],
                "board": ["MAIN"] * n_stocks,
                "industry_l1": [f"IND_{i % 20}" for i in range(n_stocks)],
                "list_date": [date(2015, 1, 5)] * n_stocks,
                "delist_date": pl.Series([None] * n_stocks, dtype=pl.Date),
                "is_delisted": [False] * n_stocks,
            }
        ),
    )
    idx_rows = [
        (
            ic,
            d,
            4000.0 + j * 0.5,
            4010.0 + j * 0.5,
            3990.0 + j * 0.5,
            4000.0 + j * 0.5,
            0.001,
            2e11,
        )
        for ic in ("000300.SH", "000852.SH", "000985.CSI")
        for j, d in enumerate(sessions)
    ]
    store.write(
        "index_daily",
        pl.DataFrame(idx_rows, schema=store.schema("index_daily"), orient="row"),
    )
    base = pl.DataFrame({"ts_code": codes, "_i": list(range(n_stocks))}).join(
        pl.DataFrame({"trade_date": sessions, "_j": list(range(n_days))}), how="cross"
    )
    bars = (
        base.with_columns(
            close=(
                10.0
                + (pl.col("_i") % 30)
                + ((pl.col("_i") * 7 + pl.col("_j") * 3) % 19) * 0.15
                + pl.col("_j") * 0.005
            ).cast(pl.Float64)
        )
        .with_columns(
            open=pl.col("close") * 0.998,
            high=pl.col("close") * 1.015,
            low=pl.col("close") * 0.985,
            pre_close=pl.col("close") * 0.999,
            adj_factor=pl.lit(1.0),
            volume=pl.lit(5e6),
            amount=pl.col("close") * 5e6,
            turnover_rate=pl.lit(2.0),
            total_mv=pl.col("close") * 2e8,
            circ_mv=pl.col("close") * 1.5e8,
            up_limit=(pl.col("close") * 1.1).round(2),
            down_limit=(pl.col("close") * 0.9).round(2),
            is_suspended=pl.lit(False),
            is_st=pl.lit(False),
        )
        .drop("_i", "_j")
    )
    for year in sorted({d.year for d in sessions}):
        store.write(
            "daily_bars", bars.filter(pl.col("trade_date").dt.year() == year), year=year
        )
    store.write(
        "valuation_daily",
        bars.select("ts_code", "trade_date", pl.lit(15.0).alias("pe_ttm")),
    )
    q_dates = [
        date(y, m, d)
        for y in (2021, 2022, 2023)
        for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))
    ]
    fin_rows = []
    for q in q_dates:
        ann = q + timedelta(days=25)
        eff = next((d for d in sessions if d > ann), None)
        if eff is None:
            continue
        rt = {3: "Q1", 6: "H1", 9: "Q3", 12: "FY"}[q.month]
        for i, c in enumerate(codes):
            fin_rows.append(
                (
                    c,
                    rt,
                    q,
                    ann,
                    eff,
                    False,
                    1e8 + i * 1e4,
                    1e8,
                    9e7,
                    5e8,
                    6e8,
                    True,
                    0,
                    12.0,
                    0.2,
                    1.1,
                    10.0,
                    12.0,
                    30.0,
                )
            )
    store.write(
        "financial_pit",
        pl.DataFrame(fin_rows, schema=store.schema("financial_pit"), orient="row"),
    )

    registry = FactorRegistry()
    strategy = load_strategy(BUILTIN_STRATEGIES / "a_share_mf_focus_v3.yaml", registry)
    stop = threading.Event()
    jitters_ms: list[float] = []

    def gil_probe() -> None:
        while not stop.is_set():
            t0 = time.perf_counter()
            time.sleep(0.005)
            _ = json.dumps({"status": "ok"})
            jitters_ms.append(max(0.0, (time.perf_counter() - t0 - 0.005) * 1000.0))

    probe = threading.Thread(target=gil_probe, daemon=True)
    probe.start()
    started = time.perf_counter()
    try:
        run_backtest(config, strategy, registry, sessions[180], sessions[-1])
    finally:
        elapsed = time.perf_counter() - started
        stop.set()
        probe.join(timeout=2.0)

    assert elapsed < 4.0, f"Flagship backtest took {elapsed:.3f}s"
    assert jitters_ms, "GIL probe collected no samples"
    assert max(jitters_ms) < 50.0, f"Max GIL jitter {max(jitters_ms):.2f}ms >= 50ms"
