"""Strict, declarative YAML strategies with typed universe filters."""

import re
from collections.abc import Mapping, Sequence
from math import fsum, isfinite
from pathlib import Path
from typing import Any, Literal, Self

import polars as pl
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode

from quant_engine.factors.base import FACTOR_ID_PATTERN, Direction
from quant_engine.factors.registry import FactorRegistry
from quant_engine.regime.classifier import MarketRegime
from quant_engine.regime.macro import MacroRegime
from quant_engine.regime.sentiment import ShortTermState

BUILTIN_STRATEGIES = Path(__file__).resolve().parents[5] / "strategies" / "builtin"
ETF_CODE_PATTERN = r"^(51|56|58)[0-9]{4}\.SH$|^159[0-9]{3}\.SZ$"
_ETF_CODE_RE = re.compile(ETF_CODE_PATTERN)

BOOL_FILTER_FIELDS = ("is_st", "is_suspended", "is_one_word_limit_up")
REFERENCE_FILTER_FIELDS = {"board", "exchange", "industry_l1"}
TEXT_FILTER_FIELDS = ("ts_code", "board", "exchange", "industry_l1")
NUMBER_FILTER_FIELDS = (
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
)
FILTER_OPERATORS = ("eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in")
_BOOL_FIELDS = set(BOOL_FILTER_FIELDS)
_TEXT_FIELDS = set(TEXT_FILTER_FIELDS)
_NUMBER_FIELDS = set(NUMBER_FILTER_FIELDS)
_COMPARISONS = {"eq", "ne", "gt", "gte", "lt", "lte"}
_WEIGHT_TOLERANCE = 1e-6


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class UniverseFilterShape(_StrictModel):
    field: str
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in"]
    value: bool | str | int | float | list[str]


class UniverseFilter(UniverseFilterShape):

    @model_validator(mode="after")
    def check_type(self) -> Self:
        if self.field in _BOOL_FIELDS:
            if self.op not in ("eq", "ne") or type(self.value) is not bool:
                raise ValueError(f"{self.field} requires eq or ne and a boolean")
        elif self.field in _TEXT_FIELDS:
            if self.op in ("eq", "ne") and isinstance(self.value, str):
                return self
            if (
                self.op in ("in", "not_in")
                and isinstance(self.value, list)
                and self.value
            ):
                return self
            raise ValueError(
                f"{self.field} requires a string or a nonempty string list"
            )
        elif self.field in _NUMBER_FIELDS:
            if self.op not in _COMPARISONS or type(self.value) not in (int, float):
                raise ValueError(f"{self.field} requires a numeric comparison")
            assert isinstance(self.value, (int, float))
            try:
                finite = isfinite(self.value)
            except OverflowError:
                finite = False
            if not finite:
                raise ValueError(f"{self.field} requires a finite comparison value")
        else:
            raise ValueError(f"Unknown universe filter field {self.field!r}")
        return self

    def expression(self) -> pl.Expr:
        column = pl.col(self.field)
        value = self.value
        if self.field in _NUMBER_FIELDS:
            column = pl.when(column.is_finite()).then(column)
        if self.op in ("in", "not_in"):
            assert isinstance(value, list)
            matches = column.is_in(value)
            return matches if self.op == "in" else ~matches
        match self.op:
            case "eq":
                return column == value
            case "ne":
                return column != value
            case "gt":
                return column > value
            case "gte":
                return column >= value
            case "lt":
                return column < value
            case "lte":
                return column <= value
        raise AssertionError(f"Unsupported validated filter operation {self.op}")


class FactorWeightShape(_StrictModel):
    id: str
    weight: float
    direction: Direction | None = None


class FactorWeight(FactorWeightShape):
    id: str = Field(pattern=FACTOR_ID_PATTERN)
    weight: float = Field(gt=0, le=1, allow_inf_nan=False)


class SubStrategyShape(_StrictModel):
    top_k: int
    sell_rank_buffer: int | None = None
    max_position_weight: float | None = None
    max_industry_positions: int | None = None
    exit_mode: Literal["rank", "rules"] | None = None
    max_holding_days: int | None = None
    stop_loss_pct: float | None = None
    trailing_stop_activate_pct: float | None = None
    trailing_stop_drawdown_pct: float | None = None
    universe_filters: Sequence[UniverseFilterShape] | None = None
    factors: Sequence[FactorWeightShape] = Field(default_factory=list)


