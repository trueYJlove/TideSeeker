"""Single-stock bars, PIT risk audit and strategy attribution endpoints."""

import json
import math
import re
from asyncio import to_thread
from datetime import date
from pathlib import Path
from typing import Literal

import polars as pl
import yaml
from fastapi import APIRouter, Query, Request
from fastapi import Path as PathParam

from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    StockAttributionResponse,
    StockBarsResponse,
)
from quant_engine.api.routes.journal import _trade_fields
from quant_engine.api.strategy_service import STRATEGY_ID_PATTERN, validate_strategy_id
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.schema import parse_strategy

router = APIRouter(prefix="/api/v1/stocks", tags=["stocks"])
_TS_CODE = re.compile(r"^[0-9]{6}\.(SH|SZ|BJ)$")


def _validate_code(ts_code: str) -> None:
    if not _TS_CODE.fullmatch(ts_code):
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid ts_code")


def _bars(
    store: ParquetStore,
    ts_code: str,
    start: date | None,
    end: date | None,
    limit: int,
    adjust: Literal["qfq", "hfq", "none"],
) -> list[dict[str, object]]:
    frame = store.read_stock_bars(ts_code, start=start, end=end, limit=limit)
    if frame.is_empty():
        return []
    rows = frame.iter_rows(named=True)
    result: list[dict[str, object]] = []
    valid_factors = [
        float(row["adj_factor"])
        for row in frame.iter_rows(named=True)
        if isinstance(row["adj_factor"], (int, float))
        and math.isfinite(float(row["adj_factor"]))
        and float(row["adj_factor"]) > 0
    ]
    anchor = valid_factors[-1] if valid_factors else None
    regimes = store.read("market_regime_daily")
    regime_by_day = (
        {
            row["trade_date"]: row["confirmed_regime"]
            for row in regimes.iter_rows(named=True)
        }
        if not regimes.is_empty()
        else {}
    )
    for row in rows:
        factor = row["adj_factor"]
        scale = 1.0
        if adjust == "hfq" and isinstance(factor, (int, float)) and factor > 0:
            scale = float(factor)
        elif (
            adjust == "qfq"
            and anchor
            and isinstance(factor, (int, float))
            and factor > 0
        ):
            scale = float(factor) / anchor
        adjusted = {
            name: (
                float(row[name]) * scale
                if isinstance(row[name], (int, float))
                else None
            )
            for name in (
                "open",
                "high",
                "low",
                "close",
                "pre_close",
                "up_limit",
                "down_limit",
            )
        }
        suspended = bool(row["is_suspended"])
        previous = adjusted["pre_close"]
        close = adjusted["close"]
        pct_chg = (
            0.0
            if suspended
            else (close / previous - 1.0) * 100.0
            if close is not None and previous is not None and previous > 0
            else None
        )
        result.append(
            {
                "trade_date": row["trade_date"],
                **adjusted,
                "adj_factor": factor,
                "pct_chg": pct_chg,
                "volume": row["volume"],
                "amount": row["amount"],
                "turnover_rate": row["turnover_rate"],
                "total_mv": row["total_mv"],
                "circ_mv": row["circ_mv"],
                "is_st": bool(row["is_st"]),
                "is_suspended": suspended,
                "confirmed_regime": regime_by_day.get(row["trade_date"]),
            }
        )
    return result


