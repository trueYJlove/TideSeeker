"""Data coverage and asynchronous provider synchronization."""

import sqlite3
from asyncio import to_thread
from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from pathlib import Path
from threading import Event

import polars as pl
from fastapi import APIRouter, Query, Request, status
from fastapi import Path as PathParam

from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.jobs import ProgressCallback, ProviderRegistrar
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    DataCoverageResponse,
    DataSyncRunDeleteResponse,
    DataSyncRunDetailResponse,
    DataSyncRunsResponse,
    JobEnvelopeResponse,
)
from quant_engine.api.schemas import DataSyncRequest
from quant_engine.api.sync_history import delete_sync_run
from quant_engine.data.base import BaseDataProvider, DateRange
from quant_engine.data.market_caps import valid_cap
from quant_engine.data.market_repair import (
    MarketCorrection,
    RepairUnavailable,
    TradeTotals,
)
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.store import (
    FINANCIAL_SOURCE_AKSHARE_QUASI_PIT,
    FINANCIAL_SOURCE_KEY,
    ParquetStore,
    SnapshotReader,
)
from quant_engine.data.sync_state import read_skipped_stock_count
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import transaction
from quant_engine.db.sync_history import RetiredSyncRunError

router = APIRouter(prefix="/api/v1/data", tags=["data"])


def _coverage(store: ParquetStore, database_path: Path) -> dict[str, object]:
    with transaction(database_path) as db:
        db.row_factory = sqlite3.Row
        source = dict(
            db.execute(
                """SELECT provider, status, pit_mode, st_mode, mv_mode,
                       financial_pit_mode
                FROM sync_provenance WHERE singleton=1"""
            ).fetchone()
        )
    pit_mode = source.pop("financial_pit_mode")
    with store.read_snapshot() as read:
        coverage = (
            _published_coverage(read.directory, pit_mode)
            if read.immutable
            else _coverage_tables(read, pit_mode)
        )
    return {**coverage, "latest_sync": source if source["provider"] else None}


@lru_cache(maxsize=8)
def _published_coverage(directory: Path, pit_mode: str | None) -> dict[str, object]:
    return _coverage_tables(SnapshotReader(directory), pit_mode)


