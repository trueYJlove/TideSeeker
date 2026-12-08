"""Data coverage and asynchronous provider synchronization."""

from asyncio import to_thread
from collections.abc import Mapping
from datetime import date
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
    DataSyncRunDetailResponse,
    DataSyncRunsResponse,
    JobEnvelopeResponse,
)
from quant_engine.api.schemas import DataSyncRequest
from quant_engine.data.base import BaseDataProvider, DateRange
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import transaction

router = APIRouter(prefix="/api/v1/data", tags=["data"])


def _coverage(store: ParquetStore, database_path: Path) -> dict[str, object]:
    with store.read_snapshot() as read:
        calendar = read("trade_calendar")
        daily = read("daily_bars")
        indices = read("index_daily")
        valuation = read("valuation_daily")
        financial = read("financial_pit")
        stocks = read("stock_basic")
    if calendar.is_empty():
        days: list[date] = []
        start = end = None
    else:
        days = calendar["trade_date"].unique().sort().to_list()
        start, end = min(days), max(days)
    denominator = len(days)

    def within(frame: pl.DataFrame, column: str) -> pl.DataFrame:
        if not days or frame.is_empty():
            return frame.head(0)
        return frame.filter(pl.col(column).is_in(days))

    daily_window = within(daily, "trade_date")
    index_window = within(indices, "trade_date")
    valuation_window = within(valuation, "trade_date")
    financial_window = within(financial, "effective_date")
    daily_days = (
        daily_window["trade_date"].n_unique() if not daily_window.is_empty() else 0
    )
    valuation_days = (
        valuation_window["trade_date"].n_unique()
        if not valuation_window.is_empty()
        else 0
    )
    financial_days = (
        financial_window["effective_date"].n_unique()
        if not financial_window.is_empty()
        else 0
    )
    required_indices = ("000300.SH", "000852.SH", "000985.CSI")
    index_coverage: dict[str, object] = {}
    for index_code in required_indices:
        rows = index_window.filter(pl.col("index_code") == index_code)
        covered = rows["trade_date"].n_unique() if not rows.is_empty() else 0
        index_coverage[index_code] = {
            "start": rows["trade_date"].min() if not rows.is_empty() else None,
            "end": rows["trade_date"].max() if not rows.is_empty() else None,
            "covered_sessions": covered,
            "coverage_pct": 100.0 * covered / denominator if denominator else 0.0,
        }
    with transaction(database_path) as db:
        sync_row = db.execute(
            """SELECT provider, pit_mode FROM data_sync_runs
            ORDER BY created_at DESC, rowid DESC LIMIT 1"""
        ).fetchone()
    pit_mode = sync_row[1] if sync_row is not None else None
    warnings: list[dict[str, str]] = []
    if (
        not daily_window.is_empty()
        and daily_window["total_mv"].null_count() == daily_window.height
    ):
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
    return {
        "calendar": {
            "start": start,
            "end": end,
            "trading_sessions": denominator,
        },
        "daily_bars": {
            "start": daily_window["trade_date"].min()
            if not daily_window.is_empty()
            else None,
            "end": daily_window["trade_date"].max()
            if not daily_window.is_empty()
            else None,
            "valid_stock_count": daily_window["ts_code"].n_unique()
            if not daily_window.is_empty()
            else 0,
            "covered_sessions": daily_days,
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
        "has_delisted": bool(
            not stocks.is_empty()
            and "is_delisted" in stocks.columns
            and stocks["is_delisted"].fill_null(False).any()
        ),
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

    def operation(
        cancel_event: Event,
        progress: ProgressCallback,
        register_provider: ProviderRegistrar,
    ) -> Mapping[str, object]:
        from quant_engine.data.etl import IncrementalETL

        provider = _provider(payload.provider, context.config.tushare_token)
        register_provider(provider)
        result = IncrementalETL(context.config).sync(
            DateRange(payload.start, payload.end),
            provider,
            run_id=payload.run_id,
            cancel_event=cancel_event,
            progress_callback=progress,
        )
        return {
            "run_id": result.run_id,
            "status": result.status,
            "failures": [
                {"scope": part.scope, "key": part.key, "message": message}
                for part, message in result.failures
            ],
        }

    job = await to_thread(
        context.jobs.submit,
        "SYNC",
        {
            "provider": payload.provider,
            "start": payload.start.isoformat(),
            "end": payload.end.isoformat(),
            "run_id": payload.run_id,
        },
        operation,
    )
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
) -> dict[str, object]:
    repository: WorkspaceRepository = request.app.state.context.repository
    run = await to_thread(repository.sync_run_detail, run_id)
    if run is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Data sync run not found")
    return run
