"""Factor lookup, point-in-time preparation, and the 120/90 session guard."""

from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path

import polars as pl

from quant_engine.data.pit import join_financial_asof
from quant_engine.factors.base import KEY_COLUMNS, BaseFactor, FactorMeta
from quant_engine.factors.builtin import builtins
from quant_engine.factors.plugin import PluginValidationError, read_plugin

_FINANCIAL_COLUMNS = (
    "net_profit_ttm",
    "net_profit_cum",
    "net_profit_cum_ly",
    "equity_begin",
    "equity_end",
    "roe_ann",
    "ocf_to_bv",
    "ocf_to_eps",
    "revenue_yoy",
    "profit_yoy_reported",
    "gross_margin",
)
_MARKET_COLUMNS = (
    "ts_code",
    "trade_date",
    "open",
    "high",
    "low",
    "close",
    "pre_close",
    "adj_factor",
    "volume",
    "amount",
    "turnover_rate",
    "total_mv",
    "circ_mv",
    "up_limit",
    "down_limit",
    "is_suspended",
    "is_st",
)
_PRICE_COLUMNS = ("open", "high", "low", "close")
_GUARD_SESSIONS = 120
_GUARD_PREFIX = 90
_GUARD_TOLERANCE = 1e-9


def _sample() -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    days = (date(2024, 1, 2) + timedelta(days=i) for i in range(_GUARD_SESSIONS * 2))
    sessions = [day for day in days if day.weekday() < 5][:_GUARD_SESSIONS]
    bars = []
    values = []
    reports = []
    for asset in range(3):
        code = f"00000{asset + 1}.SZ"
        for index, day in enumerate(sessions):
            adjusted = (
                12.0 + 4 * asset + index * (0.04 - 0.02 * asset) + (index % 7) * 0.12
            )
            if _GUARD_PREFIX <= index < 105:
                adjusted *= 0.45
            elif index >= 105:
                adjusted *= 1.55 + 0.15 * asset
            factor = 1.5 if index >= 35 else 1.0
            price = adjusted / factor
            amount = (15.0 + index % 9 + asset) * 100_000
            if index >= _GUARD_PREFIX:
                amount *= 1.7
            turnover = 1 + (index % 5) / 4
            if index >= _GUARD_PREFIX:
                turnover += 0.37
            bars.append(
                (
                    code,
                    day,
                    price,
                    price * 1.01,
                    price * 0.98,
                    price,
                    price * 0.995,
                    factor,
                    amount / price,
                    amount,
                    turnover,
                    10e8 + index * 10e6,
                    8e8 + index * 5e6,
                    price * 1.1,
                    price * 0.9,
                    index % (23 + asset) == 10,
                    False,
                )
            )
            values.append(
                (
                    code,
                    day,
                    None if index == _GUARD_PREFIX - 1 else 12.0 + asset + index / 100,
                )
            )
        for report_day, period, profit in (
            (sessions[5], date(2022, 12, 31), 1e7 + asset * 1e6),
            (sessions[30], date(2023, 12, 31), 1.3e7 + asset * 2e6),
            (sessions[100], date(2023, 12, 31), 2e7 + asset * 2e6),
        ):
            reports.append(
                (
                    code,
                    report_day,
                    period,
                    report_day - timedelta(days=1),
                    profit,
                    profit,
                    None,
                    8e7 + asset * 1e6,
                    9e7 + asset * 2e6,
                    8.0 + asset * 1.5,
                    0.12 + asset * 0.03,
                    1.1 + asset * 0.1,
                    12.0 + asset * 2.0,
                    15.0 + asset * 3.0,
                    25.0 + asset * 4.0,
                )
            )
    return (
        pl.DataFrame(
            bars,
            schema=dict(
                zip(
                    _MARKET_COLUMNS,
                    (
                        pl.String,
                        pl.Date,
                        *(pl.Float64 for _ in range(13)),
                        pl.Boolean,
                        pl.Boolean,
                    ),
                    strict=True,
                )
            ),
            orient="row",
        ),
        pl.DataFrame(
            reports,
            schema={
                "ts_code": pl.String,
                "effective_date": pl.Date,
                "report_period": pl.Date,
                "ann_date": pl.Date,
                **dict.fromkeys(_FINANCIAL_COLUMNS, pl.Float64),
            },
            orient="row",
        ),
        pl.DataFrame(
            values,
            schema={"ts_code": pl.String, "trade_date": pl.Date, "pe_ttm": pl.Float64},
            orient="row",
        ),
    )