def _coverage_tables(read: SnapshotReader, pit_mode: str | None) -> dict[str, object]:
    days: list[date] = (
        read.scan("trade_calendar")
        .select("trade_date")
        .unique()
        .sort("trade_date")
        .collect()["trade_date"]
        .to_list()
    )
    start, end = (days[0], days[-1]) if days else (None, None)
    denominator = len(days)

    empty_store = ParquetStore(read.directory) if not days else None

    def within(name: str, column: str = "trade_date") -> pl.LazyFrame:
        if empty_store is not None:
            # No session can contribute; avoid even opening dated Parquet metadata.
            return pl.LazyFrame(schema=empty_store.schema(name))
        return read.scan(name, start=start, end=end).filter(pl.col(column).is_in(days))

    day = pl.col("trade_date")
    daily = (
        within("daily_bars")
        .select(
            day.min().alias("start"),
            day.max().alias("end"),
            pl.col("ts_code").n_unique().alias("valid_stock_count"),
            day.n_unique().alias("covered_sessions"),
            valid_cap(pl.col("total_mv")).any().alias("available_mv"),
        )
        .collect()
        .row(0, named=True)
    )
    daily_days = daily["covered_sessions"]
    available_mv = daily.pop("available_mv")
    valuation_days = within("valuation_daily").select(day.n_unique()).collect().item()
    financial_days = (
        within("financial_pit", "effective_date")
        .select(pl.col("effective_date").n_unique())
        .collect()
        .item()
    )
    required_indices = ("000300.SH", "000852.SH", "000985.CSI")
    indices = (
        within("index_daily")
        .filter(pl.col("index_code").is_in(required_indices))
        .group_by("index_code")
        .agg(
            day.min().alias("start"),
            day.max().alias("end"),
            day.n_unique().alias("covered_sessions"),
        )
        .collect()
    )
    summaries = {row.pop("index_code"): row for row in indices.to_dicts()}
    index_coverage = {}
    for code in required_indices:
        row = summaries.get(code, {"start": None, "end": None, "covered_sessions": 0})
        index_coverage[code] = {
            **row,
            "coverage_pct": 100.0 * row["covered_sessions"] / denominator
            if denominator
            else 0.0,
        }
    has_delisted = (
        read.scan("stock_basic")
        .select(pl.col("is_delisted").fill_null(False).any())
        .collect()
        .item()
    )
    warnings: list[dict[str, str]] = []
    if daily_days and not available_mv:
        warnings.append(
            {
                "code": "MARKET_CAP_UNAVAILABLE",
                "severity": "warning",
                "message": (
                    "Market capitalization is unavailable in the current quote data."
                ),
            }
        )
    financial_coverage = 100.0 * financial_days / denominator if denominator else 0.0
    if denominator and financial_coverage < 10.0:
        warnings.append(
            {
                "code": "FINANCIAL_DATA_SPARSE",
                "severity": "warning",
                "message": (
                    "PIT financial statements cover fewer than 10% of "
                    "calendar sessions."
                ),
            }
        )
    if (
        financial_days
        and read.parquet_metadata("financial_pit").get(FINANCIAL_SOURCE_KEY)
        == FINANCIAL_SOURCE_AKSHARE_QUASI_PIT
    ):
        warnings.append(
            {
                "code": "QUASI_PIT_FINANCIALS",
                "severity": "warning",
                "message": (
                    "Financial statements were synced from AKShare EastMoney "
                    "quasi-PIT tables (latest revised values with announcement "
                    "dates; historical restatements are not point-in-time "
                    "isolated)."
                ),
            }
        )
    skipped_stock_count = read_skipped_stock_count(read.directory)
    if skipped_stock_count > 0:
        warnings.append(
            {
                "code": "SYNC_SKIPPED_STOCKS",
                "severity": "warning",
                "message": (
                    f"Latest market publication skipped {skipped_stock_count} "
                    "failed stock partition(s) via skip_failed_stocks; coverage "
                    "may be incomplete."
                ),
            }
        )
    return {
        "calendar": {
            "start": start,
            "end": end,
            "trading_sessions": denominator,
        },
        "daily_bars": {
            **daily,
            "coverage_pct": 100.0 * daily_days / denominator if denominator else 0.0,
        },
        "index_daily": index_coverage,
        "valuation_daily": {
            "covered_sessions": valuation_days,
            "coverage_pct": 100.0 * valuation_days / denominator
            if denominator
            else 0.0,
        },
        "financial_pit": {
            "covered_sessions": financial_days,
            "coverage_pct": financial_coverage,
            "pit_mode": pit_mode,
        },
        "has_delisted": has_delisted,
        "warnings": warnings,
    }


