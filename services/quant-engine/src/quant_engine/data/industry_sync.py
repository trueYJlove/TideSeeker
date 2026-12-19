"""Dedicated historical industry snapshot synchronization and atomic publication."""

from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import polars as pl

from quant_engine.config import WorkspaceConfig
from quant_engine.data.ashare_rules import normalize_code
from quant_engine.data.base import Row, as_date
from quant_engine.data.generations import pin_publication
from quant_engine.data.industry_history import (
    INDUSTRY_HISTORY_SCHEMA,
    INDUSTRY_SNAPSHOT_SCHEMA,
    empty_industry_history,
    empty_industry_snapshots,
    merge_industry_history,
    merge_industry_snapshots,
)
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.store import ParquetStore, SnapshotReader
from quant_engine.data.sync_state import sync_writer

Cadence = Literal["snapshot", "monthly", "quarterly", "weekly"]
IndustryProvider = Literal["baostock", "local_parquet"]
Update = tuple[str, pl.DataFrame, int | None]


def sample_snapshot_dates(
    start: date, end: date, cadence: Cadence = "snapshot"
) -> tuple[date, ...]:
    """Generate sorted unique query dates for historical industry snapshot backfill."""
    if start > end:
        raise ValueError("End date precedes start date")
    if cadence == "snapshot":
        return (end,)
    dates: set[date] = {start, end}
    if cadence == "weekly":
        offset = (7 - start.weekday()) % 7
        current = start + timedelta(days=offset)
        while current <= end:
            dates.add(current)
            current += timedelta(days=7)
    elif cadence == "monthly":
        year, month = start.year, start.month
        while True:
            month += 1
            if month > 12:
                year += 1
                month = 1
            candidate = date(year, month, 1)
            if candidate > end:
                break
            dates.add(candidate)
    elif cadence == "quarterly":
        year = start.year
        while year <= end.year:
            for month in (1, 4, 7, 10):
                candidate = date(year, month, 1)
                if start <= candidate <= end:
                    dates.add(candidate)
            year += 1
    else:
        raise ValueError(f"Unsupported industry sync cadence: {cadence!r}")
    return tuple(sorted(dates))


def _frame_from_rows(rows: list[Row], schema: pl.Schema) -> pl.DataFrame:
    if not rows:
        return pl.DataFrame(schema=schema)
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


def _normalize_local_history(frame: pl.DataFrame) -> pl.DataFrame:
    if dict(frame.schema) != dict(INDUSTRY_HISTORY_SCHEMA):
        raise ValueError(
            "Unexpected schema in local reference/industry_history.parquet"
        )
    if frame.is_empty():
        return empty_industry_history()
    codes = [normalize_code(str(code)) for code in frame["ts_code"].to_list()]
    return frame.with_columns(ts_code=pl.Series("ts_code", codes, dtype=pl.String))


def _apply_industry_update(
    store: ParquetStore,
    incoming_history: pl.DataFrame,
    incoming_snapshots: pl.DataFrame,
    *,
    mode: Literal["snapshot", "intervals"],
) -> None:
    def build(read: SnapshotReader) -> Iterator[Update]:
        merged_history = merge_industry_history(
            read("industry_history"), incoming_history, mode=mode
        )
        yield "industry_history", merged_history, None
        if not incoming_snapshots.is_empty():
            merged_snapshots = merge_industry_snapshots(
                read("industry_snapshots"), incoming_snapshots
            )
            yield "industry_snapshots", merged_snapshots, None

    store.apply_updates(build)


def _summary_payload(
    store: ParquetStore,
    *,
    provider: IndustryProvider,
    cadence: Cadence,
    fetched_dates: list[str],
    skipped_dates: list[str],
) -> dict[str, object]:
    with store.read_snapshot() as read:
        generation = read.directory.name if read.immutable else "flat"
        history = read("industry_history")
        snapshots = read("industry_snapshots")
    ev_dates = (
        sorted(snapshots["evidence_date"].drop_nulls().unique().to_list())
        if not snapshots.is_empty()
        else sorted(history["evidence_date"].drop_nulls().unique().to_list())
        if not history.is_empty()
        else []
    )
    return {
        "provider": provider,
        "cadence": cadence,
        "snapshots_fetched": len(fetched_dates),
        "snapshots_skipped": len(skipped_dates),
        "fetched_dates": fetched_dates,
        "skipped_dates": skipped_dates,
        "total_history_rows": history.height,
        "total_snapshots": snapshots.height,
        "earliest_evidence_date": ev_dates[0].isoformat() if ev_dates else None,
        "latest_evidence_date": ev_dates[-1].isoformat() if ev_dates else None,
        "market_generation": generation,
    }