def _prepare(
    daily: pl.DataFrame,
    fundamental: bool,
    financial: pl.DataFrame | None,
    valuation: pl.DataFrame | None,
) -> pl.DataFrame:
    market = daily.select(
        column for column in _MARKET_COLUMNS if column in daily.columns
    )
    active = market.filter(~pl.col("is_suspended")).sort(KEY_COLUMNS)
    active = active.with_columns(
        pl.when(
            (pl.col(price) * pl.col("adj_factor")).is_finite()
            & (pl.col(price) > 0)
            & (pl.col("adj_factor") > 0)
        )
        .then(pl.col(price) * pl.col("adj_factor"))
        .alias(f"adj_{price}")
        for price in _PRICE_COLUMNS
        if price in active.columns
    )
    if fundamental:
        if financial is not None:
            meta_cols = (
                "effective_date",
                "report_period",
                "ann_date",
                "revision_seq",
                "equity_begin_is_derived",
                "is_statutory_fallback",
                "report_type",
            )
            wanted_fin = [
                col
                for col in (
                    "ts_code",
                    "effective_date",
                    "report_period",
                    "ann_date",
                    "revision_seq",
                    "equity_begin_is_derived",
                    *_FINANCIAL_COLUMNS,
                )
                if col in financial.columns
            ]
            narrow_fin = financial.select(wanted_fin)
            active = join_financial_asof(active, narrow_fin).sort(KEY_COLUMNS)
            drop_meta = [col for col in meta_cols if col in active.columns]
            if drop_meta:
                active = active.drop(drop_meta)
            missing_cols = [
                name for name in _FINANCIAL_COLUMNS if name not in active.columns
            ]
            if missing_cols:
                active = active.with_columns(
                    pl.lit(None, dtype=pl.Float64).alias(name)
                    for name in missing_cols
                )
        else:
            active = active.with_columns(
                pl.lit(None, dtype=pl.Float64).alias(name)
                for name in _FINANCIAL_COLUMNS
            )
        if valuation is not None:
            active = active.join(
                valuation.select(*KEY_COLUMNS, "pe_ttm"),
                on=KEY_COLUMNS,
                how="left",
                validate="1:1",
                maintain_order="left",
            )
        else:
            active = active.with_columns(pl.lit(None, dtype=pl.Float64).alias("pe_ttm"))
    return active


def _calculate(
    daily: pl.DataFrame,
    factors: tuple[BaseFactor, ...],
    financial: pl.DataFrame | None,
    valuation: pl.DataFrame | None,
    *,
    include_med_amount_20d: bool = False,
    include_one_word_limit_up: bool = False,
) -> pl.DataFrame:
    if not factors and not include_med_amount_20d and not include_one_word_limit_up:
        return daily
    fundamental = any(factor.meta.requires_fundamental for factor in factors)
    active = _prepare(daily, fundamental, financial, valuation)
    expressions = [factor.raw_expression() for factor in factors]
    if include_med_amount_20d:
        expressions.append(
            pl.when(pl.col("amount").is_finite() & (pl.col("amount") > 0))
            .then(pl.col("amount"))
            .rolling_median(20)
            .over("ts_code")
            .cast(pl.Float64)
            .alias("med_amount_20d")
        )
    if include_one_word_limit_up:
        expressions.append(
            (
                pl.col("up_limit").is_finite()
                & (pl.col("up_limit") > 0)
                & pl.col("close").is_finite()
                & pl.col("open").is_finite()
                & pl.col("low").is_finite()
                & (pl.col("close") >= pl.col("up_limit") - 1e-4)
                & (pl.col("open") >= pl.col("up_limit") - 1e-4)
                & (pl.col("low") >= pl.col("up_limit") - 1e-4)
            )
            .fill_null(False)
            .alias("is_one_word_limit_up")
        )
    raw = active.select(*KEY_COLUMNS, *expressions)
    joined = daily.join(
        raw, on=KEY_COLUMNS, how="left", validate="1:1", maintain_order="left"
    )
    if include_one_word_limit_up:
        joined = joined.with_columns(
            pl.col("is_one_word_limit_up").fill_null(False)
        )
    return joined