@router.get(
    "/coverage",
    operation_id="getDataCoverage",
    response_model=DataCoverageResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_data_coverage(request: Request) -> dict[str, object]:
    context = request.app.state.context
    return await to_thread(_coverage, context.store, context.config.database_path)


def _provider(name: str, token: str | None) -> BaseDataProvider:
    if name == "baostock":
        from quant_engine.data.providers.baostock import BaoStockProvider

        return BaoStockProvider()
    if name == "akshare":
        from quant_engine.data.providers.akshare import AKShareIndexProvider

        return AKShareIndexProvider()
    if not token:
        raise ApiError(400, "INVALID_ARGUMENT", "TUSHARE_TOKEN is not configured")
    from quant_engine.data.providers.tushare_pro import TushareProProvider

    return TushareProProvider(token)


@router.post(
    "/sync",
    operation_id="startDataSync",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobEnvelopeResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def start_data_sync(
    payload: DataSyncRequest, request: Request
) -> dict[str, object]:
    context = request.app.state.context
    if payload.provider == "tushare_pro" and not context.config.tushare_token:
        raise ApiError(400, "INVALID_ARGUMENT", "TUSHARE_TOKEN is not configured")
    if payload.end < payload.start:
        raise ApiError(400, "INVALID_ARGUMENT", "end must be on or after start")

    from quant_engine.data.etl import IncrementalETL

    window = DateRange(payload.start, payload.end)
    repair = payload.repair
    corrections: dict[str, tuple[MarketCorrection, ...]] = {}
    if repair is not None:
        assert payload.run_id is not None
        by_code: dict[str, list[MarketCorrection]] = {}
        for entry in repair.corrections:
            if not window.warmup_start <= entry.trade_date <= window.end:
                raise ApiError(
                    422, "INVALID_ARGUMENT", "更正日期超出本次同步范围及预热期"
                )
            by_code.setdefault(entry.ts_code, []).append(
                MarketCorrection(
                    entry.ts_code,
                    entry.trade_date,
                    entry.kind,
                    entry.previous_close,
                    entry.reference_price,
                    entry.source_url,
                    TradeTotals(
                        entry.totals.observed_volume,
                        entry.totals.observed_amount,
                        entry.totals.volume,
                        entry.totals.amount,
                    )
                    if entry.totals is not None
                    else None,
                )
            )
        corrections = {code: tuple(items) for code, items in by_code.items()}

        def check_original() -> None:
            with context.store.read_snapshot() as read:
                IncrementalETL(context.config).repair_candidates(
                    window,
                    payload.run_id or "",
                    repair.expected_revision,
                    read.directory,
                    set(corrections),
                    skip_failed_stocks=repair.skip_failed_stocks,
                )

        try:
            await to_thread(check_original)
        except (RepairUnavailable, OSError) as error:
            raise ApiError(
                409,
                "SYNC_REPAIR_UNAVAILABLE",
                "原同步记录或暂存数据已变化，无法只修复失败项。请刷新同步历史。",
            ) from error

    def operation(
        cancel_event: Event,
        progress: ProgressCallback,
        register_provider: ProviderRegistrar,
    ) -> Mapping[str, object]:
        provider = _provider(payload.provider, context.config.tushare_token)
        register_provider(provider)
        etl = IncrementalETL(context.config)
        if repair is None:
            result = etl.sync(
                window,
                provider,
                run_id=payload.run_id,
                cancel_event=cancel_event,
                progress_callback=progress,
            )
        elif not isinstance(provider, BaoStockProvider):
            raise ValueError("Repair requires BaoStock")
        else:
            provider.market_corrections = corrections
            result = etl.sync(
                window,
                provider,
                run_id=payload.run_id,
                cancel_event=cancel_event,
                progress_callback=progress,
                repair_revision=repair.expected_revision,
                skip_failed_stocks=repair.skip_failed_stocks,
            )
        return {
            "run_id": result.run_id,
            "status": result.status,
            "failures": [
                {"scope": part.scope, "key": part.key, "message": message}
                for part, message in result.failures
            ],
        }

    params: dict[str, object] = {
        "provider": payload.provider,
        "start": payload.start.isoformat(),
        "end": payload.end.isoformat(),
        "run_id": payload.run_id,
    }
    if repair is not None:
        params["repair"] = repair.model_dump(mode="json")
    try:
        job = await to_thread(context.jobs.submit, "SYNC", params, operation)
    except RetiredSyncRunError as error:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Data sync run not found") from error
    return {"job": job}


@router.get(
    "/sync-runs",
    operation_id="listDataSyncRuns",
    response_model=DataSyncRunsResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_data_sync_runs(
    request: Request,
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    repository: WorkspaceRepository = request.app.state.context.repository
    return await to_thread(repository.list_sync_runs, limit, offset, status_filter)


@router.get(
    "/sync-runs/{run_id}",
    operation_id="getDataSyncRun",
    response_model=DataSyncRunDetailResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_data_sync_run(
    request: Request,
    run_id: str = PathParam(min_length=1, max_length=64),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    repository: WorkspaceRepository = request.app.state.context.repository
    run = await to_thread(repository.sync_run_detail, run_id, limit, offset)
    if run is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Data sync run not found")
    return run


@router.delete(
    "/sync-runs/{run_id}",
    operation_id="deleteDataSyncRun",
    response_model=DataSyncRunDeleteResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def delete_data_sync_run(
    request: Request,
    run_id: str = PathParam(min_length=1, max_length=64),
    expected_revision: int = Query(ge=0),
    discard_review: bool = Query(default=False),
) -> DataSyncRunDeleteResponse:
    return await to_thread(
        delete_sync_run,
        request.app.state.context.config,
        run_id,
        expected_revision,
        discard_review=discard_review,
    )
