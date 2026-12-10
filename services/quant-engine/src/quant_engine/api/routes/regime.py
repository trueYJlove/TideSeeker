"""Latest confirmed market regime."""

from asyncio import to_thread

from fastapi import APIRouter, Request

from quant_engine.api.errors import StrictJSONResponse
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    RegimeEnvelopeResponse,
)
from quant_engine.data.store import ParquetStore

router = APIRouter(prefix="/api/v1/regime", tags=["regime"])


def _latest(store: ParquetStore) -> dict[str, object]:
    with store.read_snapshot() as read:
        regimes = read("market_regime_daily")
    return {"regime": regimes.row(-1, named=True) if not regimes.is_empty() else None}


@router.get(
    "/latest",
    operation_id="getLatestRegime",
    response_model=RegimeEnvelopeResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_latest_regime(request: Request) -> dict[str, object]:
    return await to_thread(_latest, request.app.state.context.store)