def _assert_causal(factor: BaseFactor) -> None:
    daily, financial, valuation = _sample()
    cutoff = daily["trade_date"].unique().sort()[_GUARD_PREFIX - 1]
    assert cutoff is not None
    prefix = pl.col("trade_date") <= cutoff
    column = factor.meta.raw_column
    try:
        full = (
            _calculate(daily, (factor,), financial, valuation)
            .filter(prefix)
            .sort(KEY_COLUMNS)
        )
        short = _calculate(
            daily.filter(prefix),
            (factor,),
            financial.filter(pl.col("effective_date") <= cutoff),
            valuation.filter(prefix),
        ).sort(KEY_COLUMNS)
    except (TypeError, ValueError, pl.exceptions.PolarsError) as error:
        raise PluginValidationError(
            f"{factor.meta.id} failed the 120/90 session sample: {error}"
        ) from error

    comparable = pl.DataFrame(
        {"full": full[column], "short": short[column]}
    ).with_columns(
        pl.when(pl.col(name).is_finite()).then(pl.col(name)).alias(name)
        for name in ("full", "short")
    )
    if (comparable["full"].is_null() != comparable["short"].is_null()).any():
        raise PluginValidationError(
            f"{factor.meta.id} changed historical validity after truncation"
        )
    maximum = comparable.select((pl.col("full") - pl.col("short")).abs().max()).item()
    if maximum is None:
        raise PluginValidationError(
            f"{factor.meta.id} produced no finite values in the first 90 sessions"
        )
    if maximum > _GUARD_TOLERANCE:
        raise PluginValidationError(
            f"{factor.meta.id} changed historical values by {maximum:.3g}"
        )


class FactorRegistry:
    """Expose built-ins and register local plugins only after time-axis validation."""

    def __init__(self) -> None:
        self._factors = {factor.meta.id: factor for factor in builtins()}
        self._builtin_ids = frozenset(self._factors)

    def builtin_window(self, ids: list[str]) -> int | None:
        if not ids or not self._builtin_ids.issuperset(ids):
            return None
        return max(self.metadata(key).lookback_days for key in ids)

    def metadata(self, factor_id: str) -> FactorMeta:
        return self._factors[factor_id].meta

    def all_metadata(self) -> tuple[FactorMeta, ...]:
        return tuple(factor.meta for factor in self._factors.values())

    def load_plugin(
        self, path: Path, *, expected_sha256: str | None = None
    ) -> FactorMeta:
        factor = read_plugin(path, expected_sha256=expected_sha256)
        if factor.meta.id in self._factors:
            raise PluginValidationError(f"Factor already registered: {factor.meta.id}")
        _assert_causal(factor)
        self._factors[factor.meta.id] = factor
        return factor.meta

    def compute(
        self,
        daily: pl.DataFrame,
        factor_ids: Iterable[str],
        *,
        financial: pl.DataFrame | None = None,
        valuation: pl.DataFrame | None = None,
        include_med_amount_20d: bool = False,
        include_one_word_limit_up: bool = False,
    ) -> pl.DataFrame:
        """Compute requested factors on traded rows and restore suspension rows."""
        factors = tuple(
            self._factors[factor_id] for factor_id in dict.fromkeys(factor_ids)
        )
        return _calculate(
            daily,
            factors,
            financial,
            valuation,
            include_med_amount_20d=include_med_amount_20d,
            include_one_word_limit_up=include_one_word_limit_up,
        )


