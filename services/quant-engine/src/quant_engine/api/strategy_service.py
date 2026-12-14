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
from quant_engine.strategy.schema import (
    BUILTIN_STRATEGIES,
    StrategyConfig,
    parse_strategy,
)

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
    archived_at: str | None = None
    record_revision: int = 0


def validate_strategy_id(strategy_id: str) -> None:
    if not _STRATEGY_ID.fullmatch(strategy_id) or strategy_id == "validate":
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid strategy_id")


def _path(directory: Path, strategy_id: str, suffix: str = ".yaml") -> Path:
    resolved_directory = directory.resolve()
    candidate = (resolved_directory / f"{strategy_id}{suffix}").resolve()
    if candidate.parent != resolved_directory:
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid strategy path")
    return candidate


def load_strategy(
    strategy_id: str,
    config_root: Path,
    repository: WorkspaceRepository,
    *,
    reject_inactive: bool = True,
    registry: FactorRegistry | None = None,
) -> LoadedStrategy:
    validate_strategy_id(strategy_id)
    record = repository.strategy(strategy_id)
    builtin_path = _path(BUILTIN_STRATEGIES, strategy_id)
    bundled = builtin_path.is_file()
    builtin = bundled or bool(record and record.get("is_builtin"))
    if bundled:
        content = builtin_path.read_text(encoding="utf-8-sig")
    elif record and (builtin or record.get("yaml_content")):
        content = str(record.get("yaml_content", ""))
    else:
        workspace_dir = config_root / "strategies"
        workspace_path = _path(workspace_dir, strategy_id)
        if not workspace_path.is_file():
            workspace_path = _path(workspace_dir, strategy_id, ".yml")
        content = (
            workspace_path.read_text(encoding="utf-8-sig")
            if workspace_path.is_file()
            else ""
        )
    if not content:
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Strategy not found")
    stored = record if record and not bundled else {}
    archived_at = str(stored["archived_at"]) if stored.get("archived_at") else None
    active = archived_at is None and bool(stored.get("is_active", True))
    if reject_inactive and archived_at is not None:
        raise ApiError(
            409,
            "CONFLICT",
            "The strategy is archived",
            {"reason": "STRATEGY_ARCHIVED"},
        )
    if reject_inactive and not active:
        raise ApiError(
            409,
            "CONFLICT",
            "The strategy is inactive",
            {"reason": "STRATEGY_INACTIVE"},
        )
    registry = registry or FactorRegistry()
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
        archived_at,
        int(str(stored["record_revision"]))
        if stored
        else (0 if builtin else repository.file_strategy_revision(strategy_id)),
    )
