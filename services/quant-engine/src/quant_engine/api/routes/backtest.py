"""Backtest submission, history and artifact endpoints."""

import json
import shutil
from asyncio import to_thread
from collections.abc import Mapping
from datetime import date
from math import isfinite, sqrt
from pathlib import Path
from statistics import mean, stdev
from threading import Event
from typing import Literal, cast

import polars as pl
from fastapi import APIRouter, Query, Request

from quant_engine.api.archive_service import set_backtest_archive
from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.jobs import ProgressCallback, ProviderRegistrar
from quant_engine.api.purge_service import delete_backtest
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    ArchiveResponse,
    BacktestDetailResponse,
    BacktestNavResponse,
    BacktestQuantilesResponse,
    BacktestsResponse,
    BacktestTradesResponse,
    JobEnvelopeResponse,
    PurgeResponse,
)
from quant_engine.api.schemas import ArchiveRequest, BacktestRequest
from quant_engine.api.strategy_service import load_strategy, validate_strategy_id
from quant_engine.backtest.portfolio import (
    default_portfolio_settings,
    entry_regime_attribution,
)
from quant_engine.backtest.run import run_backtest
from quant_engine.data.base import CROSS_ASSET_ETFS
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import WorkspaceRepository

router = APIRouter(prefix="/api/v1/backtests", tags=["backtests"])


def _record(repository: WorkspaceRepository, run_id: str) -> dict[str, object]:
    record = repository.backtest_run(run_id)
    if record is None:
        raise ApiError(404, "RESOURCE_NOT_FOUND", f"Backtest run not found: {run_id}")
    return record


def _directory(record: dict[str, object]) -> Path:
    directory = Path(str(record["artifact_dir"]))
    if not directory.is_dir():
        raise ApiError(404, "ARTIFACT_MISSING", "Backtest artifacts are missing")
    return directory


def _parquet(directory: Path, filename: str) -> pl.DataFrame:
    path = directory / filename
    if not path.is_file():
        raise ApiError(404, "ARTIFACT_MISSING", "Backtest artifacts are missing")
    return pl.read_parquet(path)


def _kpis(nav: pl.DataFrame) -> dict[str, float | None]:
    values = [
        float(value)
        for value in nav.get_column("nav").to_list()
        if isinstance(value, (int, float)) and isfinite(value)
    ]
    returns = [
        current / previous - 1.0
        for previous, current in zip(values, values[1:], strict=False)
        if previous > 0
    ]
    annualized = None
    if returns and values[0] > 0 and values[-1] >= 0:
        annualized = (values[-1] / values[0]) ** (252 / len(returns)) - 1.0
    peak = 0.0
    drawdown = 0.0
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            drawdown = min(drawdown, value / peak - 1.0)
    sharpe = None
    if len(returns) > 1:
        deviation = stdev(returns)
        if deviation > 0:
            sharpe = mean(returns) / deviation * sqrt(252)
    return {
        "annualized_return": annualized,
        "max_drawdown": drawdown if values else None,
        "sharpe_ratio": sharpe,
        "win_rate": sum(value > 0 for value in returns) / len(returns)
        if returns
        else None,
    }


def _coverage_warning(
    factor: str, summary: dict[str, object], audit: dict[str, object]
) -> dict[str, str]:
    days = summary.get("sample_days")
    low = summary.get("low_days")
    warmup = summary.get("warmup_low_days")
    empty = summary.get("empty_universe_days")
    code = "LOW_FACTOR_COVERAGE"
    severity = "warning"
    message = f"Factor {factor} has minimum coverage below 10%."
    if isinstance(days, int) and days > 0:
        if empty == days:
            code = "EMPTY_FACTOR_UNIVERSE"
            message = f"{factor} 的 {days} 个适用日均无合格股票，请检查行情和过滤条件。"
        elif isinstance(low, int) and low > 0 and low == warmup:
            code = "FACTOR_WARMUP"
            severity = "info" if low < days else "warning"
            window = summary.get("lookback_days")
            message = (
                f"{factor} 仅在预热期覆盖不足 10%（{low}/{days} 日）。"
                f"请预留 {window} 个交易日的历史行情。"
            )
        elif summary.get("average") == 0:
            code = "FACTOR_UNAVAILABLE"
            message = f"{factor} 在全部 {days} 个适用日均无有效值，无法区分股票。"
            if (
                factor
                in {"roe_ttm", "profit_yoy", "roe_ann", "ocf_to_bv", "ocf_to_eps"}
                and audit.get("pit_mode") is None
            ):
                message += (
                    "本次缺少可用财报，财务质量因子无法参与选股，"
                    "建议通过 sync-financials 补齐财报。"
                )
        elif isinstance(low, int) and low > 0:
            message = (
                f"{factor} 有 {low}/{days} 日覆盖不足 10%，"
                f"其中预热不足 {warmup} 日，股票池为空 {empty} 日。"
            )
    return {"code": code, "severity": severity, "message": message}


