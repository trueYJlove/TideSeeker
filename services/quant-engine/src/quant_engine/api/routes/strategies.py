"""Strategy metadata, validation and atomic local strategy editing endpoints."""

from asyncio import to_thread
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import yaml
from fastapi import APIRouter, Query, Request, status
from fastapi import Path as PathParam
from pydantic import ValidationError

from quant_engine.api.archive_service import set_strategy_archive, stale_record
from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.purge_service import delete_strategy
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    ArchiveResponse,
    AvailableFactor,
    PurgeResponse,
    StrategiesResponse,
    StrategyDetailResponse,
    StrategyMetadata,
    StrategyMutationResponse,
    StrategyUpdateResponse,
    StrategyValidationResponse,
    UniverseFilterSchema,
)
from quant_engine.api.schemas import (
    StrategyArchiveRequest,
    StrategyConfigInput,
    StrategyCreateRequest,
    StrategyUpdateRequest,
    StrategyValidateRequest,
)
from quant_engine.api.strategy_service import (
    STRATEGY_ID_PATTERN,
    load_strategy,
    validate_strategy_id,
)
from quant_engine.db.repositories import WorkspaceRepository, strategy_revision_floor
from quant_engine.db.sqlite import transaction
from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.schema import (
    BUILTIN_STRATEGIES,
    StrategyConfig,
    parse_strategy,
)

router = APIRouter(tags=["strategies"])


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _normalise(
    yaml_content: str | None, parsed_config: StrategyConfigInput | None
) -> tuple[StrategyConfig, str, str]:
    if parsed_config is not None:
        source = yaml.safe_dump(
            parsed_config.model_dump(mode="python", exclude_none=True),
            allow_unicode=True,
            sort_keys=False,
        )
    elif yaml_content is not None:
        source = yaml_content
    else:
        raise ValueError("Missing strategy input")
    config = parse_strategy(source, FactorRegistry(), source="strategy")
    if config.id == "validate":
        raise ValueError("Reserved strategy ID")
    normalized = yaml.safe_dump(
        config.model_dump(mode="python", exclude_none=True),
        allow_unicode=True,
        sort_keys=False,
    )
    return config, normalized, sha256(normalized.encode("utf-8")).hexdigest()


def _validation_error(error: Exception) -> list[dict[str, object]]:
    if isinstance(error, ValidationError):
        return [
            {
                "loc": list(item.get("loc", ())),
                "code": str(item.get("type", "validation_error")),
                "message": "Invalid strategy configuration",
            }
            for item in error.errors(include_url=False)
        ]
    if isinstance(error, yaml.YAMLError):
        return [{"loc": [], "code": "yaml_error", "message": "Invalid YAML syntax"}]
    message = (
        "Unknown or unsupported factor"
        if "factor" in str(error).lower()
        else "Invalid strategy configuration"
    )
    return [{"loc": [], "code": "strategy_error", "message": message}]


