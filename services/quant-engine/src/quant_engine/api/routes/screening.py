"""Today's screening run and persisted snapshot queries."""

from asyncio import to_thread
from datetime import date
from pathlib import Path

import polars as pl
from fastapi import APIRouter, Query, Request
from fastapi import Path as PathParam

from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    CandidateUpdateResponse,
    ScreeningRunResponse,
    ScreeningSnapshotResponse,
    ScreeningSnapshotsResponse,
)
from quant_engine.api.schemas import ScreeningCandidatePatchRequest, ScreeningRunRequest
from quant_engine.api.strategy_service import load_strategy, validate_strategy_id
from quant_engine.backtest.portfolio import rebalance_interval
from quant_engine.data.base import CROSS_ASSET_ETFS
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import ArchivedStrategyError, WorkspaceRepository
from quant_engine.strategy.holdings import evaluate_open_holdings
from quant_engine.strategy.router import StrategyRouter

router = APIRouter(prefix="/api/v1/screening", tags=["screening"])


def _screen(
    store: ParquetStore,
    repository: WorkspaceRepository,
    config_root: Path,
    request: ScreeningRunRequest,
) -> dict[str, object]:
    loaded = load_strategy(request.strategy_id, config_root, repository)
    strategy, registry = loaded.config, loaded.registry
    with store.read_snapshot() as read:
        if request.trade_date is not None:
            day = request.trade_date
        elif strategy.is_etf_allocation():
            day = (
                read.scan("etf_bars")
                .select(pl.col("trade_date").max())
                .collect()
                .item()
                or read.scan("daily_bars")
                .select(pl.col("trade_date").max())
                .collect()
                .item()
            )
        else:
            day = (
                read.scan("daily_bars")
                .select(pl.col("trade_date").max())
                .collect()
                .item()
            )
        if day is None:
            raise ApiError(
                400, "INVALID_ARGUMENT", "No workspace market data is available"
            )
        result = StrategyRouter(strategy, registry).screen_snapshot(
            read, day, manual_override=request.manual_override
        )
        open_trades = (
            repository.list_open_trades_for_strategy(strategy.id, day)
            if result.route is not None
            else []
        )
        holding_advisories = (
            evaluate_open_holdings(read, strategy, result, day, open_trades)
            if result.route is not None and open_trades
            else []
        )
    decision = result.route
    if decision is None:
        status = "no_regime"
        snapshot_id = None
    else:
        # Custom strategies may map any regime to an active or cash branch.
        status = "cash_only" if decision.sub_strategy.top_k == 0 else "ok"
        try:
            snapshot_id = repository.save_screen(
                day,
                strategy,
                loaded.content,
                result,
                is_builtin=loaded.is_builtin,
                strategy_revision=loaded.record_revision,
            )
        except ArchivedStrategyError as error:
            raise ApiError(
                409,
                "CONFLICT",
                "The strategy was archived",
                {"reason": "STRATEGY_ARCHIVED"},
            ) from error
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
        "target_exposure": decision.target_exposure if decision else None,
        "target_positions": decision.sub_strategy.top_k if decision else None,
        "max_position_weight": (
            decision.sub_strategy.max_position_weight if decision else None
        ),
        "market_vol_20d": decision.market_vol_20d if decision else None,
        "sell_rank_buffer": (
            decision.sub_strategy.sell_rank_buffer if decision else None
        ),
        "rebalance_period_days": rebalance_interval(strategy.id),
        "exposure_mode": (
            strategy.exposure_overlay.mode
            if strategy.exposure_overlay is not None
            else None
        ),
        "holding_advisories": holding_advisories,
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
    if strategy_id is not None:
        validate_strategy_id(strategy_id)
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
    snapshot_id: int,
    repository: WorkspaceRepository,
    store: ParquetStore,
    config_root: Path,
) -> dict[str, object] | None:
    snapshot = repository.get_screening_snapshot(snapshot_id)
    if snapshot is None:
        return None
    day = date.fromisoformat(str(snapshot["trade_date"]))
    strategy_id = str(snapshot["strategy_id"])
    candidates = snapshot["candidates"]
    assert isinstance(candidates, list)
    codes = [str(candidate["ts_code"]) for candidate in candidates]
    open_trades = repository.list_open_trades_for_strategy(strategy_id, day)
    references: dict[str, dict[str, object]] = {}
    prices: dict[str, dict[str, object]] = {}
    holding_advisories: list[dict[str, object]] = []
    loaded = None
    if open_trades:
        try:
            loaded = load_strategy(strategy_id, config_root, repository)
        except ApiError:
            loaded = None
    if codes or open_trades:
        with store.read_snapshot() as read:
            if codes:
                stock_basic = (
                    read.scan("stock_basic")
                    .filter(pl.col("ts_code").is_in(codes))
                    .select("ts_code", "name", "industry_l1")
                    .collect()
                )
                bars = (
                    read.scan("daily_bars", start=day, end=day)
                    .filter(pl.col("ts_code").is_in(codes))
                    .select("ts_code", "close", "pre_close")
                    .collect()
                )
                references = {
                    str(row["ts_code"]): row
                    for row in stock_basic.select(
                        "ts_code", "name", "industry_l1"
                    ).iter_rows(named=True)
                }
                prices = {
                    str(row["ts_code"]): row
                    for row in bars.select("ts_code", "close", "pre_close").iter_rows(
                        named=True
                    )
                }
                missing_codes = [code for code in codes if code not in references]
                if missing_codes:
                    for code in missing_codes:
                        if code in CROSS_ASSET_ETFS:
                            etf_name, etf_cat = CROSS_ASSET_ETFS[code]
                            references[code] = {
                                "ts_code": code,
                                "name": etf_name,
                                "industry_l1": etf_cat,
                            }
                missing_price_codes = [code for code in codes if code not in prices]
                if missing_price_codes:
                    etf_rows = (
                        read.scan("etf_bars", start=day, end=day)
                        .filter(pl.col("ts_code").is_in(missing_price_codes))
                        .select("ts_code", "close", "pre_close")
                        .collect()
                    )
                    for row in etf_rows.select(
                        "ts_code", "close", "pre_close"
                    ).iter_rows(named=True):
                        prices[str(row["ts_code"])] = row
            if open_trades and loaded is not None:
                manual_override = (
                    str(snapshot["effective_regime"])
                    if snapshot.get("is_manual_override")
                    else None
                )
                screen = StrategyRouter(loaded.config, loaded.registry).screen_snapshot(
                    read, day, manual_override=manual_override
                )
                holding_advisories = evaluate_open_holdings(
                    read, loaded.config, screen, day, open_trades
                )
                decision = screen.route
                if decision is not None:
                    if snapshot.get("target_positions") is None:
                        snapshot["target_positions"] = decision.sub_strategy.top_k
                    if snapshot.get("target_exposure") is None:
                        snapshot["target_exposure"] = decision.target_exposure
                    if snapshot.get("max_position_weight") is None:
                        snapshot["max_position_weight"] = (
                            decision.sub_strategy.max_position_weight
                        )
                    if snapshot.get("market_vol_20d") is None:
                        snapshot["market_vol_20d"] = decision.market_vol_20d
                    if snapshot.get("sell_rank_buffer") is None:
                        snapshot["sell_rank_buffer"] = (
                            decision.sub_strategy.sell_rank_buffer
                        )
                    if snapshot.get("rebalance_period_days") is None:
                        snapshot["rebalance_period_days"] = rebalance_interval(
                            loaded.config.id
                        )
                    if snapshot.get("exposure_mode") is None:
                        snapshot["exposure_mode"] = (
                            loaded.config.exposure_overlay.mode
                            if loaded.config.exposure_overlay is not None
                            else None
                        )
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
    return {
        **snapshot,
        "candidates": enriched,
        "holding_advisories": holding_advisories,
    }