def resolve_pit_industry(
    daily: pl.DataFrame,
    stocks: pl.DataFrame,
    industry_history: pl.DataFrame | None,
) -> pl.DataFrame:
    """Resolve strictly-causal industry_l1 per (ts_code, trade_date).

    Uses industry_history rows with effective_start <= trade_date and falls
    back to stock_basic.industry_l1 when history is empty or missing for a stock.
    """
    keys = daily.select("ts_code", "trade_date").unique()
    if keys.is_empty():
        return keys.with_columns(pl.lit(None, dtype=pl.String).alias("industry_l1"))
    static_col = (
        stocks.select("ts_code", pl.col("industry_l1").cast(pl.String).alias("_static"))
        if not stocks.is_empty() and "industry_l1" in stocks.columns
        else pl.DataFrame(schema={"ts_code": pl.String, "_static": pl.String})
    )
    resolved = keys.join(static_col, on="ts_code", how="left", validate="m:1")
    if (
        industry_history is None
        or industry_history.is_empty()
        or not {"ts_code", "effective_start", "industry_name"}.issubset(
            industry_history.columns
        )
    ):
        return resolved.select(
            "ts_code", "trade_date", pl.col("_static").alias("industry_l1")
        )
    sort_cols = ["ts_code", "effective_start"]
    if "snapshot_version" in industry_history.columns:
        sort_cols.append("snapshot_version")
    valid_hist = (
        industry_history.filter(
            pl.col("effective_start").is_not_null()
            & pl.col("industry_name").is_not_null()
            & (pl.col("industry_name").cast(pl.String) != "")
        )
        .sort(sort_cols)
        .select(
            "ts_code",
            pl.col("effective_start").cast(pl.Date),
            pl.col("industry_name").cast(pl.String).alias("_pit"),
        )
    )
    if valid_hist.is_empty():
        return resolved.select(
            "ts_code", "trade_date", pl.col("_static").alias("industry_l1")
        )
    # Keep the latest snapshot per (ts_code, effective_start) before join_asof.
    valid_hist = valid_hist.unique(
        subset=["ts_code", "effective_start"], keep="last"
    ).sort(["effective_start", "ts_code"])
    joined = resolved.sort(["trade_date", "ts_code"]).join_asof(
        valid_hist,
        left_on="trade_date",
        right_on="effective_start",
        by="ts_code",
        strategy="backward",
        check_sortedness=False,
    )
    return joined.select(
        "ts_code",
        "trade_date",
        pl.coalesce(pl.col("_pit"), pl.col("_static")).alias("industry_l1"),
    )


def compute_industry_amt_share_pct(
    daily: pl.DataFrame, stocks: pl.DataFrame
) -> pl.DataFrame:
    """Compute strictly-causal 5d per-stock industry turnover-share percentile."""
    empty_schema = {
        "industry_l1": pl.String,
        "trade_date": pl.Date,
        "industry_amt_share_pct": pl.Float64,
    }
    has_daily_ind = "industry_l1" in daily.columns
    if (
        daily.is_empty()
        or "amount" not in daily.columns
        or (
            not has_daily_ind
            and (stocks.is_empty() or "industry_l1" not in stocks.columns)
        )
    ):
        return pl.DataFrame(schema=empty_schema)

    active_filter = (
        (~pl.col("is_suspended").fill_null(True))
        & pl.col("amount").is_finite()
        & (pl.col("amount") > 0)
    )
    if "is_st" in daily.columns:
        active_filter = active_filter & (~pl.col("is_st").fill_null(True))

    select_cols = ["ts_code", "trade_date", pl.col("amount").cast(pl.Float64)]
    if has_daily_ind:
        select_cols.append(pl.col("industry_l1").cast(pl.String))
    active = daily.filter(active_filter).select(*select_cols)
    if active.is_empty():
        return pl.DataFrame(schema=empty_schema)

    mkt_amt = active.group_by("trade_date").agg(
        pl.col("amount").sum().alias("_mkt_amt")
    )
    labeled = (
        active
        if has_daily_ind
        else active.join(
            stocks.select("ts_code", pl.col("industry_l1").cast(pl.String)),
            on="ts_code",
            how="left",
            validate="m:1",
        )
    )
    ind = (
        labeled.filter(
            pl.col("industry_l1").is_not_null() & (pl.col("industry_l1") != "")
        )
        .group_by(["industry_l1", "trade_date"])
        .agg(
            pl.len().alias("_ind_n"),
            pl.col("amount").sum().alias("_ind_amt"),
        )
        .join(mkt_amt, on="trade_date", how="left", validate="m:1")
        .sort(["industry_l1", "trade_date"])
        .with_columns(
            # Normalize by constituent count to remove large-industry headcount bias.
            _share=(pl.col("_ind_amt") / pl.col("_ind_n"))
            / (pl.col("_mkt_amt") + 1e-12),
        )
        .with_columns(
            _share5=pl.col("_share").rolling_mean(5).over("industry_l1"),
        )
        .filter(pl.col("_share5").is_finite())
    )
    if ind.is_empty():
        return pl.DataFrame(schema=empty_schema)

    return (
        ind.with_columns(
            _has_large=(pl.col("_ind_n") >= 15).any().over("trade_date")
        )
        .filter(
            pl.when(pl.col("_has_large"))
            .then(pl.col("_ind_n") >= 15)
            .otherwise(pl.col("_ind_n") >= 1)
        )
        .with_columns(
            industry_amt_share_pct=(
                pl.col("_share5").rank("average").over("trade_date")
                / pl.len().over("trade_date")
            ).cast(pl.Float64)
        )
        .select("industry_l1", "trade_date", "industry_amt_share_pct")
    )
