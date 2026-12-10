"""System health and runtime status."""

from asyncio import to_thread
from pathlib import Path
from typing import cast

from fastapi import APIRouter, Request

from quant_engine.api.context import AppContext
from quant_engine.api.errors import StrictJSONResponse
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    HealthResponse,
    SystemStatusResponse,
)
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.db.sqlite import transaction

router = APIRouter(prefix="/api/v1/system", tags=["system"])


def _context(request: Request) -> AppContext:
    return cast(AppContext, request.app.state.context)


@router.get(
    "/health",
    operation_id="getSystemHealth",
    response_model=HealthResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_system_health() -> dict[str, str]:
    """Pure in-memory liveness probe; do not add storage or database access."""
    return {"status": "ok"}


@router.get(
    "/status",
    operation_id="getSystemStatus",
    response_model=SystemStatusResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_system_status(request: Request) -> dict[str, object]:
    context = _context(request)
    return await to_thread(
        _build_status,
        context.config.tushare_token is not None,
        context.store,
        context.repository,
        context.config.database_path,
    )


def _build_status(
    tushare_configured: bool,
    store: ParquetStore,
    repository: WorkspaceRepository,
    database_path: Path,
) -> dict[str, object]:
    with store.read_snapshot() as read:
        bounds = read.market_date_bounds()
        regimes = read("market_regime_daily")
    latest = regimes.row(-1, named=True) if not regimes.is_empty() else None
    with transaction(database_path) as db:
        version = int(db.execute("PRAGMA user_version").fetchone()[0])
    return {
        "workspace_dir": "<workspace>",
        "schema_version": version,
        "tushare_configured": tushare_configured,
        "market_date_bounds": (
            {"start": bounds[0], "end": bounds[1]} if bounds else None
        ),
        "latest_regime_date": latest["trade_date"] if latest else None,
        "latest_regime": latest,
        "active_jobs_count": repository.active_jobs_count(),
    }