def _diagnostics(audit: dict[str, object]) -> list[dict[str, str]]:
    warnings: list[dict[str, str]] = []
    quotes = audit.get("daily_quote_coverage")
    if isinstance(quotes, dict):
        missing = quotes.get("missing_sessions")
        if isinstance(missing, int) and missing > 0:
            warnings.append(
                {
                    "code": "MARKET_SESSION_GAPS",
                    "severity": "warning",
                    "message": (
                        f"No daily bars for {missing} trading session(s). "
                        f"First and last quoted dates: {quotes.get('first_date')} "
                        f"/ {quotes.get('last_date')}."
                    ),
                }
            )
    coverage = audit.get("factor_coverage_summary")
    if isinstance(coverage, dict):
        for factor, summary in sorted(coverage.items()):
            if isinstance(summary, dict):
                minimum = summary.get("minimum")
                if isinstance(minimum, (int, float)) and minimum < 0.10:
                    warnings.append(_coverage_warning(factor, summary, audit))
    empty_days = audit.get("empty_signal_days")
    if isinstance(empty_days, int) and empty_days > 0:
        warnings.append(
            {
                "code": "EMPTY_SIGNAL_DAYS",
                "severity": "warning",
                "message": (
                    f"{empty_days} active signal day(s) had no ranked candidates."
                ),
            }
        )
    return sorted(warnings, key=lambda item: item["severity"] == "info")


def _detail(repository: WorkspaceRepository, run_id: str) -> dict[str, object]:
    record = _record(repository, run_id)
    directory = _directory(record)
    audit_path = directory / "audit_summary.json"
    if not audit_path.is_file():
        raise ApiError(404, "ARTIFACT_MISSING", "Backtest artifacts are missing")
    value = json.loads(audit_path.read_text(encoding="utf-8"))
    audit = value if isinstance(value, dict) else {}
    nav = _parquet(directory, "daily_nav.parquet")
    # Older runs retain the complete fills and execution-day regimes.
    if "entry_regime_attribution" not in audit and (
        directory / "trades.parquet"
    ).is_file():
        try:
            audit["entry_regime_attribution"] = entry_regime_attribution(
                nav, _parquet(directory, "trades.parquet")
            )
        except (pl.exceptions.PolarsError, KeyError, TypeError):
            # A partial legacy trade file must not prevent reading the NAV.
            pass
    return {
        "run_id": run_id,
        "strategy_id": record.get("strategy_id"),
        "strategy_version": audit.get("strategy_version"),
        "start_date": record.get("start_date"),
        "end_date": record.get("end_date"),
        "created_at": record.get("created_at"),
        "audit": audit,
        "kpis": _kpis(nav),
        "diagnostic_warnings": _diagnostics(audit),
    }


