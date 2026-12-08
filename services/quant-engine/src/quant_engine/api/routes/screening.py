"""Today's screening run and persisted snapshot queries."""

import re
from asyncio import to_thread
from datetime import date
from pathlib import Path

import polars as pl
import yaml
from fastapi import APIRouter, Query, Request

from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    ScreeningRunResponse,
    ScreeningSnapshotResponse,
    ScreeningSnapshotsResponse,
)
from quant_engine.api.schemas import ScreeningRunRequest
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.factors.registry import FactorRegistry
from quant_engine.regime.classifier import MarketRegime
from quant_engine.strategy.router import StrategyRouter
from quant_engine.strategy.schema import StrategyConfig, parse_strategy

router = APIRouter(prefix="/api/v1/screening", tags=["screening"])
_STRATEGY_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _strategy(
    strategy_id: str, config_root: Path, repository: WorkspaceRepository
) -> tuple[FactorRegistry, StrategyConfig, str, bool]:
    if not _STRATEGY_ID.fullmatch(strategy_id):
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid strategy_id")
    builtin_dir = Path(__file__).resolve().parents[6] / "strategies" / "builtin"
    candidates = (
        (config_root / "strategies" / f"{strategy_id}.yaml", False),
        (config_root / "strategies" / f"{strategy_id}.yml", False),
        (builtin_dir / f"{strategy_id}.yaml", True),
        (builtin_dir / f"{strategy_id}.yml", True),
    )
    path: Path | None = None
    builtin = False
    for candidate, is_builtin in candidates:
        if candidate.is_file():
            path, builtin = candidate, is_builtin
            break
    if path is not None:
        content = path.read_text(encoding="utf-8-sig")
    else:
        record = repository.strategy(strategy_id)
        content = (
            str(record["yaml_content"]) if record and record.get("yaml_content") else ""
        )
        builtin = bool(record and record.get("is_builtin"))
    if not content:
        raise ApiError(404, "RESOURCE_NOT_FOUND", f"Strategy not found: {strategy_id}")
    registry = FactorRegistry()
    try:
        strategy = parse_strategy(content, registry, source=f"{strategy_id}.yaml")
    except (ValueError, yaml.YAMLError) as error:
        raise ApiError(
            400, "INVALID_ARGUMENT", "Strategy configuration is invalid"
        ) from error
    return registry, strategy, content, builtin


def _screen(
    store: ParquetStore,
    repository: WorkspaceRepository,
    config_root: Path,
    request: ScreeningRunRequest,
) -> dict[str, object]:
    registry, strategy, content, builtin = _strategy(
        request.strategy_id, config_root, repository
    )
    day = request.trade_date or (store.market_date_bounds() or (None, None))[1]
    if day is None:
        raise ApiError(400, "INVALID_ARGUMENT", "No workspace market data is available")
    result = StrategyRouter(strategy, registry).screen_day(
        store, day, manual_override=request.manual_override
    )
    decision = result.route
    if decision is None:
        status = "no_regime"
        snapshot_id = None
    else:
        status = (
            "cash_only"
            if decision.effective_regime == MarketRegime.BEAR_RISK_OFF
            or decision.sub_strategy.top_k == 0
            else "ok"
        )
        snapshot_id = repository.save_screen(
            day, strategy, content, result, is_builtin=builtin
        )
    attribution = [
        name
        for name in result.candidates.columns
        if name.startswith(("raw_", "pct_", "contrib_"))
    ]
    candidates = (
        result.candidates.select(
            "ts_code", "rank_no", "total_score", *attribution
        ).to_dicts()
        if not result.candidates.is_empty()
        else []
    )
    return {
        "status": status,
        "snapshot_id": snapshot_id,
        "trade_date": day,
        "strategy_id": strategy.id,
        "auto_regime": decision.auto_regime if decision else None,
        "effective_regime": decision.effective_regime if decision else None,
        "is_manual_override": decision.is_manual_override if decision else False,
        "active_sub_strategy": decision.active_sub_strategy if decision else None,
        "universe_size": result.ranking.height,
        "candidates": candidates,
    }


@router.post(
    "/run",
    operation_id="runScreening",
    response_model=ScreeningRunResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def run_screening(
    payload: ScreeningRunRequest, request: Request
) -> dict[str, object]:
    context = request.app.state.context
    result = await to_thread(
        _screen,
        context.store,
        context.repository,
        context.config.root,
        payload,
    )
    return result


@router.get(
    "/snapshots",
    operation_id="listScreeningSnapshots",
    response_model=ScreeningSnapshotsResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_screening_snapshots(
    request: Request,
    strategy_id: str | None = None,
    start: date | None = None,
    end: date | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    if start is not None and end is not None and end < start:
        raise ApiError(400, "INVALID_ARGUMENT", "end must be on or after start")
    repository = request.app.state.context.repository
    return await to_thread(
        repository.list_screening_snapshots,
        strategy_id,
        start,
        end,
        limit,
        offset,
    )


def _snapshot_detail(
    snapshot_id: int, repository: WorkspaceRepository, store: ParquetStore
) -> dict[str, object] | None:
    snapshot = repository.get_screening_snapshot(snapshot_id)
    if snapshot is None:
        return None
    day = date.fromisoformat(str(snapshot["trade_date"]))
    candidates = snapshot["candidates"]
    assert isinstance(candidates, list)
    codes = [str(candidate["ts_code"]) for candidate in candidates]
    references: dict[str, dict[str, object]] = {}
    prices: dict[str, dict[str, object]] = {}
    if codes:
        with store.read_snapshot() as read:
            stock_basic = read("stock_basic").filter(pl.col("ts_code").is_in(codes))
            bars = read("daily_bars").filter(
                (pl.col("trade_date") == day) & pl.col("ts_code").is_in(codes)
            )
        references = {
            str(row["ts_code"]): row
            for row in stock_basic.select("ts_code", "name", "industry_l1").iter_rows(
                named=True
            )
        }
        prices = {
            str(row["ts_code"]): row
            for row in bars.select("ts_code", "close", "pre_close").iter_rows(
                named=True
            )
        }
    enriched: list[dict[str, object]] = []
    for candidate in candidates:
        code = str(candidate["ts_code"])
        ref, quote = references.get(code, {}), prices.get(code, {})
        close, previous = quote.get("close"), quote.get("pre_close")
        pct_change = None
        if (
            isinstance(close, (int, float))
            and isinstance(previous, (int, float))
            and previous != 0
        ):
            pct_change = (float(close) / float(previous) - 1.0) * 100.0
        enriched.append(
            {
                **candidate,
                "name": ref.get("name"),
                "industry_l1": ref.get("industry_l1"),
                "close": close,
                "pct_chg": pct_change,
            }
        )
    return {**snapshot, "candidates": enriched}


@router.get(
    "/snapshots/{snapshot_id}",
    operation_id="getScreeningSnapshot",
    response_model=ScreeningSnapshotResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_screening_snapshot(
    snapshot_id: int, request: Request
) -> dict[str, object]:
    context = request.app.state.context
    snapshot = await to_thread(
        _snapshot_detail, snapshot_id, context.repository, context.store
    )
    if snapshot is None:
        raise ApiError(
            404, "RESOURCE_NOT_FOUND", f"Screening snapshot not found: {snapshot_id}"
        )
    return snapshot
