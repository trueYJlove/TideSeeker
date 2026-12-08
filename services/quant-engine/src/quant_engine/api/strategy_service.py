"""Validated, path-safe strategy loading shared by API execution routes."""

import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import yaml

from quant_engine.api.errors import ApiError
from quant_engine.db.repositories import WorkspaceRepository
from quant_engine.factors.base import FACTOR_ID_PATTERN
from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.schema import StrategyConfig, parse_strategy

STRATEGY_ID_PATTERN = FACTOR_ID_PATTERN
_STRATEGY_ID = re.compile(STRATEGY_ID_PATTERN)


@dataclass(frozen=True, slots=True)
class LoadedStrategy:
    registry: FactorRegistry
    config: StrategyConfig
    content: str
    is_builtin: bool
    is_active: bool
    updated_at: str | None
    content_hash: str


def validate_strategy_id(strategy_id: str) -> None:
    if not _STRATEGY_ID.fullmatch(strategy_id) or strategy_id == "validate":
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid strategy_id")


def _path(directory: Path, strategy_id: str) -> Path:
    resolved_directory = directory.resolve()
    candidate = (resolved_directory / f"{strategy_id}.yaml").resolve()
    if candidate.parent != resolved_directory:
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid strategy path")
    return candidate


def load_strategy(
    strategy_id: str,
    config_root: Path,
    repository: WorkspaceRepository,
    *,
    reject_inactive: bool = True,
) -> LoadedStrategy:
    validate_strategy_id(strategy_id)
    record = repository.strategy(strategy_id)
    builtin_dir = Path(__file__).resolve().parents[5] / "strategies" / "builtin"
    builtin_path = _path(builtin_dir, strategy_id)
    workspace_dir = config_root / "strategies"
    workspace_path = _path(workspace_dir, strategy_id)
    builtin = builtin_path.is_file() or bool(record and record.get("is_builtin"))
    if builtin:
        content = (
            builtin_path.read_text(encoding="utf-8-sig")
            if builtin_path.is_file()
            else str(record.get("yaml_content", ""))
            if record
            else ""
        )
    else:
        content = (
            str(record.get("yaml_content", ""))
            if record and record.get("yaml_content")
            else workspace_path.read_text(encoding="utf-8-sig")
            if workspace_path.is_file()
            else ""
        )
    if not content:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Strategy not found")
    active = bool(record.get("is_active", True)) if record else True
    if reject_inactive and not active:
        raise ApiError(
            409,
            "CONFLICT",
            "The strategy is inactive",
            {"reason": "STRATEGY_INACTIVE"},
        )
    registry = FactorRegistry()
    try:
        config = parse_strategy(content, registry, source="strategy")
    except (ValueError, yaml.YAMLError) as error:
        raise ApiError(
            400, "INVALID_ARGUMENT", "Strategy configuration is invalid"
        ) from error
    if config.id != strategy_id:
        raise ApiError(400, "INVALID_ARGUMENT", "Strategy ID does not match its YAML")
    digest = sha256(content.encode("utf-8")).hexdigest()
    updated_at = (
        str(record["updated_at"]) if record and record.get("updated_at") else None
    )
    return LoadedStrategy(
        registry,
        config,
        content,
        builtin,
        active,
        updated_at,
        digest,
    )