def _lttb(x: list[float], y: list[float], threshold: int) -> list[int]:
    length = len(x)
    if length <= threshold:
        return list(range(length))
    if threshold < 3:
        return [0, length - 1]
    selected = [0]
    bucket = (length - 2) / (threshold - 2)
    anchor = 0
    for index in range(threshold - 2):
        avg_start = min(int((index + 1) * bucket) + 1, length - 1)
        avg_end = min(int((index + 2) * bucket) + 1, length)
        avg_indices = list(range(avg_start, max(avg_start + 1, avg_end)))
        avg_x = sum(x[i] for i in avg_indices if i < length) / len(avg_indices)
        avg_y = sum(y[i] for i in avg_indices if i < length) / len(avg_indices)
        start = int(index * bucket) + 1
        end = min(int((index + 1) * bucket) + 1, length - 1)
        best, best_area = start, -1.0
        for candidate in range(start, max(start + 1, end)):
            area = abs(
                (x[anchor] - avg_x) * (y[candidate] - y[anchor])
                - (x[anchor] - x[candidate]) * (avg_y - y[anchor])
            )
            if area > best_area:
                best, best_area = candidate, area
        selected.append(best)
        anchor = best
    selected.append(length - 1)
    return selected


def _nav(
    directory: Path,
    store: ParquetStore,
    benchmark: str,
    downsample: int | None,
) -> dict[str, object]:
    frame = _parquet(directory, "daily_nav.parquet").sort("trade_date")
    if "confirmed_regime" in frame.columns:
        frame = frame.rename({"confirmed_regime": "signal_regime"})
    days = frame.get_column("trade_date").to_list()
    base_value: float | None = None
    benchmark_by_day: dict[date, float] = {}
    if days:
        with store.read_snapshot() as read:
            index_frame = (
                read.scan("index_daily", start=days[0], end=days[-1])
                .filter(pl.col("index_code") == benchmark)
                .select("trade_date", "close")
                .collect()
            )
        raw = {
            row["trade_date"]: row["close"]
            for row in index_frame.iter_rows(named=True)
        }
        base = raw.get(days[0])
        if isinstance(base, (int, float)) and isfinite(base) and base > 0:
            base_value = float(base)
            benchmark_by_day = {
                day: float(value) / base_value
                for day, value in raw.items()
                if isinstance(value, (int, float)) and isfinite(value)
            }
    points: list[dict[str, object]] = []
    peak, worst, worst_index = 0.0, 0.0, 0
    for point_index, row in enumerate(frame.iter_rows(named=True)):
        value = row.get("nav")
        nav_value = float(value) if isinstance(value, (int, float)) else 0.0
        peak = max(peak, nav_value)
        drawdown = nav_value / peak - 1 if peak else 0.0
        if drawdown < worst:
            worst, worst_index = drawdown, point_index
        points.append(
            {
                **row,
                "drawdown": drawdown,
                "benchmark_nav": benchmark_by_day.get(row["trade_date"])
                if base_value is not None
                else None,
            }
        )
    if downsample is not None and len(points) > downsample:
        mandatory = {0, len(points) - 1, worst_index}
        target = downsample - len(mandatory - {0, len(points) - 1})
        clean_y: list[float] = []
        last_valid = 0.0
        for point in points:
            value = point.get("nav")
            if isinstance(value, (int, float)) and isfinite(value):
                last_valid = float(value)
            clean_y.append(last_valid)
        if target < 3:
            sampled = {0, len(points) - 1}
        else:
            sampled = set(
                _lttb(
                    [
                        float(cast(date, point["trade_date"]).toordinal())
                        for point in points
                    ],
                    clean_y,
                    target,
                )
            )
        sampled.update(mandatory)
        points = [point for i, point in enumerate(points) if i in sampled]
    return {"items": points, "total": frame.height, "benchmark": benchmark}


def _quantiles(
    directory: Path,
    universe: str | None,
    scope: str | None,
    segment: str | None,
    horizon: int | None,
) -> dict[str, object]:
    frame = _parquet(directory, "quantile_stats.parquet")
    for column, value in (
        ("universe", universe),
        ("scope", scope),
        ("segment", segment),
        ("horizon", horizon),
    ):
        if value is not None:
            frame = frame.filter(pl.col(column) == value)
    return {"items": frame.to_dicts(), "total": frame.height}


