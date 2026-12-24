"""Isolated cross-asset ETF synchronization via BaoStock."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import polars as pl

from quant_engine.config import WorkspaceConfig
from quant_engine.data.base import (
    DEFAULT_ETF_SYNC_CODES,
    DateRange,
    Partition,
    Row,
    as_date,
)
from quant_engine.data.etl import merge_etf_bars
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.store import ParquetStore, SnapshotReader


def _etf_frame(schema: pl.Schema, rows: Sequence[Row]) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                key: as_date(row.get(key)) if dtype == pl.Date else row.get(key)
                for key, dtype in schema.items()
            }
            for row in rows
        ],
        schema=schema,
        strict=False,
    )


def sync_etf_bars(
    config: WorkspaceConfig,
    *,
    start: date = date(2013, 1, 1),
    end: date | None = None,
    codes: Sequence[str] = DEFAULT_ETF_SYNC_CODES,
    provider: BaoStockProvider | None = None,
) -> dict[str, object]:
    """Fetch cross-asset ETF bars and atomically publish into etf_bars only.

    Never modifies daily_bars, stock_basic, market_regime_daily, or sync_provenance.
    """
    if end is None:
        end = date.today()
    if end < start:
        raise ValueError("End date must be on or after start date")
    unique_codes = list(
        dict.fromkeys(str(c).strip().upper() for c in codes if str(c).strip())
    )
    if not unique_codes:
        raise ValueError("At least one ETF code is required")

    owns_provider = provider is None
    source = provider if provider is not None else BaoStockProvider()
    window = DateRange(start, end)
    rows: list[Row] = []
    counts: dict[str, int] = {}
    try:
        for code in unique_codes:
            batch = source.fetch(Partition("etf", code), window)
            fetched = batch.get("etf_bars", [])
            counts[code] = len(fetched)
            rows.extend(fetched)
    finally:
        if owns_provider:
            source.close()

    store = ParquetStore(config.data_dir)
    if rows:
        incoming_frame = _etf_frame(store.schema("etf_bars"), rows)

        def build(
            read: SnapshotReader,
        ) -> list[tuple[str, pl.DataFrame, int | None]]:
            merged = merge_etf_bars(read("etf_bars"), incoming_frame)
            return [("etf_bars", merged, None)]

        store.apply_updates(build)

    bounds = store.etf_date_bounds()
    return {
        "status": "DONE",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "codes": unique_codes,
        "rows_fetched": len(rows),
        "per_code": counts,
        "etf_date_bounds": (
            {"start": bounds[0].isoformat(), "end": bounds[1].isoformat()}
            if bounds is not None
            else None
        ),
    }
