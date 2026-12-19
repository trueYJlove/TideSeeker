"""Single-stock bars, PIT risk audit and strategy attribution endpoints."""

import json
import math
import re
from asyncio import to_thread
from datetime import date
from typing import Literal

import polars as pl
from fastapi import APIRouter, Query, Request
from fastapi import Path as PathParam

from quant_engine.api.daily_records import daily_records
from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    StockAttributionResponse,
    StockBarsResponse,
    StockDailyRecordsResponse,
    StockDirectoryResponse,
)
from quant_engine.api.routes.journal import _trade_fields
from quant_engine.api.strategy_service import STRATEGY_ID_PATTERN, validate_strategy_id
from quant_engine.data.ashare_rules import is_a_share_code
from quant_engine.data.store import ParquetStore, SnapshotReader
from quant_engine.db.repositories import WorkspaceRepository

router = APIRouter(prefix="/api/v1/stocks", tags=["stocks"])
_TS_CODE = re.compile(r"^[0-9]{6}\.(SH|SZ|BJ)$")


def _validate_code(ts_code: str) -> None:
    if not _TS_CODE.fullmatch(ts_code):
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid ts_code")


def _stock_directory(store: ParquetStore) -> list[dict[str, object]]:
    # Read only the local master. Delisted shares remain useful for historical trades.
    with store.read_snapshot() as read:
        frame = (
            read.scan("stock_basic")
            .select("ts_code", "name", "is_delisted")
            .sort("ts_code")
            .collect()
        )
    return [
        {"ts_code": code, "name": name or "", "is_delisted": bool(delisted)}
        for code, name, delisted in frame.iter_rows()
        if code and _TS_CODE.fullmatch(code) and is_a_share_code(code)
    ]