@router.get(
    "/api/v1/strategies",
    operation_id="listStrategies",
    response_model=StrategiesResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_strategies(
    request: Request, archived: bool = False
) -> dict[str, object]:
    repository: WorkspaceRepository = request.app.state.context.repository
    items = await to_thread(repository.list_strategies, archived)
    return {"items": items, "total": len(items)}


@router.get(
    "/api/v1/strategies/{strategy_id}",
    operation_id="getStrategyDetail",
    response_model=StrategyDetailResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_strategy_detail(
    request: Request,
    strategy_id: str = PathParam(pattern=STRATEGY_ID_PATTERN),
) -> dict[str, object]:
    validate_strategy_id(strategy_id)
    context = request.app.state.context
    loaded = await to_thread(
        load_strategy,
        strategy_id,
        context.config.root,
        context.repository,
        reject_inactive=False,
    )
    metadata = StrategyMetadata(
        id=strategy_id,
        version=loaded.config.version,
        content_hash=loaded.content_hash,
        is_builtin=loaded.is_builtin,
        is_active=loaded.is_active,
        updated_at=loaded.updated_at,
        archived_at=loaded.archived_at,
        record_revision=loaded.record_revision,
    )
    names = {
        "rps_20d": ("20 日相对强度", "momentum"),
        "trend_r2_slope_60d": ("趋势斜率", "momentum"),
        "dist_high_60d": ("距 60 日高点", "momentum"),
        "ret_5d": ("5 日收益", "reversal"),
        "bias_20d": ("20 日乖离率", "reversal"),
        "price_pos_20d": ("20 日价格位置", "reversal"),
        "vol_ratio_5_20": ("量比", "volume"),
        "turnover_20d": ("20 日换手率", "volume"),
        "up_vol_ratio_20d": ("上涨成交占比", "volume"),
        "implied_circ_mv_20d": ("20 日隐含流通市值", "volume"),
        "vol_20d": ("20 日波动率", "volatility"),
        "downside_vol_20d": ("下行波动率", "volatility"),
        "max_dd_60d": ("60 日最大回撤", "volatility"),
        "ep_ttm": ("盈利收益率", "fundamental"),
        "roe_ttm": ("净资产收益率", "fundamental"),
        "profit_yoy": ("净利润同比", "fundamental"),
        "roe_ann": ("年化 ROE", "fundamental"),
        "ocf_to_bv": ("经营现金流/净资产", "fundamental"),
        "ocf_to_eps": ("现金流含金量", "fundamental"),
        "ret_3d": ("3 日收益", "short_term"),
        "vol_ratio_3_20": ("3/20 日量比", "short_term"),
        "limit_up_count_10d": ("10 日涨停次数", "short_term"),
        "intraday_strength_5d": ("5 日收盘承接强度", "short_term"),
        "turnover_std_10d": ("10 日换手波动率", "short_term"),
        "amp_5d": ("5 日平均振幅", "short_term"),
        "ov_minus_id_10d": ("10 日隔夜减日内", "short_term"),
        "corr_pv_10d": ("10 日价量相关性", "short_term"),
        "turnover_5d": ("5 日换手率", "short_term"),
        "log_price": ("对数股价", "short_term"),
    }
    factors = [
        AvailableFactor(
            id=meta.id,
            lookback_days=meta.lookback_days,
            default_direction=meta.default_direction,
            requires_fundamental=meta.requires_fundamental,
            display_name=names.get(meta.id, (meta.id, "other"))[0],
            category=names.get(meta.id, (meta.id, "other"))[1],
        )
        for meta in loaded.registry.all_metadata()
    ]
    return {
        "metadata": metadata,
        "yaml_content": loaded.content,
        "parsed_config": loaded.config,
        "available_factors": factors,
        "universe_filter_schema": UniverseFilterSchema(
            boolean_fields=["is_st", "is_suspended", "is_one_word_limit_up"],
            text_fields=["ts_code", "board", "exchange", "industry_l1"],
            numeric_fields=[
                "close",
                "volume",
                "amount",
                "turnover_rate",
                "total_mv",
                "circ_mv",
                "med_amount_20d",
                "industry_amt_share_pct",
                "list_days",
                "pe_ttm",
            ],
            operators=["eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in"],
            units={
                "close": "CNY/share",
                "volume": "share",
                "amount": "CNY",
                "turnover_rate": "%",
                "total_mv": "CNY",
                "circ_mv": "CNY",
                "med_amount_20d": "CNY",
                "industry_amt_share_pct": "pct",
                "list_days": "days",
                "pe_ttm": "x",
            },
            boards=["MAIN", "CHINEXT", "STAR", "BSE"],
        ),
    }


@router.post(
    "/api/v1/strategies/validate",
    operation_id="validateStrategy",
    response_model=StrategyValidationResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def validate_strategy(payload: StrategyValidateRequest) -> dict[str, object]:
    try:
        config, normalized, digest = await to_thread(
            _normalise, payload.yaml_content, payload.parsed_config
        )
    except (ValidationError, ValueError, yaml.YAMLError) as error:
        return {
            "valid": False,
            "content_hash": None,
            "parsed_config": None,
            "normalized_yaml": None,
            "errors": _validation_error(error),
        }
    return {
        "valid": True,
        "content_hash": digest,
        "parsed_config": config,
        "normalized_yaml": normalized,
        "errors": [],
    }


def _write_strategy(
    database_path: Path,
    config: StrategyConfig,
    content: str,
    digest: str,
    *,
    is_active: bool | None,
    create_only: bool,
    replace_content: bool = True,
    fallback_active: bool = True,
    loaded_revision: int = 0,
) -> StrategyMetadata:
    """Commit one authoritative strategy record, without writing a YAML mirror."""
    timestamp = _now()
    with transaction(database_path, immediate=True) as db:
        floor = strategy_revision_floor(db, config.id)
        if not create_only and loaded_revision < floor:
            raise stale_record()
        existing = db.execute(
            """SELECT version, content_hash, is_builtin, is_active,
                      archived_at, record_revision
            FROM strategies WHERE id=?""",
            (config.id,),
        ).fetchone()
        if existing is not None:
            if create_only:
                raise ApiError(
                    409,
                    "CONFLICT",
                    "Strategy already exists",
                    {"reason": "STRATEGY_ALREADY_EXISTS"},
                )
            if existing[2]:
                raise ApiError(
                    403,
                    "FORBIDDEN",
                    "Built-in strategies are immutable",
                    {"reason": "BUILTIN_STRATEGY_IMMUTABLE"},
                )
            if existing[4] is not None:
                raise ApiError(
                    409,
                    "CONFLICT",
                    "Restore the strategy before editing",
                    {"reason": "STRATEGY_ARCHIVED"},
                )
            # An activation-only save must not restore an older, pre-lock YAML.
            active = bool(existing[3]) if is_active is None else is_active
            if replace_content:
                version = config.version
                db.execute(
                    """UPDATE strategies SET version=?, yaml_content=?, content_hash=?,
                    is_active=?, updated_at=?, record_revision=record_revision+1
                    WHERE id=?""",
                    (version, content, digest, active, timestamp, config.id),
                )
            else:
                version, digest = existing[:2]
                db.execute(
                    "UPDATE strategies SET is_active=?, updated_at=?, "
                    "record_revision=record_revision+1 WHERE id=?",
                    (active, timestamp, config.id),
                )
        else:
            version = config.version
            active = fallback_active if is_active is None else is_active
            db.execute(
                """INSERT INTO strategies
                (id, version, yaml_content, content_hash, is_builtin, is_active,
                 updated_at, record_revision) VALUES (?, ?, ?, ?, 0, ?, ?, ?)""",
                (config.id, version, content, digest, active, timestamp, floor),
            )
    return StrategyMetadata(
        id=config.id,
        version=version,
        content_hash=digest,
        is_builtin=False,
        is_active=active,
        updated_at=timestamp,
        record_revision=existing[5] + 1 if existing else floor,
    )


def _create_strategy(
    repository: WorkspaceRepository,
    database_path: Path,
    config_root: Path,
    config: StrategyConfig,
    content: str,
    digest: str,
    *,
    is_active: bool,
) -> StrategyMetadata:
    workspace_dir = (config_root / "strategies").resolve()
    if repository.strategy(config.id) is not None or any(
        (directory / f"{config.id}{suffix}").is_file()
        for directory in (workspace_dir, BUILTIN_STRATEGIES)
        for suffix in (".yaml", ".yml")
    ):
        raise ApiError(
            409,
            "CONFLICT",
            "Strategy already exists",
            {"reason": "STRATEGY_ALREADY_EXISTS"},
        )
    return _write_strategy(
        database_path,
        config,
        content,
        digest,
        is_active=is_active,
        create_only=True,
    )


@router.post(
    "/api/v1/strategies",
    operation_id="createStrategy",
    status_code=status.HTTP_201_CREATED,
    response_model=StrategyMutationResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def create_strategy(
    payload: StrategyCreateRequest, request: Request
) -> dict[str, object]:
    validate_strategy_id(payload.id)
    context = request.app.state.context
    try:
        config, content, digest = await to_thread(
            _normalise, payload.yaml_content, None
        )
    except (ValidationError, ValueError, yaml.YAMLError) as error:
        raise ApiError(
            400, "INVALID_ARGUMENT", "Strategy configuration is invalid"
        ) from error
    if config.id != payload.id:
        raise ApiError(400, "INVALID_ARGUMENT", "Strategy ID does not match its YAML")
    metadata = await to_thread(
        _create_strategy,
        context.repository,
        context.config.database_path,
        context.config.root,
        config,
        content,
        digest,
        is_active=payload.is_active,
    )
    return {"metadata": metadata, "yaml_content": content, "parsed_config": config}


@router.delete(
    "/api/v1/strategies/{strategy_id}",
    operation_id="deleteStrategy",
    response_model=PurgeResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def purge_strategy(
    request: Request,
    strategy_id: str = PathParam(pattern=STRATEGY_ID_PATTERN),
    expected_revision: int = Query(ge=0, le=2**53 - 1),
    expected_content_hash: str = Query(pattern=r"^[0-9a-f]{64}$"),
) -> PurgeResponse:
    validate_strategy_id(strategy_id)
    return await to_thread(
        delete_strategy,
        request.app.state.context.config,
        strategy_id,
        expected_revision,
        expected_content_hash,
    )


@router.put(
    "/api/v1/strategies/{strategy_id}/archive",
    operation_id="setStrategyArchive",
    response_model=ArchiveResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def archive_strategy(
    request: Request,
    payload: StrategyArchiveRequest,
    strategy_id: str = PathParam(pattern=STRATEGY_ID_PATTERN),
) -> ArchiveResponse:
    validate_strategy_id(strategy_id)
    context = request.app.state.context
    return await to_thread(
        set_strategy_archive, context.config, context.repository, strategy_id, payload
    )


@router.put(
    "/api/v1/strategies/{strategy_id}",
    operation_id="updateStrategy",
    response_model=StrategyUpdateResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def update_strategy(
    request: Request,
    payload: StrategyUpdateRequest,
    strategy_id: str = PathParam(pattern=STRATEGY_ID_PATTERN),
) -> dict[str, object]:
    validate_strategy_id(strategy_id)
    context = request.app.state.context
    loaded = await to_thread(
        load_strategy,
        strategy_id,
        context.config.root,
        context.repository,
        reject_inactive=False,
    )
    if loaded.is_builtin:
        raise ApiError(
            403,
            "FORBIDDEN",
            "Built-in strategies are immutable",
            {"reason": "BUILTIN_STRATEGY_IMMUTABLE"},
        )
    if payload.yaml_content is not None:
        try:
            config, content, digest = await to_thread(
                _normalise, payload.yaml_content, None
            )
        except (ValidationError, ValueError, yaml.YAMLError) as error:
            raise ApiError(
                400, "INVALID_ARGUMENT", "Strategy configuration is invalid"
            ) from error
    else:
        config, content, digest = loaded.config, loaded.content, loaded.content_hash
    if config.id != strategy_id:
        raise ApiError(400, "INVALID_ARGUMENT", "Strategy ID does not match its YAML")
    metadata = await to_thread(
        _write_strategy,
        context.config.database_path,
        config,
        content,
        digest,
        is_active=payload.is_active,
        create_only=False,
        replace_content=payload.yaml_content is not None,
        fallback_active=loaded.is_active,
        loaded_revision=loaded.record_revision,
    )
    return {"metadata": metadata}