class SubStrategy(SubStrategyShape):
    top_k: int = Field(ge=0)
    sell_rank_buffer: int | None = Field(default=None, ge=1)
    max_position_weight: float | None = Field(
        default=None, gt=0, le=1, allow_inf_nan=False
    )
    max_industry_positions: int | None = Field(default=None, ge=1)
    max_holding_days: int | None = Field(default=None, ge=1, le=252)
    stop_loss_pct: float | None = Field(
        default=None, gt=0, lt=1, allow_inf_nan=False
    )
    trailing_stop_activate_pct: float | None = Field(
        default=None, gt=0, lt=5, allow_inf_nan=False
    )
    trailing_stop_drawdown_pct: float | None = Field(
        default=None, gt=0, lt=1, allow_inf_nan=False
    )
    universe_filters: list[UniverseFilter] | None = None
    factors: list[FactorWeight] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_factors(self) -> Self:
        if self.top_k == 0:
            if any(
                value is not None
                for value in (
                    self.sell_rank_buffer,
                    self.max_position_weight,
                    self.max_industry_positions,
                    self.exit_mode,
                    self.max_holding_days,
                    self.stop_loss_pct,
                    self.trailing_stop_activate_pct,
                    self.trailing_stop_drawdown_pct,
                )
            ):
                raise ValueError(
                    "A cash-only sub-strategy must not set holding or risk controls"
                )
            if self.factors:
                raise ValueError("A cash-only sub-strategy must have no factors")
            return self
        if (self.trailing_stop_activate_pct is None) != (
            self.trailing_stop_drawdown_pct is None
        ):
            raise ValueError(
                "trailing_stop_activate_pct and trailing_stop_drawdown_pct "
                "must be set together"
            )
        if self.exit_mode == "rules":
            if self.sell_rank_buffer is not None:
                raise ValueError(
                    "sell_rank_buffer cannot be combined with exit_mode='rules'"
                )
            if (
                self.max_holding_days is None
                and self.stop_loss_pct is None
                and self.trailing_stop_activate_pct is None
            ):
                raise ValueError(
                    "exit_mode='rules' requires at least one of max_holding_days, "
                    "stop_loss_pct, or trailing_stop parameters"
                )
        if self.sell_rank_buffer is not None and self.sell_rank_buffer < self.top_k:
            raise ValueError("sell_rank_buffer must be greater than or equal to top_k")
        ids = [factor.id for factor in self.factors]
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("Scoring requires a nonempty list of distinct factors")
        if abs(fsum(factor.weight for factor in self.factors) - 1) > _WEIGHT_TOLERANCE:
            raise ValueError("Factor weights must sum to one within 1e-6")
        return self


def resolve_direction(factor: FactorWeight, registry: FactorRegistry) -> Direction:
    try:
        default = registry.metadata(factor.id).default_direction
    except KeyError as error:
        raise ValueError(f"Unknown factor {factor.id!r}") from error
    direction = factor.direction if factor.direction is not None else default
    if direction is None:
        raise ValueError(
            f"Factor {factor.id!r} requires an explicit asc or desc direction"
        )
    return direction


class ExposureOverlayShape(_StrictModel):
    mode: Literal["vol_prop", "vol_slot"]
    target_vol: float
    min_exposure: float = 0.20
    defensive_cap: float = 1.0
    deadband: float = 0.15
    min_slots: int = 1
    reentry_cooldown_days: int = 10


class ExposureOverlay(ExposureOverlayShape):
    target_vol: float = Field(gt=0.05, le=1.0, allow_inf_nan=False)
    min_exposure: float = Field(default=0.20, ge=0.0, le=1.0, allow_inf_nan=False)
    defensive_cap: float = Field(default=1.0, gt=0.0, le=1.0, allow_inf_nan=False)
    deadband: float = Field(default=0.15, ge=0.0, le=0.5, allow_inf_nan=False)
    min_slots: int = Field(default=1, ge=0)
    reentry_cooldown_days: int = Field(default=10, ge=0, le=60)

    @model_validator(mode="after")
    def check_bounds(self) -> Self:
        if self.min_exposure > self.defensive_cap:
            raise ValueError(
                "exposure_overlay.min_exposure must be <= defensive_cap"
            )
        return self


class EtfAllocationShape(_StrictModel):
    mode: Literal["inverse_vol_rp", "equal_weight"]
    symbols: list[str]
    vol_window_days: int = 60
    max_weight: float = 0.50
    rebalance_deadband: float = 0.05