def sync_industry_history(
    config: WorkspaceConfig,
    *,
    provider: IndustryProvider = "baostock",
    start: date | None = None,
    end: date | None = None,
    cadence: Cadence = "snapshot",
    source_dir: Path | None = None,
    baostock_provider: BaoStockProvider | None = None,
) -> dict[str, object]:
    """Synchronize historical industry snapshots into the workspace atomically."""
    if start is not None and end is not None and start > end:
        raise ValueError("End date precedes start date")
    if provider == "local_parquet":
        if source_dir is None:
            raise ValueError("--source-dir is required with --provider local_parquet")
    elif source_dir is not None:
        raise ValueError("--source-dir applies to the local_parquet provider")

    config.data_dir.mkdir(parents=True, exist_ok=True)
    store = ParquetStore(config.data_dir)
    with sync_writer(config.data_dir) as acquired:
        if not acquired:
            raise RuntimeError("Another sync is using this workspace")

        if provider == "local_parquet":
            assert source_dir is not None
            resolved_dir = source_dir.expanduser().resolve()
            with pin_publication(resolved_dir) as root:
                history_path = root / "reference/industry_history.parquet"
                if not history_path.is_file():
                    raise ValueError(
                        f"Missing local industry history file: {history_path}"
                    )
                incoming_history = _normalize_local_history(
                    pl.read_parquet(history_path)
                )
                snapshot_path = root / "reference/industry_snapshots.parquet"
                if snapshot_path.is_file():
                    incoming_snapshots = pl.read_parquet(snapshot_path)
                    if dict(incoming_snapshots.schema) != dict(
                        INDUSTRY_SNAPSHOT_SCHEMA
                    ):
                        raise ValueError(
                            "Unexpected schema in local "
                            "reference/industry_snapshots.parquet"
                        )
                else:
                    incoming_snapshots = empty_industry_snapshots()
            _apply_industry_update(
                store, incoming_history, incoming_snapshots, mode="intervals"
            )
            eff_dates = (
                sorted(
                    d.isoformat()
                    for d in incoming_history["effective_start"]
                    .drop_nulls()
                    .unique()
                    .to_list()
                )
                if not incoming_history.is_empty()
                else []
            )
            return _summary_payload(
                store,
                provider=provider,
                cadence=cadence,
                fetched_dates=eff_dates,
                skipped_dates=[],
            )

        if start is None and end is None and cadence == "snapshot":
            query_dates: tuple[date | None, ...] = (None,)
        else:
            effective_start = start or end
            effective_end = end or start
            if effective_start is None or effective_end is None:
                raise ValueError(
                    "Specify --start and/or --end for multi-date industry backfill"
                )
            query_dates = sample_snapshot_dates(effective_start, effective_end, cadence)

        with store.read_snapshot() as read:
            existing_snaps = read("industry_snapshots")
        known_dates: set[date] = set()
        if not existing_snaps.is_empty():
            known_dates = set(
                existing_snaps.filter(pl.col("source") == "baostock")["evidence_date"]
                .drop_nulls()
                .to_list()
            )

        client = baostock_provider or BaoStockProvider()
        owns_client = baostock_provider is None
        fetched_dates: list[str] = []
        skipped_dates: list[str] = []
        try:
            for query_date in query_dates:
                probed = client.probe_industry_update_date(query_date)
                if probed is not None and probed in known_dates:
                    skipped_dates.append(probed.isoformat())
                    continue
                history_rows, snapshot_rows = client.fetch_industry_snapshot(query_date)
                if not history_rows:
                    label = query_date.isoformat() if query_date else "latest"
                    skipped_dates.append(label)
                    continue
                incoming_history = _frame_from_rows(
                    history_rows, INDUSTRY_HISTORY_SCHEMA
                )
                incoming_snapshots = _frame_from_rows(
                    snapshot_rows, INDUSTRY_SNAPSHOT_SCHEMA
                )
                _apply_industry_update(
                    store, incoming_history, incoming_snapshots, mode="snapshot"
                )
                new_dates = sorted(
                    d
                    for d in incoming_snapshots["evidence_date"]
                    .drop_nulls()
                    .unique()
                    .to_list()
                )
                for ev_date in new_dates:
                    known_dates.add(ev_date)
                    fetched_dates.append(ev_date.isoformat())
                if not new_dates:
                    fetched_dates.append(
                        query_date.isoformat() if query_date else "latest"
                    )
        finally:
            if owns_client:
                client.close()

        return _summary_payload(
            store,
            provider=provider,
            cadence=cadence,
            fetched_dates=fetched_dates,
            skipped_dates=skipped_dates,
        )
