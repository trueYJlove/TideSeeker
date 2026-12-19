"""Seed a temporary Parquet workspace for the desktop real-engine E2E test."""

from __future__ import annotations

import math
from datetime import date, timedelta

import polars as pl

from quant_engine.config import initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.db.sqlite import initialize_database, transaction


def sessions(start: date, count: int) -> list[date]:
    values: list[date] = []
    current = start
    while len(values) < count:
        if current.weekday() < 5:
            values.append(current)
        current += timedelta(days=1)
    return values


def main() -> None:
    config = initialize_workspace()
    initialize_database(config.database_path)
    with transaction(config.database_path) as db:
        db.execute(
            """INSERT INTO data_sync_runs (id, provider, sync_scope, status, created_at)
            VALUES ('smoke-sync-failed', 'local_parquet', 'smoke', 'FAILED',
                    '2025-09-10T00:00:00Z')"""
        )
        db.execute(
            """INSERT INTO sync_checkpoints (run_id, sync_scope, partition_key, status)
            VALUES ('smoke-sync-failed', 'smoke', '2025', 'FAILED')"""
        )
    store = ParquetStore(config.data_dir)
    days = sessions(date(2025, 1, 2), 180)
    codes = ("000001.SZ", "000002.SZ", "600000.SH")
    names = ("合成样本甲", "合成样本乙", "合成样本丙")
    industries = ("先进制造", "消费服务", "信息技术")

    bar_rows: list[tuple[object, ...]] = []
    valuation_rows: list[tuple[object, ...]] = []
    stock_rows: list[tuple[object, ...]] = []
    previous_prices = [10.0 + asset * 5 for asset in range(len(codes))]
    for asset, code in enumerate(codes):
        stock_rows.append(
            (
                code,
                names[asset],
                "SH" if code.endswith("SH") else "SZ",
                "MAIN",
                industries[asset],
                date(2000, 1, 4),
                None,
                False,
            )
        )
        for index, day in enumerate(days):
            previous = previous_prices[asset]
            close = (
                10.0
                + asset * 5
                + index * (0.018 + asset * 0.003)
                + 0.22 * math.sin(index / 4.5 + asset * 0.7)
            )
            opening = previous * (1 + 0.001 * math.cos(index + asset))
            amount = (40_000_000 + asset * 2_000_000 + (index % 11) * 500_000)
            volume = amount / close
            bar_rows.append(
                (
                    code,
                    day,
                    opening,
                    max(opening, close) * 1.015,
                    min(opening, close) * 0.985,
                    close,
                    previous,
                    1.0,
                    volume,
                    amount,
                    1.0 + asset * 0.15 + (index % 7) * 0.03,
                    8_000_000_000.0 + asset * 1_000_000_000.0,
                    6_000_000_000.0 + asset * 800_000_000.0,
                    round(previous * 1.1, 2),
                    round(previous * 0.9, 2),
                    False,
                    False,
                )
            )
            valuation_rows.append((code, day, 12.0 + asset * 4.0))
            previous_prices[asset] = close

    store.write(
        "daily_bars",
        pl.DataFrame(bar_rows, schema=store.schema("daily_bars"), orient="row"),
        year=2025,
    )
    store.write(
        "stock_basic",
        pl.DataFrame(stock_rows, schema=store.schema("stock_basic"), orient="row"),
    )
    store.write(
        "valuation_daily",
        pl.DataFrame(
            valuation_rows, schema=store.schema("valuation_daily"), orient="row"
        ),
    )
    store.write(
        "trade_calendar",
        pl.DataFrame({"trade_date": days}, schema=store.schema("trade_calendar")),
    )

    financial_rows: list[tuple[object, ...]] = []
    for asset, code in enumerate(codes):
        for period, effective, profit in (
            (date(2023, 12, 31), date(2024, 4, 25), 10_000_000.0 + asset * 1_000_000),
            (date(2024, 12, 31), date(2025, 4, 25), 13_000_000.0 + asset * 1_500_000),
        ):
            financial_rows.append(
                (
                    code,
                    "ANNUAL",
                    period,
                    effective - timedelta(days=1),
                    effective,
                    False,
                    profit,
                    profit,
                    profit * 0.82,
                    85_000_000.0 + asset * 3_000_000,
                    95_000_000.0 + asset * 4_000_000,
                    False,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                )
            )
    store.write(
        "financial_pit",
        pl.DataFrame(
            financial_rows, schema=store.schema("financial_pit"), orient="row"
        ),
    )

    index_rows: list[tuple[object, ...]] = []
    index_codes = ("000300.SH", "000852.SH", "000985.CSI")
    for index, day in enumerate(days):
        for asset, code in enumerate(index_codes):
            base = 3_200.0 if asset == 0 else 5_500.0 if asset == 1 else 6_000.0
            close = base + index * (0.8 + asset * 0.2) + 9.0 * math.sin(index / 7 + asset)
            prior = close - 1.5 - 1.0 * math.cos(index / 6 + asset)
            index_rows.append(
                (
                    code,
                    day,
                    prior,
                    max(prior, close) * 1.004,
                    min(prior, close) * 0.996,
                    close,
                    (close / prior - 1) * 100,
                    100_000_000_000.0 + (index % 15) * 1_000_000_000,
                )
            )
    store.write(
        "index_daily",
        pl.DataFrame(index_rows, schema=store.schema("index_daily"), orient="row"),
    )


if __name__ == "__main__":
    main()