@router.get(
    "/snapshots/{snapshot_id}",
    operation_id="getScreeningSnapshot",
    response_model=ScreeningSnapshotResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_screening_snapshot(
    request: Request,
    snapshot_id: int = PathParam(ge=1),
) -> dict[str, object]:
    context = request.app.state.context
    snapshot = await to_thread(
        _snapshot_detail,
        snapshot_id,
        context.repository,
        context.store,
        context.config.root,
    )
    if snapshot is None:
        raise ApiError(
            404, "RESOURCE_NOT_FOUND", f"Screening snapshot not found: {snapshot_id}"
        )
    return snapshot


@router.patch(
    "/snapshots/{snapshot_id}/candidates/{ts_code}",
    operation_id="updateScreeningCandidate",
    response_model=CandidateUpdateResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def update_screening_candidate(
    request: Request,
    payload: ScreeningCandidatePatchRequest,
    snapshot_id: int = PathParam(ge=1),
    ts_code: str = PathParam(pattern=r"^[0-9]{6}\.(SH|SZ|BJ)$"),
) -> dict[str, object]:
    repository: WorkspaceRepository = request.app.state.context.repository
    result = await to_thread(
        repository.update_screening_candidate,
        snapshot_id,
        ts_code,
        payload.model_dump(exclude_unset=True),
    )
    if result is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Screening candidate not found")
    return result