@router.get(
    "/{ts_code}/bars",
    operation_id="getStockBars",
    response_model=StockBarsResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_stock_bars(
    request: Request,
    ts_code: str = PathParam(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$"),
    start: date | None = None,
    end: date | None = None,
    limit: int = Query(default=250, ge=1, le=1000),
    adjust: Literal["qfq", "hfq", "none"] = "qfq",
) -> dict[str, object]:
    _validate_code(ts_code)
    if start is not None and end is not None and end < start:
        raise ApiError(400, "INVALID_ARGUMENT", "end must be on or after start")
    items = await to_thread(
        _bars, request.app.state.context.store, ts_code, start, end, limit, adjust
    )
    return {"ts_code": ts_code, "adjust_mode": adjust, "items": items}


def _weights(
    repository: WorkspaceRepository, strategy_id: str, regime: str
) -> dict[str, float]:
    record = repository.strategy(strategy_id)
    content = (
        str(record["yaml_content"]) if record and record.get("yaml_content") else ""
    )
    if not content:
        builtin = Path(__file__).resolve().parents[6] / "strategies" / "builtin"
        candidate = builtin / f"{strategy_id}.yaml"
        if candidate.is_file():
            content = candidate.read_text(encoding="utf-8-sig")
    if not content:
        return {}
    try:
        strategy = parse_strategy(content, FactorRegistry(), source="strategy")
        sub_strategy = strategy.sub_strategies[strategy.routes[regime]]
    except (KeyError, ValueError, yaml.YAMLError):
        return {}
    return {factor.id: factor.weight for factor in sub_strategy.factors}


def _attribution(
    ts_code: str,
    repository: WorkspaceRepository,
    store: ParquetStore,
    *,
    snapshot_id: int | None,
    strategy_id: str | None,
    trade_date: date | None,
) -> dict[str, object]:
    profile_frame = store.read("stock_basic").filter(pl.col("ts_code") == ts_code)
    profile: dict[str, object] | None = None
    if not profile_frame.is_empty():
        row = profile_frame.row(0, named=True)
        profile = {
            key: row[key]
            for key in (
                "ts_code",
                "name",
                "exchange",
                "board",
                "industry_l1",
                "list_date",
            )
        }
    latest_rows = _bars(store, ts_code, None, None, 1, "qfq")
    latest_bar = latest_rows[-1] if latest_rows else None
    snapshot = repository.stock_snapshot_attribution(
        ts_code,
        snapshot_id=snapshot_id,
        strategy_id=strategy_id,
        trade_date=trade_date,
    )
    selected_date: date | None = None
    if snapshot is not None:
        selected_date = date.fromisoformat(str(snapshot["trade_date"]))
    elif trade_date is not None:
        selected_date = trade_date
    elif latest_bar is not None:
        latest_date = latest_bar.get("trade_date")
        if isinstance(latest_date, date):
            selected_date = latest_date
    risk_frame = store.read("risk_events")
    risk_tags: list[dict[str, object]] = []
    if selected_date is not None and not risk_frame.is_empty():
        known = risk_frame.filter(
            (pl.col("ts_code") == ts_code)
            & pl.col("ann_date").is_not_null()
            & (pl.col("ann_date") <= selected_date)
        )
        risk_tags.extend(
            {
                "code": str(row["event_type"]),
                "severity": str(row["severity"]),
                "summary": str(row["summary"]),
                "ann_date": row["ann_date"],
                "event_date": row["event_date"],
            }
            for row in known.iter_rows(named=True)
        )
    state_bar = latest_bar
    if selected_date is not None:
        at_context_date = _bars(store, ts_code, selected_date, selected_date, 1, "none")
        if at_context_date:
            state_bar = at_context_date[-1]
    is_st = bool(state_bar and state_bar["is_st"])
    is_suspended = bool(state_bar and state_bar["is_suspended"])
    if is_st:
        risk_tags.append(
            {
                "code": "ST",
                "severity": "warning",
                "summary": "ST status",
                "ann_date": None,
                "event_date": selected_date,
            }
        )
    if is_suspended:
        risk_tags.append(
            {
                "code": "SUSPENDED",
                "severity": "warning",
                "summary": "Suspended",
                "ann_date": None,
                "event_date": selected_date,
            }
        )
    snapshot_value: dict[str, object] | None = None
    if snapshot is not None:
        try:
            breakdown = json.loads(str(snapshot["factor_breakdown_json"]))
        except (TypeError, json.JSONDecodeError):
            breakdown = {}
        weights = _weights(
            repository, str(snapshot["strategy_id"]), str(snapshot["effective_regime"])
        )
        factors: list[dict[str, object]] = []
        if isinstance(breakdown, dict):
            for factor_id, value in breakdown.items():
                if not isinstance(value, dict):
                    continue
                percentile = value.get("percentile")
                contribution = value.get("contribution")
                weight = weights.get(str(factor_id))
                if (
                    weight is None
                    and isinstance(percentile, (int, float))
                    and percentile != 0
                    and isinstance(contribution, (int, float))
                ):
                    weight = float(contribution) / float(percentile)
                excess = (
                    (float(percentile) - 50.0) * weight
                    if isinstance(percentile, (int, float)) and weight is not None
                    else None
                )
                factors.append(
                    {
                        "factor_id": str(factor_id),
                        "raw_value": value.get("raw"),
                        "percentile": percentile,
                        "weight": weight,
                        "contribution": contribution,
                        "excess_contribution": excess,
                    }
                )
        snapshot_value = {
            "snapshot_id": snapshot["snapshot_id"],
            "strategy_id": snapshot["strategy_id"],
            "trade_date": snapshot["trade_date"],
            "regime": snapshot["effective_regime"],
            "rank_no": snapshot["rank_no"],
            "total_score": snapshot["total_score"],
            "factors": factors,
            "risk_tags": json.loads(str(snapshot["risk_tags_json"])),
            "user_action": snapshot["user_action"],
            "user_note": snapshot["user_note"],
        }
    appearances = repository.recent_stock_appearances(ts_code, 10)
    trades = [
        _trade_fields(row, store) for row in repository.related_stock_trades(ts_code)
    ]
    return {
        "ts_code": ts_code,
        "profile": profile,
        "latest_bar": latest_bar,
        "snapshot_attribution": snapshot_value,
        "risk_tags": risk_tags,
        "recent_appearances": appearances,
        "related_trades": trades,
    }


@router.get(
    "/{ts_code}/attribution",
    operation_id="getStockAttribution",
    response_model=StockAttributionResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_stock_attribution(
    request: Request,
    ts_code: str = PathParam(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$"),
    snapshot_id: int | None = Query(default=None, ge=1),
    strategy_id: str | None = Query(default=None, pattern=STRATEGY_ID_PATTERN),
    trade_date: date | None = None,
) -> dict[str, object]:
    _validate_code(ts_code)
    if strategy_id is not None:
        validate_strategy_id(strategy_id)
    result = await to_thread(
        _attribution,
        ts_code,
        request.app.state.context.repository,
        request.app.state.context.store,
        snapshot_id=snapshot_id,
        strategy_id=strategy_id,
        trade_date=trade_date,
    )
    return result
