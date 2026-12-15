"""Field-level market-cap reconciliation within a single yearly publication."""

from datetime import date

import polars as pl

from quant_engine.data.store import SnapshotReader

_KEYS = ["ts_code", "trade_date"]
_FIELDS = ("total", "circ")


def valid_cap(col: pl.Expr) -> pl.Expr:
    return (col.is_finite() & (col > 0)).fill_null(False)


def _resolve_field(field: str, supplied: str) -> list[pl.Expr]:
    """Protect direct or unclassified observations from a weaker estimate."""
    name, source = f"{field}_mv", f"{field}_source"
    fresh = pl.col(name)
    old = pl.col(f"_old_{name}")
    origin = pl.col(source).fill_null("UNKNOWN")
    estimate = pl.col("_estimate") if field == "total" else pl.lit(None, pl.Float64)

    # Older engines copied prices AND caps into suspension placeholders.
    # Only retain a suspended cap with a recorded same-day direct origin.
    active = ~pl.col("is_suspended")
    eligible_old = valid_cap(old) & (active | (origin == "NATIVE"))
    eligible_new = valid_cap(fresh) & (active | (supplied == "NATIVE"))

    # Local Parquet imports can contain previously computed values. Do not
    # present them as native data or overwrite a known direct observation.
    prefer_old = eligible_old & (
        (~eligible_new & ((origin != "DERIVED_PE_TTM") | estimate.is_null()))
        | ((supplied == "UNKNOWN") & (origin == "NATIVE"))
    )
    value = (
        pl.when(prefer_old).then(old).when(eligible_new).then(fresh).otherwise(estimate)
    )
    kind = (
        pl.when(prefer_old)
        .then(origin)
        .when(eligible_new)
        .then(pl.lit(supplied))
        .when(estimate.is_not_null())
        .then(pl.lit("DERIVED_PE_TTM"))
    )
    return [
        value.alias(name),
        kind.alias(source),
        pl.when(prefer_old)
        .then(pl.lit("RETAINED"))
        .otherwise(kind)
        .alias(f"_{field}_mode"),
    ]


def _consistent_pair(frame: pl.DataFrame) -> pl.DataFrame:
    """Check after merging: even two individually valid inputs can conflict."""
    conflict = (pl.col("circ_mv") > pl.col("total_mv")).fill_null(False)
    if not frame.select(conflict.any()).item():
        return frame

    def priority(field: str) -> pl.Expr:
        # Direct > unclassified > estimate. Prefer a correction to a retained
        # value at equal confidence, and the total if both origins tie.
        source = pl.col(f"{field}_source")
        rank = (
            pl.when(source == "NATIVE")
            .then(2)
            .when(source == "DERIVED_PE_TTM")
            .then(0)
            .otherwise(1)
        )
        return rank * 2 + (pl.col(f"_{field}_mode") != "RETAINED").cast(pl.Int8)

    keep_total = priority("total") >= priority("circ")
    return frame.with_columns(
        pl.when(~(conflict & drop)).then(pl.col(column)).alias(column)
        for field, drop in (("total", ~keep_total), ("circ", keep_total))
        for column in (f"{field}_mv", f"{field}_source", f"_{field}_mode")
    )


def reconcile_caps(
    read: SnapshotReader,
    year: int,
    old: pl.DataFrame,
    new: pl.DataFrame,
    supplied: str,
) -> tuple[pl.DataFrame, pl.DataFrame | None, set[str]]:
    """Resolve new bars, optional replacement sources and per-write modes."""
    start, end = new["trade_date"].min(), new["trade_date"].max()
    previous = old.filter(
        pl.col("trade_date").is_between(start, end)
        & (valid_cap(pl.col("total_mv")) | valid_cap(pl.col("circ_mv")))
    ).select(
        *_KEYS,
        "close",
        "is_suspended",
        pl.col("total_mv").alias("_old_total_mv"),
        pl.col("circ_mv").alias("_old_circ_mv"),
    )
    if previous.is_empty() and all(
        new[col].null_count() == new.height
        for col in ("total_mv", "circ_mv", "_estimate")
    ):
        # A new date without caps needs no reads or rewrites of the sidecar.
        return new.drop("_estimate"), None, set()

    # Exact unadjusted close and suspension state are part of compatibility,
    # not the primary key. A price correction must invalidate the old value.
    origins = read.scan(
        "market_cap_sources", start=date(year, 1, 1), end=date(year, 12, 31)
    )
    affected = origins.filter(pl.col("trade_date").is_between(start, end)).collect()
    joined = new.join(
        previous, on=[*_KEYS, "close", "is_suspended"], how="left", validate="1:1"
    ).join(affected, on=_KEYS, how="left", validate="1:1")
    resolved = joined.with_columns(
        *_resolve_field("total", supplied), *_resolve_field("circ", supplied)
    )
    resolved = _consistent_pair(resolved)
    # No rewritten sidecar for unchanged sources (the common overlap case).
    markers = resolved.select(affected.columns)
    changed = not markers.equals(joined.select(affected.columns))
    if changed:
        sources = origins.collect()
        if not sources.is_empty():
            markers = pl.concat([sources, markers]).unique(subset=_KEYS, keep="last")
        markers = markers.filter(
            pl.col("total_source").is_not_null() | pl.col("circ_source").is_not_null()
        )
    modes = {
        mode
        for field in _FIELDS
        for mode in resolved[f"_{field}_mode"].unique().drop_nulls().to_list()
    }
    bars = resolved.select(new.columns).drop("_estimate")
    return bars, markers if changed else None, modes


def write_mode(modes: set[str]) -> str | None:
    """Classify what this write produced, not all data in the workspace."""
    if not modes:
        return None
    if len(modes) == 1:
        return next(iter(modes))
    return "MIXED"