class EtfAllocationConfig(EtfAllocationShape):
    vol_window_days: int = Field(default=60, ge=5, le=252)
    max_weight: float = Field(default=0.50, gt=0.0, le=1.0, allow_inf_nan=False)
    rebalance_deadband: float = Field(default=0.05, ge=0.0, le=0.5, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_etf_allocation(self) -> Self:
        if not self.symbols:
            raise ValueError("etf_allocation.symbols must be nonempty")
        if len(set(self.symbols)) != len(self.symbols):
            raise ValueError("etf_allocation.symbols must be distinct")
        for symbol in self.symbols:
            if not _ETF_CODE_RE.fullmatch(symbol):
                raise ValueError(f"Unsupported ETF code {symbol!r}")
        if self.max_weight * len(self.symbols) < 1.0 - 1e-6:
            raise ValueError(
                "etf_allocation.max_weight * len(symbols) must be >= 1.0"
            )
        return self


class StrategyConfigShape(_StrictModel):
    id: str
    version: str
    universe_filters: Sequence[UniverseFilterShape] = Field(default_factory=list)
    sub_strategies: Mapping[str, SubStrategyShape]
    routes: dict[str, str]
    macro_routes: dict[str, str] | None = None
    sentiment_routes: dict[str, str] | None = None
    exposure_overlay: ExposureOverlayShape | None = None
    etf_allocation: EtfAllocationShape | None = None


class StrategyConfig(StrategyConfigShape):
    id: str = Field(pattern=FACTOR_ID_PATTERN)
    version: str = Field(min_length=1)
    universe_filters: list[UniverseFilter] = Field(default_factory=list)
    sub_strategies: dict[str, SubStrategy]
    exposure_overlay: ExposureOverlay | None = None
    etf_allocation: EtfAllocationConfig | None = None

    @model_validator(mode="after")
    def check_routes(self) -> Self:
        if self.id == "validate":
            raise ValueError("The strategy ID 'validate' is reserved")
        if set(self.routes) != {str(regime) for regime in MarketRegime}:
            raise ValueError("Routes must cover exactly the five market regimes")
        unknown = set(self.routes.values()) - self.sub_strategies.keys()
        if unknown:
            raise ValueError(
                f"Routes reference unknown sub-strategies: {sorted(unknown)}"
            )
        if self.macro_routes is not None and self.sentiment_routes is not None:
            raise ValueError("macro_routes and sentiment_routes are mutually exclusive")
        if self.macro_routes is not None:
            if set(self.macro_routes) != {str(regime) for regime in MacroRegime}:
                raise ValueError(
                    "macro_routes must cover exactly MACRO_BULL and MACRO_DEFENSIVE"
                )
            unknown_macro = set(self.macro_routes.values()) - self.sub_strategies.keys()
            if unknown_macro:
                raise ValueError(
                    f"macro_routes reference unknown sub-strategies: "
                    f"{sorted(unknown_macro)}"
                )
        if self.sentiment_routes is not None:
            if set(self.sentiment_routes) != {
                str(state) for state in ShortTermState
            }:
                raise ValueError(
                    "sentiment_routes must cover exactly ST_BULL_ACTIVE, "
                    "ST_OSC_ACTIVE, ST_BEAR_REBOUND, and ST_CASH_DEFENSE"
                )
            unknown_sentiment = (
                set(self.sentiment_routes.values()) - self.sub_strategies.keys()
            )
            if unknown_sentiment:
                raise ValueError(
                    f"sentiment_routes reference unknown sub-strategies: "
                    f"{sorted(unknown_sentiment)}"
                )
        if self.etf_allocation is not None and (
            self.macro_routes is not None
            or self.sentiment_routes is not None
            or self.exposure_overlay is not None
        ):
            raise ValueError(
                "etf_allocation cannot be combined with macro_routes, "
                "sentiment_routes, or exposure_overlay"
            )
        if self.exposure_overlay is not None:
            max_top_k = max(
                (branch.top_k for branch in self.sub_strategies.values()),
                default=0,
            )
            if self.exposure_overlay.min_slots > max_top_k:
                raise ValueError(
                    "exposure_overlay.min_slots must be <= max sub-strategy top_k"
                )
        return self

    def is_etf_allocation(self) -> bool:
        return self.etf_allocation is not None

    def uses_macro_routes(self) -> bool:
        return self.macro_routes is not None

    def uses_sentiment_routes(self) -> bool:
        return self.sentiment_routes is not None

    def branch_filters(self, branch_name: str) -> list[UniverseFilter]:
        extra = self.sub_strategies[branch_name].universe_filters or []
        return [*self.universe_filters, *extra]

    def all_filter_fields(self) -> set[str]:
        fields = {rule.field for rule in self.universe_filters}
        for branch in self.sub_strategies.values():
            for rule in branch.universe_filters or ():
                fields.add(rule.field)
        return fields

    def check_registry(self, registry: FactorRegistry) -> None:
        for branch in self.sub_strategies.values():
            for factor in branch.factors:
                resolve_direction(factor, registry)


class _StrategyLoader(yaml.SafeLoader):
    def construct_mapping(
        self, node: MappingNode, deep: bool = False
    ) -> dict[Any, Any]:
        self.flatten_mapping(node)
        seen: set[object] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise ConstructorError(
                    None, None, "Expected a string strategy key", key_node.start_mark
                )
            if key in seen:
                raise ConstructorError(
                    None, None, f"Duplicate strategy key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def load_strategy(path: Path, registry: FactorRegistry) -> StrategyConfig:
    """Load a safe YAML document and check all factor references before routing."""
    return parse_strategy(
        path.read_text(encoding="utf-8-sig"), registry, source=path.name
    )


def parse_strategy(
    content: str, registry: FactorRegistry, *, source: str = "strategy"
) -> StrategyConfig:
    try:
        data = yaml.load(content, Loader=_StrategyLoader)
    except yaml.YAMLError as error:
        raise ValueError(f"Invalid strategy YAML in {source}: {error}") from error
    strategy = StrategyConfig.model_validate(data)
    strategy.check_registry(registry)
    return strategy
