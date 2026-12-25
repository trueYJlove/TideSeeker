"""Latest confirmed market regime."""

from asyncio import to_thread

import polars as pl
from fastapi import APIRouter, Request

from quant_engine.api.errors import StrictJSONResponse
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    RegimeEnvelopeResponse,
)
from quant_engine.data.store import ParquetStore
from quant_engine.regime.macro import snapshot_macro_regime
from quant_engine.regime.sentiment import (
    snapshot_short_term_sentiment,
    suggested_position_guidance,
)

router = APIRouter(prefix="/api/v1/regime", tags=["regime"])


def _latest(store: ParquetStore) -> dict[str, object]:
    with store.read_snapshot() as read:
        regimes = read("market_regime_daily")
        if regimes.is_empty():
            return {
                "regime": None,
                "short_term_sentiment": None,
                "macro_regime": None,
            }
        latest_regime = regimes.row(-1, named=True)
        latest_date = latest_regime["trade_date"]
        sentiment_frame = snapshot_short_term_sentiment(read, end=latest_date).filter(
            pl.col("trade_date") == latest_date
        )
        sentiment: dict[str, object] | None = None
        if not sentiment_frame.is_empty():
            row = sentiment_frame.row(-1, named=True)
            st_state = row.get("short_term_state")
            max_pos, single_w, total_exp = suggested_position_guidance(
                str(st_state) if st_state is not None else None
            )
            sentiment = {
                **row,
                "suggested_max_positions": max_pos,
                "suggested_single_weight": single_w,
                "suggested_total_exposure": total_exp,
            }
        macro_frame = snapshot_macro_regime(read, end=latest_date).filter(
            pl.col("trade_date") == latest_date
        )
        macro: dict[str, object] | None = (
            macro_frame.row(-1, named=True) if not macro_frame.is_empty() else None
        )
    return {
        "regime": latest_regime,
        "short_term_sentiment": sentiment,
        "macro_regime": macro,
    }


@router.get(
    "/latest",
    operation_id="getLatestRegime",
    response_model=RegimeEnvelopeResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_latest_regime(request: Request) -> dict[str, object]:
    return await to_thread(_latest, request.app.state.context.store)