def _trades(
    directory: Path,
    store: ParquetStore,
    ts_code: str | None,
    side: str | None,
    reason: str | None,
    limit: int,
    offset: int,
) -> dict[str, object]:
    path = directory / "trades.parquet"
    if not path.is_file():
        raise ApiError(404, "ARTIFACT_MISSING", "Backtest artifacts are missing")
    try:
        lazy = pl.scan_parquet(path)
        for column, value in (("ts_code", ts_code), ("side", side), ("reason", reason)):
            if value is not None:
                lazy = lazy.filter(pl.col(column) == value)
        total = int(lazy.select(pl.len()).collect().item())
        page = lazy.slice(offset, limit).collect()
    except pl.exceptions.PolarsError as error:
        raise ApiError(
            404, "ARTIFACT_MISSING", "Backtest artifacts are missing"
        ) from error
    codes = page.get_column("ts_code").unique().to_list() if page.height else []
    names: dict[str, str | None] = {}
    if codes:
        with store.read_snapshot() as read:
            stocks = (
                read.scan("stock_basic")
                .filter(pl.col("ts_code").is_in(codes))
                .select("ts_code", "name")
                .collect()
            )
        names = {
            row["ts_code"]: row["name"]
            for row in stocks.iter_rows(named=True)
        }
        for code in codes:
            if not names.get(code) and code in CROSS_ASSET_ETFS:
                names[code] = CROSS_ASSET_ETFS[code][0]
    items = [{**item, "name": names.get(item["ts_code"])} for item in page.to_dicts()]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def _cleanup(result: Mapping[str, object], root: Path) -> None:
    value = result.get("artifact_dir")
    if isinstance(value, str):
        directory = Path(value).resolve()
        if directory.parent == root.resolve() and directory.is_dir():
            shutil.rmtree(directory, ignore_errors=True)


