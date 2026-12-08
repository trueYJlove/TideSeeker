"""Read-only strategy metadata endpoints."""

from asyncio import to_thread

from fastapi import APIRouter, Request

from quant_engine.api.errors import StrictJSONResponse
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    StrategiesResponse,
)
from quant_engine.db.repositories import WorkspaceRepository

router = APIRouter(tags=["strategies"])


@router.get(
    "/api/v1/strategies",
    operation_id="listStrategies",
    response_model=StrategiesResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_strategies(request: Request) -> dict[str, object]:
    repository: WorkspaceRepository = request.app.state.context.repository
    items = await to_thread(repository.list_strategies)
    return {"items": items, "total": len(items)}