@router.get(
    "/directory",
    operation_id="listStockDirectory",
    response_model=StockDirectoryResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_stock_directory(request: Request) -> dict[str, object]:
    items = await to_thread(_stock_directory, request.app.state.context.store)
    return {"items": items}


@router.get(
    "/{ts_code}/daily-records",
    operation_id="getStockDailyRecords",
    response_model=StockDailyRecordsResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_stock_daily_records(
    request: Request,
    start: date,
    end: date,
    ts_code: str = PathParam(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$"),
) -> dict[str, object]:
    _validate_code(ts_code)
    if not is_a_share_code(ts_code):
        raise ApiError(400, "INVALID_ARGUMENT", "Expected an A-share code")
    return await to_thread(
        daily_records, request.app.state.context.store, ts_code, start, end
    )


def _bars(
    store: ParquetStore,
    ts_code: str,
    start: date | None,
    end: date | None,
    limit: int,
    adjust: Literal["qfq", "hfq", "none"],
) -> list[dict[str, object]]:
    with store.read_snapshot() as read:
        return _bars_from_snapshot(read, ts_code, start, end, limit, adjust)


def _bars_from_snapshot(
    read: SnapshotReader,
    ts_code: str,
    start: date | None,
    end: date | None,
    limit: int,
    adjust: Literal["qfq", "hfq", "none"],
) -> list[dict[str, object]]:
    frame = read.read_stock_bars(ts_code, start=start, end=end, limit=limit)
    if frame.is_empty():
        return []
    bar_rows = list(frame.iter_rows(named=True))
    result: list[dict[str, object]] = []
    valid_factors = [
        float(row["adj_factor"])
        for row in bar_rows
        if isinstance(row["adj_factor"], (int, float))
        and math.isfinite(float(row["adj_factor"]))
        and float(row["adj_factor"]) > 0
    ]
    anchor = valid_factors[-1] if valid_factors else None
    dates = [
        row["trade_date"] for row in bar_rows if isinstance(row["trade_date"], date)
    ]
    regimes = (
        read.scan("market_regime_daily", start=min(dates), end=max(dates))
        .select("trade_date", "confirmed_regime")
        .collect()
        if dates
        else pl.DataFrame(schema={"trade_date": pl.Date, "confirmed_regime": pl.String})
    )
    regime_by_day = (
        {
            row["trade_date"]: row["confirmed_regime"]
            for row in regimes.iter_rows(named=True)
        }
        if not regimes.is_empty()
        else {}
    )
    for row in bar_rows:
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


def _stock_profile(read: SnapshotReader, ts_code: str) -> dict[str, object] | None:
    profile_frame = (
        read.scan("stock_basic").filter(pl.col("ts_code") == ts_code).collect()
    )
    if profile_frame.is_empty():
        return None
    row = profile_frame.row(0, named=True)
    return {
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


def _resolve_context_date(
    snapshot: dict[str, object] | None,
    trade_date: date | None,
    snapshot_detail: dict[str, object] | None,
    latest_bar: dict[str, object] | None,
) -> date | None:
    if snapshot is not None:
        return date.fromisoformat(str(snapshot["trade_date"]))
    if trade_date is not None:
        return trade_date
    if snapshot_detail is not None:
        return date.fromisoformat(str(snapshot_detail["trade_date"]))
    if latest_bar is not None:
        latest_date = latest_bar.get("trade_date")
        if isinstance(latest_date, date):
            return latest_date
    return None


def _collect_risk_tags(
    read: SnapshotReader,
    ts_code: str,
    selected_date: date | None,
    state_bar: dict[str, object] | None = None,
) -> list[dict[str, object]]:
    risk_tags: list[dict[str, object]] = []
    if selected_date is None:
        return risk_tags
    known = (
        read.scan("risk_events")
        .filter(
            (pl.col("ts_code") == ts_code)
            & pl.col("ann_date").is_not_null()
            & (pl.col("ann_date") <= selected_date)
        )
        .collect()
    )
    if not known.is_empty():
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
    if state_bar is None:
        context_frame = read.read_stock_bars(
            ts_code, start=selected_date, end=selected_date, limit=1
        )
        state_bar = (
            context_frame.tail(1).to_dicts()[0]
            if not context_frame.is_empty()
            else None
        )
    if state_bar and state_bar["is_st"]:
        risk_tags.append(
            {
                "code": "ST",
                "severity": "warning",
                "summary": "ST status",
                "ann_date": None,
                "event_date": selected_date,
            }
        )
    if state_bar and state_bar["is_suspended"]:
        risk_tags.append(
            {
                "code": "SUSPENDED",
                "severity": "warning",
                "summary": "Suspended",
                "ann_date": None,
                "event_date": selected_date,
            }
        )
    return risk_tags


def _parse_stored_weights(stored_weights: object) -> dict[str, float]:
    if stored_weights is None:
        return {}
    try:
        parsed_weights = json.loads(str(stored_weights))
    except (TypeError, json.JSONDecodeError):
        return {}
    if not isinstance(parsed_weights, dict):
        return {}
    return {
        str(key): float(val)
        for key, val in parsed_weights.items()
        if isinstance(val, (int, float)) and not isinstance(val, bool)
    }


def _build_snapshot_attribution(snapshot: dict[str, object]) -> dict[str, object]:
    try:
        breakdown = json.loads(str(snapshot["factor_breakdown_json"]))
    except (TypeError, json.JSONDecodeError):
        breakdown = {}
    stored_weights = snapshot.get("factor_weights_json")
    weights = _parse_stored_weights(stored_weights)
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
                and 0 < percentile <= 100
                and isinstance(contribution, (int, float))
                and 0 < contribution <= percentile
            ):
                # Historical stored contribution = percentile * weight.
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
    weight_source = (
        "SNAPSHOT"
        if stored_weights is not None
        else (
            "STORED_CONTRIBUTION"
            if any(factor["weight"] is not None for factor in factors)
            else "UNKNOWN"
        )
    )
    return {
        "snapshot_id": snapshot["snapshot_id"],
        "strategy_id": snapshot["strategy_id"],
        "strategy_version": snapshot["strategy_version"],
        "strategy_hash": snapshot["strategy_hash"],
        "weight_source": weight_source,
        "trade_date": snapshot["trade_date"],
        "regime": snapshot["effective_regime"],
        "rank_no": snapshot["rank_no"],
        "total_score": snapshot["total_score"],
        "factors": factors,
        "risk_tags": json.loads(str(snapshot["risk_tags_json"])),
        "user_action": snapshot["user_action"],
        "user_note": snapshot["user_note"],
    }


def _attribution(
    ts_code: str,
    repository: WorkspaceRepository,
    store: ParquetStore,
    *,
    snapshot_id: int | None,
    strategy_id: str | None,
    trade_date: date | None,
) -> dict[str, object]:
    snapshot = repository.stock_snapshot_attribution(
        ts_code,
        snapshot_id=snapshot_id,
        strategy_id=strategy_id,
        trade_date=trade_date,
    )
    snapshot_detail = (
        repository.get_screening_snapshot(snapshot_id)
        if snapshot is None and trade_date is None and snapshot_id is not None
        else None
    )
    with store.read_snapshot() as read:
        profile = _stock_profile(read, ts_code)
        latest_rows = _bars_from_snapshot(read, ts_code, None, None, 1, "qfq")
        latest_bar = latest_rows[-1] if latest_rows else None
        selected_date = _resolve_context_date(
            snapshot, trade_date, snapshot_detail, latest_bar
        )
        reused_state = (
            latest_bar
            if latest_bar is not None and latest_bar.get("trade_date") == selected_date
            else None
        )
        risk_tags = _collect_risk_tags(read, ts_code, selected_date, reused_state)
    snapshot_value = (
        _build_snapshot_attribution(snapshot) if snapshot is not None else None
    )
    appearances = repository.recent_stock_appearances(ts_code, 10)
    trades = [_trade_fields(row) for row in repository.related_stock_trades(ts_code)]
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