@router.post(
    "",
    status_code=202,
    operation_id="startBacktest",
    response_model=JobEnvelopeResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def start_backtest(
    payload: BacktestRequest, request: Request
) -> dict[str, object]:
    context = request.app.state.context
    if (
        payload.start is not None
        and payload.end is not None
        and payload.end < payload.start
    ):
        raise ApiError(400, "INVALID_ARGUMENT", "end must be on or after start")
    loaded = await to_thread(
        load_strategy, payload.strategy_id, context.config.root, context.repository
    )
    if loaded.config.is_etf_allocation():
        bounds = await to_thread(context.store.etf_date_bounds)
        if bounds is None:
            bounds = await to_thread(context.store.market_date_bounds)
    else:
        bounds = await to_thread(context.store.market_date_bounds)
    if bounds is None:
        raise ApiError(400, "INVALID_ARGUMENT", "No workspace market data is available")
    start, end = payload.start or bounds[0], payload.end or bounds[1]
    if end < start:
        raise ApiError(400, "INVALID_ARGUMENT", "end must be on or after start")
    settings_values = (
        payload.settings.model_dump(exclude_none=True) if payload.settings else {}
    )
    try:
        settings = default_portfolio_settings(loaded.config, settings_values)
    except (TypeError, ValueError) as error:
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid portfolio settings") from error

    def operation(
        cancel_event: Event,
        progress: ProgressCallback,
        _register: ProviderRegistrar,
    ) -> dict[str, object]:
        outcome = run_backtest(
            context.config,
            loaded.config,
            loaded.registry,
            start,
            end,
            settings=settings,
            groups=payload.groups,
            cancel_event=cancel_event,
            progress_callback=progress,
        )
        try:
            audit = json.loads(
                (outcome.artifact_dir / "audit_summary.json").read_text(
                    encoding="utf-8"
                )
            )
        except Exception:
            _cleanup(
                {"artifact_dir": str(outcome.artifact_dir)},
                context.config.root / "backtest_artifacts",
            )
            raise
        return {
            "run_id": outcome.run_id,
            "artifact_dir": str(outcome.artifact_dir),
            "audit": audit,
        }

    def on_success(value: Mapping[str, object]) -> dict[str, object]:
        try:
            context.repository.save_backtest(
                str(value["run_id"]),
                Path(str(value["artifact_dir"])),
                cast(dict[str, object], value["audit"]),
                strategy_revision=loaded.record_revision,
            )
        except Exception:
            _cleanup(value, context.config.root / "backtest_artifacts")
            raise
        return {"run_id": value["run_id"]}

    def on_cancel(value: Mapping[str, object]) -> None:
        _cleanup(value, context.config.root / "backtest_artifacts")

    job = await to_thread(
        context.jobs.submit,
        "BACKTEST",
        {
            "strategy_id": payload.strategy_id,
            "strategy_revision": loaded.record_revision,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "groups": payload.groups,
            "settings": settings_values,
        },
        operation,
        on_success=on_success,
        on_cancel=on_cancel,
    )
    return {"job": job}


@router.get(
    "",
    operation_id="listBacktests",
    response_model=BacktestsResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_backtests(
    request: Request,
    strategy_id: str | None = None,
    archived: bool = False,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    if strategy_id is not None:
        validate_strategy_id(strategy_id)
    repository: WorkspaceRepository = request.app.state.context.repository
    return await to_thread(
        repository.list_backtest_runs, strategy_id, limit, offset, archived
    )


@router.delete(
    "/{run_id}",
    operation_id="deleteBacktest",
    response_model=PurgeResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def purge_backtest(
    request: Request,
    run_id: str,
    expected_revision: int = Query(ge=0, le=2**53 - 1),
) -> PurgeResponse:
    return await to_thread(
        delete_backtest, request.app.state.context.config, run_id, expected_revision
    )


@router.put(
    "/{run_id}/archive",
    operation_id="setBacktestArchive",
    response_model=ArchiveResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def archive_backtest(
    request: Request, run_id: str, payload: ArchiveRequest
) -> ArchiveResponse:
    return await to_thread(
        set_backtest_archive,
        request.app.state.context.config.database_path,
        run_id,
        payload,
    )


@router.get(
    "/{run_id}/nav",
    operation_id="getBacktestNav",
    response_model=BacktestNavResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_backtest_nav(
    run_id: str,
    request: Request,
    benchmark: Literal["000300.SH", "000985.CSI"] = Query(default="000300.SH"),
    downsample: int | None = Query(default=None, ge=3, le=5000),
) -> dict[str, object]:
    context = request.app.state.context

    def query() -> dict[str, object]:
        return {
            "run_id": run_id,
            **_nav(
                _directory(_record(context.repository, run_id)),
                context.store,
                benchmark,
                downsample,
            ),
        }

    return await to_thread(query)


@router.get(
    "/{run_id}/quantiles",
    operation_id="getBacktestQuantiles",
    response_model=BacktestQuantilesResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_backtest_quantiles(
    run_id: str,
    request: Request,
    universe: Literal["theoretical", "tradable"] | None = None,
    scope: Literal["ALL", "REGIME", "YEAR"] | None = None,
    segment: str | None = None,
    horizon: int | None = Query(default=None, ge=3, le=20),
) -> dict[str, object]:
    if horizon is not None and horizon not in (3, 5, 10, 20):
        raise ApiError(400, "INVALID_ARGUMENT", "Unsupported horizon")
    context = request.app.state.context

    def query() -> dict[str, object]:
        directory = _directory(_record(context.repository, run_id))
        return _quantiles(directory, universe, scope, segment, horizon)

    return await to_thread(query)


@router.get(
    "/{run_id}/trades",
    operation_id="listBacktestTrades",
    response_model=BacktestTradesResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_backtest_trades(
    run_id: str,
    request: Request,
    ts_code: str | None = None,
    side: Literal["BUY", "SELL"] | None = None,
    reason: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    context = request.app.state.context

    def query() -> dict[str, object]:
        directory = _directory(_record(context.repository, run_id))
        return _trades(directory, context.store, ts_code, side, reason, limit, offset)

    return await to_thread(query)


@router.get(
    "/{run_id}",
    operation_id="getBacktestDetail",
    response_model=BacktestDetailResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_backtest_detail(run_id: str, request: Request) -> dict[str, object]:
    repository: WorkspaceRepository = request.app.state.context.repository
    return await to_thread(_detail, repository, run_id)
