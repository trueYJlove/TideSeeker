"""Historical PIT industry attribution, interval merge, and coverage diagnostics."""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from hashlib import sha256
from typing import Literal

import polars as pl

from quant_engine.data.ashare_rules import is_a_share_code, normalize_code
from quant_engine.data.base import Row, Value, as_date

MISSING_DELISTING = (
    "Missing daily delisting-period flags. Cannot fully exclude delisting-period "
    "stocks. Exploratory only, not eligible for formal acceptance."
)


def _mark_base_universe(bars: pl.DataFrame) -> pl.DataFrame:
    """Compute causal 21-session investable base flag for industry diagnostics."""
    valid = (
        ~pl.col("is_suspended")
        & pl.all_horizontal(
            pl.col(k).is_finite() & (pl.col(k) > 0)
            for k in ("open", "high", "low", "close", "adj_factor", "amount", "volume")
        )
        & (pl.col("low") <= pl.min_horizontal("open", "close"))
        & (pl.col("high") >= pl.max_horizontal("open", "close"))
    ).fill_null(False)
    complete21 = (
        (pl.col("sid") - pl.col("sid").shift(20).over("ts_code") == 20)
        & (valid.cast(pl.Int32).rolling_sum(21).over("ts_code") == 21)
    ).fill_null(False)
    return (
        bars.sort(["ts_code", "sid"])
        .with_columns(
            base=(
                complete21
                & (pl.col("sid") - pl.col("listed") >= 119)
                & ~pl.col("is_st")
                & ~pl.col("is_delisting")
                & (
                    pl.col("delist_date").is_null()
                    | (pl.col("trade_date") < pl.col("delist_date"))
                )
            ).fill_null(False)
        )
    )

CSRC_CLASSIFICATION = "证监会行业分类"
MIN_COVERAGE_RATIO = 0.90
MIN_SCORABLE_INDUSTRIES = 10
MIN_INDUSTRY_MEMBERS = 10
INDUSTRY_PERSISTENCE_WARMUP_DAYS = 3
MARKET_WARMUP_DAYS = 60
FALLBACK_CONTROL = "pullback_no_industry_v1"

_CSRC_CODE_PATTERN = re.compile(r"^([A-Z]\d{2})(.*)$")
_UTC_ISO_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")

INDUSTRY_HISTORY_SCHEMA = pl.Schema(
    {
        "ts_code": pl.String,
        "classification": pl.String,
        "industry_code": pl.String,
        "industry_name": pl.String,
        "source": pl.String,
        "known_at": pl.String,
        "evidence_date": pl.Date,
        "effective_start": pl.Date,
        "effective_end": pl.Date,
        "snapshot_version": pl.String,
    }
)
INDUSTRY_HISTORY_SORT = (
    "ts_code",
    "classification",
    "effective_start",
    "snapshot_version",
)

INDUSTRY_SNAPSHOT_SCHEMA = pl.Schema(
    {
        "snapshot_version": pl.String,
        "source": pl.String,
        "classification": pl.String,
        "evidence_date": pl.Date,
        "effective_start": pl.Date,
        "known_at": pl.String,
        "row_count": pl.Int64,
        "non_empty_count": pl.Int64,
        "duplicate_count": pl.Int64,
    }
)
INDUSTRY_SNAPSHOT_SORT = ("classification", "effective_start", "snapshot_version")

C = pl.col


class IndustryHistoryUnavailableError(ValueError):
    """Raised when a formal industry-filtered run lacks sufficient PIT coverage."""

    def __init__(
        self,
        message: str,
        *,
        reason: str,
        usable_intervals: tuple["UsableInterval", ...] = (),
        fallback_control: str = FALLBACK_CONTROL,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.usable_intervals = usable_intervals
        self.fallback_control = fallback_control


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _known_date(known_at: str) -> date:
    if not isinstance(known_at, str) or not known_at.strip():
        raise ValueError("known_at must be a non-empty UTC ISO-8601 timestamp")
    text = known_at.strip()
    if not _UTC_ISO_PATTERN.fullmatch(text):
        if not text.endswith("+00:00"):
            raise ValueError(f"known_at must be UTC ISO-8601 timestamp: {known_at!r}")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"Invalid known_at timestamp: {known_at!r}") from error
    if parsed.tzinfo is None:
        raise ValueError(f"known_at must include UTC timezone: {known_at!r}")
    return parsed.astimezone(UTC).date()


def parse_industry_label(
    raw: Value, classification: str
) -> tuple[str | None, str | None]:
    """Normalize an industry label into (code, name); empty -> (None, None)."""
    if raw is None:
        return None, None
    trimmed = str(raw).strip()
    if not trimmed:
        return None, None
    if classification in {CSRC_CLASSIFICATION, "CSRC"}:
        match = _CSRC_CODE_PATTERN.match(trimmed)
        if match:
            code, name = match.group(1), match.group(2).strip()
            return code, name or code
    return trimmed, trimmed


def empty_industry_history() -> pl.DataFrame:
    return pl.DataFrame(schema=INDUSTRY_HISTORY_SCHEMA)


def empty_industry_snapshots() -> pl.DataFrame:
    return pl.DataFrame(schema=INDUSTRY_SNAPSHOT_SCHEMA)


def build_baostock_industry_snapshot(
    raw_rows: Sequence[Row],
    *,
    known_at: str | None = None,
    capture_date: date | None = None,
) -> tuple[list[Row], list[Row]]:
    """Convert raw BaoStock query_stock_industry rows into versioned PIT snapshots."""
    recorded_at = known_at or utc_now_iso()
    fallback_date = capture_date or _known_date(recorded_at)
    grouped: dict[
        tuple[str, date, date | None], list[tuple[str, str | None, str | None]]
    ] = defaultdict(list)
    for row in raw_rows:
        raw_code = row.get("code")
        if raw_code is None:
            continue
        code_text = str(raw_code).strip()
        if not code_text or not is_a_share_code(code_text):
            continue
        ts_code = normalize_code(code_text)
        raw_cls = row.get("industryClassification")
        classification = str(raw_cls).strip() if raw_cls is not None else ""
        if not classification:
            classification = CSRC_CLASSIFICATION
        evidence_date = as_date(row.get("updateDate"))
        effective_start = evidence_date if evidence_date is not None else fallback_date
        if evidence_date is None and effective_start < _known_date(recorded_at):
            raise ValueError(
                "Undated industry snapshot cannot be backfilled before known_at date"
            )
        ind_code, ind_name = parse_industry_label(row.get("industry"), classification)
        grouped[(classification, effective_start, evidence_date)].append(
            (ts_code, ind_code, ind_name)
        )

    history_rows: list[Row] = []
    snapshot_rows: list[Row] = []
    for (classification, effective_start, evidence_date), items in sorted(
        grouped.items()
    ):
        by_code: dict[str, list[tuple[str | None, str | None]]] = defaultdict(list)
        duplicate_count = 0
        for ts_code, ind_code, ind_name in items:
            bucket = by_code[ts_code]
            existing_codes = {pair[0] for pair in bucket}
            if ind_code in existing_codes:
                continue
            if bucket:
                duplicate_count += 1
            bucket.append((ind_code, ind_name))

        canonical_lines = [
            f"{ts_code}|{ind_code or ''}|{ind_name or ''}"
            for ts_code in sorted(by_code)
            for ind_code, ind_name in sorted(
                by_code[ts_code], key=lambda pair: (pair[0] or "", pair[1] or "")
            )
        ]
        digest = sha256("\n".join(canonical_lines).encode("utf-8")).hexdigest()[:12]
        base_version = f"baostock:{effective_start.isoformat()}:{digest}"

        group_rows: list[Row] = []
        non_empty = 0
        for ts_code in sorted(by_code):
            entries = sorted(
                by_code[ts_code], key=lambda pair: (pair[0] or "", pair[1] or "")
            )
            for idx, (ind_code, ind_name) in enumerate(entries):
                version = base_version if idx == 0 else f"{base_version}#dup{idx}"
                if ind_code is not None:
                    non_empty += 1
                group_rows.append(
                    {
                        "ts_code": ts_code,
                        "classification": classification,
                        "industry_code": ind_code,
                        "industry_name": ind_name,
                        "source": "baostock",
                        "known_at": recorded_at,
                        "evidence_date": (
                            evidence_date.isoformat()
                            if evidence_date is not None
                            else None
                        ),
                        "effective_start": effective_start.isoformat(),
                        "effective_end": None,
                        "snapshot_version": version,
                    }
                )
        history_rows.extend(group_rows)
        snapshot_rows.append(
            {
                "snapshot_version": base_version,
                "source": "baostock",
                "classification": classification,
                "evidence_date": (
                    evidence_date.isoformat() if evidence_date is not None else None
                ),
                "effective_start": effective_start.isoformat(),
                "known_at": recorded_at,
                "row_count": len(group_rows),
                "non_empty_count": non_empty,
                "duplicate_count": duplicate_count,
            }
        )
    return history_rows, snapshot_rows


def validate_industry_frame(frame: pl.DataFrame) -> pl.DataFrame:
    """Validate schema, interval bounds, timestamp format, and anti-backfill rules."""
    if dict(frame.schema) != dict(INDUSTRY_HISTORY_SCHEMA):
        raise ValueError("Unexpected schema for industry_history")
    if frame.is_empty():
        return frame
    required_cols = (
        "ts_code",
        "classification",
        "source",
        "known_at",
        "effective_start",
        "snapshot_version",
    )
    for col_name in required_cols:
        if frame[col_name].null_count():
            raise ValueError(
                f"Null value in required industry_history column {col_name}"
            )
    for col_name in ("ts_code", "classification", "source", "snapshot_version"):
        if (frame[col_name].str.strip_chars() == "").any():
            raise ValueError(
                f"Blank value in required industry_history column {col_name}"
            )

    invalid_end = frame.filter(
        C("effective_end").is_not_null() & (C("effective_end") <= C("effective_start"))
    )
    if not invalid_end.is_empty():
        raise ValueError("industry_history requires effective_end > effective_start")

    before_evidence = frame.filter(
        C("evidence_date").is_not_null() & (C("effective_start") < C("evidence_date"))
    )
    if not before_evidence.is_empty():
        raise ValueError("industry_history effective_start precedes evidence_date")

    known_dates: dict[str, date] = {}
    for raw_known in frame["known_at"].unique().to_list():
        known_dates[raw_known] = _known_date(raw_known)

    undated = frame.filter(C("evidence_date").is_null()).select(
        "ts_code", "known_at", "effective_start"
    )
    for ts_code, known_at, effective_start in undated.iter_rows():
        if effective_start < known_dates[known_at]:
            raise ValueError(
                f"Undated industry attribution for {ts_code} cannot be backfilled "
                f"to {effective_start} before known_at {known_at}"
            )
    return frame


def merge_industry_snapshots(
    existing: pl.DataFrame, incoming: pl.DataFrame
) -> pl.DataFrame:
    """Merge snapshot receipts immutably by (classification, start, version)."""
    if dict(existing.schema) != dict(INDUSTRY_SNAPSHOT_SCHEMA):
        raise ValueError("Unexpected schema for industry_snapshots")
    if dict(incoming.schema) != dict(INDUSTRY_SNAPSHOT_SCHEMA):
        raise ValueError("Unexpected schema for industry_snapshots")
    if existing.is_empty():
        base = incoming
    elif incoming.is_empty():
        base = existing
    else:
        base = pl.concat([existing, incoming])
    if base.is_empty():
        return empty_industry_snapshots()
    return (
        base.with_row_index("_order")
        .sort(
            [
                "classification",
                "effective_start",
                "snapshot_version",
                "known_at",
                "_order",
            ]
        )
        .unique(
            subset=["classification", "effective_start", "snapshot_version"],
            keep="first",
        )
        .drop("_order")
        .sort(list(INDUSTRY_SNAPSHOT_SORT))
    )


def _merge_snapshot_group(
    existing_rows: list[dict[str, object]],
    incoming_rows: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Merge immutable snapshot observations for one (ts_code, classification)."""
    by_start: dict[date, list[dict[str, object]]] = defaultdict(list)
    existing_ids: set[int] = set()
    incoming_starts: set[date] = set()

    for row in existing_rows:
        start = row["effective_start"]
        assert isinstance(start, date)
        bucket = by_start[start]
        code = row["industry_code"]
        if any(item["industry_code"] == code for item in bucket):
            continue
        item = dict(row)
        existing_ids.add(id(item))
        bucket.append(item)

    for row in incoming_rows:
        start = row["effective_start"]
        assert isinstance(start, date)
        incoming_starts.add(start)
        bucket = by_start[start]
        code = row["industry_code"]
        if any(item["industry_code"] == code for item in bucket):
            continue
        bucket.append(dict(row))

    starts = sorted(by_start)
    for idx, start in enumerate(starts[:-1]):
        current_group = by_start[start]
        current_conflict = len(current_group) > 1
        for item in current_group:
            is_existing = id(item) in existing_ids
            end = item["effective_end"]
            assert end is None or isinstance(end, date)
            for next_start in starts[idx + 1 :]:
                if end is not None and end <= next_start:
                    break
                # Never alter an existing row's overlap with another existing row;
                # only cap against new snapshot boundaries (or incoming rows).
                if is_existing and next_start not in incoming_starts:
                    continue
                next_group = by_start[next_start]
                next_conflict = len(next_group) > 1
                same_single = (
                    not current_conflict
                    and not next_conflict
                    and item["industry_code"] == next_group[0]["industry_code"]
                    and item["industry_name"] == next_group[0]["industry_name"]
                )
                if not same_single:
                    item["effective_end"] = next_start
                    end = next_start
                    break

    coalesced: list[dict[str, object]] = []
    for start in starts:
        group = sorted(
            by_start[start],
            key=lambda r: (
                str(r["industry_code"] or ""),
                str(r["snapshot_version"]),
            ),
        )
        if len(group) > 1 or not coalesced:
            coalesced.extend(group)
            continue
        prev = coalesced[-1]
        prev_start = prev["effective_start"]
        assert isinstance(prev_start, date)
        prev_conflict = len(by_start[prev_start]) > 1
        prev_end = prev["effective_end"]
        assert prev_end is None or isinstance(prev_end, date)
        curr = group[0]
        if (
            not prev_conflict
            and prev["industry_code"] == curr["industry_code"]
            and prev["industry_name"] == curr["industry_name"]
            and (prev_end is None or prev_end == start)
        ):
            prev["effective_end"] = curr["effective_end"]
        else:
            coalesced.append(curr)
    return coalesced


def merge_industry_history(
    existing: pl.DataFrame,
    incoming: pl.DataFrame,
    *,
    mode: Literal["snapshot", "intervals"] = "snapshot",
) -> pl.DataFrame:
    """Merge historical industry rows without rewriting immutable past observations."""
    validate_industry_frame(existing)
    validate_industry_frame(incoming)
    if mode not in ("snapshot", "intervals"):
        raise ValueError(f"Unsupported industry merge mode: {mode!r}")

    if mode == "intervals":
        if existing.is_empty():
            combined = incoming
        elif incoming.is_empty():
            combined = existing
        else:
            combined = pl.concat([existing, incoming])
        if combined.is_empty():
            return empty_industry_history()
        return (
            combined.with_row_index("_origin")
            .sort(
                [
                    "ts_code",
                    "classification",
                    "effective_start",
                    "effective_end",
                    "industry_code",
                    "known_at",
                    "_origin",
                ]
            )
            .unique(
                subset=[
                    "ts_code",
                    "classification",
                    "effective_start",
                    "effective_end",
                    "industry_code",
                ],
                keep="first",
            )
            .drop("_origin")
            .sort(list(INDUSTRY_HISTORY_SORT))
        )

    if incoming.is_empty():
        return (
            existing.sort(list(INDUSTRY_HISTORY_SORT))
            if not existing.is_empty()
            else empty_industry_history()
        )
    existing_grouped: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    if not existing.is_empty():
        for row in existing.iter_rows(named=True):
            existing_grouped[(str(row["ts_code"]), str(row["classification"]))].append(
                row
            )
    incoming_grouped: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for row in incoming.iter_rows(named=True):
        incoming_grouped[(str(row["ts_code"]), str(row["classification"]))].append(row)
    all_keys = sorted(set(existing_grouped) | set(incoming_grouped))
    merged: list[dict[str, object]] = []
    for key in all_keys:
        if key not in incoming_grouped:
            merged.extend(existing_grouped[key])
        else:
            merged.extend(
                _merge_snapshot_group(
                    existing_grouped.get(key, []), incoming_grouped[key]
                )
            )
    if not merged:
        return empty_industry_history()
    return pl.DataFrame(merged, schema=INDUSTRY_HISTORY_SCHEMA).sort(
        list(INDUSTRY_HISTORY_SORT)
    )


def _select_classification(
    history: pl.DataFrame, classification: str | None
) -> str | None:
    if history.is_empty():
        return classification
    available = sorted(history["classification"].unique().to_list())
    if classification is not None:
        return classification
    if len(available) == 1:
        return str(available[0])
    raise ValueError(
        "Multiple industry classifications exist; specify classification explicitly: "
        + ", ".join(available)
    )


def _build_atomic_intervals(
    scoped: pl.DataFrame,
) -> pl.DataFrame:
    """Resolve overlapping intervals into disjoint atomic [start, end) spans."""
    atomic_schema = pl.Schema(
        {
            "ts_code": pl.String,
            "effective_start": pl.Date,
            "effective_end": pl.Date,
            "industry_code": pl.String,
            "industry_name": pl.String,
            "has_history": pl.Boolean,
            "is_conflict": pl.Boolean,
        }
    )
    if scoped.is_empty():
        return pl.DataFrame(schema=atomic_schema)

    ordered = scoped.sort(
        ["ts_code", "effective_start", "effective_end", "snapshot_version"]
    )
    flagged = ordered.with_columns(
        _prev_end=C("effective_end").shift(1).over("ts_code"),
        _prev_start=C("effective_start").shift(1).over("ts_code"),
    ).with_columns(
        _overlap=(
            C("_prev_start").is_not_null()
            & (
                (C("effective_start") == C("_prev_start"))
                | C("_prev_end").is_null()
                | (C("effective_start") < C("_prev_end"))
            )
        )
    )
    conflict_codes = flagged.filter("_overlap")["ts_code"].unique().to_list()
    parts: list[pl.DataFrame] = []
    if conflict_codes:
        clean = ordered.filter(~C("ts_code").is_in(conflict_codes))
        dirty = ordered.filter(C("ts_code").is_in(conflict_codes))
    else:
        clean = ordered
        dirty = ordered.head(0)

    if not clean.is_empty():
        parts.append(
            clean.select(
                "ts_code",
                "effective_start",
                "effective_end",
                "industry_code",
                "industry_name",
                has_history=pl.lit(True),
                is_conflict=pl.lit(False),
            )
        )
    if not dirty.is_empty():
        by_code: dict[str, list[tuple[date, date | None, str | None, str | None]]] = (
            defaultdict(list)
        )
        for ts_code, start, end, ind_code, ind_name in dirty.select(
            "ts_code",
            "effective_start",
            "effective_end",
            "industry_code",
            "industry_name",
        ).iter_rows():
            by_code[str(ts_code)].append((start, end, ind_code, ind_name))

        resolved_rows: list[dict[str, object]] = []
        for ts_code in sorted(by_code):
            intervals = by_code[ts_code]
            boundaries = sorted(
                {
                    point
                    for start, end, _, _ in intervals
                    for point in ((start,) if end is None else (start, end))
                }
            )
            for idx, b_start in enumerate(boundaries):
                b_end: date | None = (
                    boundaries[idx + 1] if idx + 1 < len(boundaries) else None
                )
                active = [
                    (ind_code, ind_name)
                    for start, end, ind_code, ind_name in intervals
                    if start <= b_start and (end is None or b_start < end)
                ]
                if not active:
                    continue
                unique_codes = {code for code, _ in active}
                if len(unique_codes) > 1:
                    resolved_rows.append(
                        {
                            "ts_code": ts_code,
                            "effective_start": b_start,
                            "effective_end": b_end,
                            "industry_code": None,
                            "industry_name": None,
                            "has_history": True,
                            "is_conflict": True,
                        }
                    )
                else:
                    ind_code, ind_name = active[0]
                    resolved_rows.append(
                        {
                            "ts_code": ts_code,
                            "effective_start": b_start,
                            "effective_end": b_end,
                            "industry_code": ind_code,
                            "industry_name": ind_name,
                            "has_history": True,
                            "is_conflict": False,
                        }
                    )
        if resolved_rows:
            parts.append(pl.DataFrame(resolved_rows, schema=atomic_schema))
    if not parts:
        return pl.DataFrame(schema=atomic_schema)
    return pl.concat(parts).sort(["ts_code", "effective_start"])


def resolve_daily_industry(
    targets: pl.DataFrame,
    history: pl.DataFrame,
    *,
    classification: str | None = None,
) -> tuple[str | None, pl.DataFrame]:
    """Causally attach industries using left-closed right-open atomic intervals."""
    if "ts_code" not in targets.columns or "trade_date" not in targets.columns:
        raise ValueError("targets must contain ts_code and trade_date columns")
    selected = _select_classification(history, classification)
    if targets.is_empty() or history.is_empty():
        return (
            selected,
            targets.with_columns(
                industry_code=pl.lit(None, dtype=pl.String),
                industry_name=pl.lit(None, dtype=pl.String),
                has_history=pl.lit(False),
                is_conflict=pl.lit(False),
            ),
        )
    max_day = targets["trade_date"].max()
    assert isinstance(max_day, date)
    scoped = history.filter(
        (C("classification") == selected) & (C("effective_start") <= max_day)
    )
    if scoped.is_empty():
        return (
            selected,
            targets.with_columns(
                industry_code=pl.lit(None, dtype=pl.String),
                industry_name=pl.lit(None, dtype=pl.String),
                has_history=pl.lit(False),
                is_conflict=pl.lit(False),
            ),
        )

    atomic = _build_atomic_intervals(scoped).sort(["ts_code", "effective_start"])
    left = targets.with_row_index("_row_id").sort(["ts_code", "trade_date"])
    joined = left.join_asof(
        atomic,
        left_on="trade_date",
        right_on="effective_start",
        by="ts_code",
        strategy="backward",
        check_sortedness=False,
    )
    in_range = C("effective_start").is_not_null() & (
        C("effective_end").is_null() | (C("trade_date") < C("effective_end"))
    )
    result = (
        joined.with_columns(
            industry_code=pl.when(in_range).then(C("industry_code")),
            industry_name=pl.when(in_range).then(C("industry_name")),
            has_history=in_range.fill_null(False),
            is_conflict=pl.when(in_range).then(C("is_conflict")).otherwise(False),
        )
        .sort("_row_id")
        .drop("_row_id", "effective_start", "effective_end")
    )
    return selected, result


@dataclass(frozen=True, slots=True)
class IndustryCoverageDay:
    day: date
    base_count: int
    covered_base: int
    coverage_ratio: float
    unknown_label_count: int
    missing_history_count: int
    explicit_unknown_count: int
    duplicate_attribution_count: int
    classification_change_count: int
    total_industries: int
    scorable_industries: int
    quality_passed: bool
    industry_warmup_ready: bool
    market_warmed: bool
    evaluable: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "day": self.day.isoformat(),
            "base_count": self.base_count,
            "covered_base": self.covered_base,
            "coverage_ratio": round(self.coverage_ratio, 6),
            "unknown_label_count": self.unknown_label_count,
            "missing_history_count": self.missing_history_count,
            "explicit_unknown_count": self.explicit_unknown_count,
            "duplicate_attribution_count": self.duplicate_attribution_count,
            "classification_change_count": self.classification_change_count,
            "total_industries": self.total_industries,
            "scorable_industries": self.scorable_industries,
            "quality_passed": self.quality_passed,
            "industry_warmup_ready": self.industry_warmup_ready,
            "market_warmed": self.market_warmed,
            "evaluable": self.evaluable,
        }


@dataclass(frozen=True, slots=True)
class UsableInterval:
    start: date
    end: date
    trading_days: int

    def as_dict(self) -> dict[str, object]:
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "trading_days": self.trading_days,
        }


@dataclass(frozen=True, slots=True)
class IndustryDiagnostics:
    start: date
    end: date
    classification: str | None
    performance_start: date | None
    sessions: int
    market_warmup_days: int
    industry_warmup_days: int
    evaluable_days: int
    unevaluable_days: int
    quality_failed_days: int
    min_coverage_ratio: float | None
    avg_coverage_ratio: float | None
    duplicate_attribution_rows: int
    classification_change_rows: int
    unknown_label_rows: int
    missing_history_rows: int
    explicit_unknown_rows: int
    usable_intervals: tuple[UsableInterval, ...]
    industry_coverage_eligible: bool
    formal_backtest_eligible: bool
    rejection_reason: str | None
    fallback_control: str
    snapshot_count: int
    sources: tuple[str, ...]
    snapshot_versions: tuple[str, ...]
    earliest_evidence_date: date | None
    latest_evidence_date: date | None
    snapshot_dates: tuple[date, ...]
    max_snapshot_gap_days: int | None
    static_stock_basic_summary: dict[str, object]
    warnings: tuple[str, ...]
    days: tuple[IndustryCoverageDay, ...]

    def summary(self) -> dict[str, object]:
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "classification": self.classification,
            "performance_start": (
                self.performance_start.isoformat() if self.performance_start else None
            ),
            "sessions": self.sessions,
            "market_warmup_days": self.market_warmup_days,
            "industry_warmup_days": self.industry_warmup_days,
            "evaluable_days": self.evaluable_days,
            "unevaluable_days": self.unevaluable_days,
            "quality_failed_days": self.quality_failed_days,
            "min_coverage_ratio": (
                round(self.min_coverage_ratio, 6)
                if self.min_coverage_ratio is not None
                else None
            ),
            "avg_coverage_ratio": (
                round(self.avg_coverage_ratio, 6)
                if self.avg_coverage_ratio is not None
                else None
            ),
            "duplicate_attribution_rows": self.duplicate_attribution_rows,
            "classification_change_rows": self.classification_change_rows,
            "unknown_label_rows": self.unknown_label_rows,
            "missing_history_rows": self.missing_history_rows,
            "explicit_unknown_rows": self.explicit_unknown_rows,
            "usable_intervals": [item.as_dict() for item in self.usable_intervals],
            "industry_coverage_eligible": self.industry_coverage_eligible,
            "formal_backtest_eligible": self.formal_backtest_eligible,
            "rejection_reason": self.rejection_reason,
            "fallback_control": self.fallback_control,
            "snapshot_count": self.snapshot_count,
            "sources": list(self.sources),
            "snapshot_versions": list(self.snapshot_versions),
            "earliest_evidence_date": (
                self.earliest_evidence_date.isoformat()
                if self.earliest_evidence_date
                else None
            ),
            "latest_evidence_date": (
                self.latest_evidence_date.isoformat()
                if self.latest_evidence_date
                else None
            ),
            "snapshot_dates": [d.isoformat() for d in self.snapshot_dates],
            "max_snapshot_gap_days": self.max_snapshot_gap_days,
            "static_stock_basic_summary": self.static_stock_basic_summary,
            "warnings": list(self.warnings),
        }


def _static_summary(stocks: pl.DataFrame) -> dict[str, object]:
    total = stocks.height
    main_stocks = stocks.filter(
        (C("board") == "MAIN") & C("exchange").is_in(["SH", "SZ"])
    )
    if "industry_l1" in stocks.columns:
        non_empty_all = stocks.filter(
            C("industry_l1").is_not_null() & (C("industry_l1").str.strip_chars() != "")
        ).height
        non_empty_main = main_stocks.filter(
            C("industry_l1").is_not_null() & (C("industry_l1").str.strip_chars() != "")
        ).height
    else:
        non_empty_all = 0
        non_empty_main = 0
    return {
        "total_stocks": total,
        "main_stocks": main_stocks.height,
        "non_empty_industry_l1": non_empty_all,
        "non_empty_main_industry_l1": non_empty_main,
        "static_only_not_backfilled": True,
    }


def _snapshot_metadata(
    industry_history: pl.DataFrame,
    industry_snapshots: pl.DataFrame | None,
    classification: str | None,
) -> tuple[
    int,
    tuple[str, ...],
    tuple[str, ...],
    date | None,
    date | None,
    tuple[date, ...],
    int | None,
]:
    if industry_snapshots is not None and not industry_snapshots.is_empty():
        snaps = industry_snapshots
        if classification is not None:
            snaps = snaps.filter(C("classification") == classification)
        if not snaps.is_empty():
            sources = tuple(sorted(snaps["source"].unique().to_list()))
            versions = tuple(sorted(snaps["snapshot_version"].unique().to_list()))
            ev_dates = sorted(snaps["evidence_date"].drop_nulls().unique().to_list())
            eff_dates = sorted(snaps["effective_start"].drop_nulls().unique().to_list())
            max_gap = (
                max(
                    (b - a).days for a, b in zip(eff_dates, eff_dates[1:], strict=False)
                )
                if len(eff_dates) >= 2
                else None
            )
            return (
                snaps.height,
                sources,
                versions,
                ev_dates[0] if ev_dates else None,
                ev_dates[-1] if ev_dates else None,
                tuple(eff_dates),
                max_gap,
            )

    if industry_history.is_empty():
        return 0, (), (), None, None, (), None
    scoped = (
        industry_history.filter(C("classification") == classification)
        if classification is not None
        else industry_history
    )
    if scoped.is_empty():
        return 0, (), (), None, None, (), None
    sources = tuple(sorted(scoped["source"].unique().to_list()))
    versions = tuple(sorted(scoped["snapshot_version"].unique().to_list()))
    ev_dates = sorted(scoped["evidence_date"].drop_nulls().unique().to_list())
    eff_dates = sorted(scoped["effective_start"].drop_nulls().unique().to_list())
    max_gap = (
        max((b - a).days for a, b in zip(eff_dates, eff_dates[1:], strict=False))
        if len(eff_dates) >= 2
        else None
    )
    return (
        len(versions),
        sources,
        versions,
        ev_dates[0] if ev_dates else None,
        ev_dates[-1] if ev_dates else None,
        tuple(eff_dates),
        max_gap,
    )


def diagnose_industry_coverage(
    bars: pl.DataFrame,
    stocks: pl.DataFrame,
    calendar: pl.DataFrame,
    industry_history: pl.DataFrame,
    industry_snapshots: pl.DataFrame | None = None,
    *,
    start: date,
    end: date,
    classification: str | None = None,
    allow_missing_delisting: bool = False,
) -> IndustryDiagnostics:
    """Evaluate daily PIT industry coverage on the Stage 2 MAIN-board base universe."""
    if start > end:
        raise ValueError("End date precedes start date")
    validate_industry_frame(industry_history)
    warnings: tuple[str, ...] = ()
    if "is_delisting" not in bars.columns:
        if not allow_missing_delisting:
            raise ValueError(
                MISSING_DELISTING + " Use --allow-missing-delisting to opt in."
            )
        bars = bars.with_columns(is_delisting=pl.lit(False))
        warnings = (MISSING_DELISTING,)

    axis = (
        calendar.select("trade_date")
        .unique()
        .sort("trade_date")
        .with_row_index("sid")
        .with_columns(C("sid").cast(pl.Int32))
    )
    meta = stocks.filter(
        C("board") == "MAIN", C("exchange").is_in(["SH", "SZ"])
    ).select(
        "ts_code",
        "delist_date",
        listed=pl.when(C("list_date").is_not_null()).then(
            pl.lit(axis["trade_date"]).search_sorted(C("list_date")).cast(pl.Int32)
        ),
    )
    main = (
        bars.filter(C("trade_date") <= end)
        .join(meta, on="ts_code", validate="m:1")
        .join(axis, on="trade_date", how="left")
        .sort("sid")
    )
    requested = axis.filter(C("trade_date").is_between(start, end))
    if requested.is_empty() or main.is_empty():
        raise ValueError("No market data for requested period")
    if main["sid"].null_count():
        raise ValueError("Market data contains dates outside the trading calendar")
    if main.select(pl.struct("sid", "ts_code").is_duplicated().any()).item():
        raise ValueError("Duplicate security session")

    first = int(requested["sid"][0])
    last = int(requested["sid"][-1])
    observed = set(main["sid"].unique().to_list())
    if not observed.intersection(range(first, last + 1)):
        raise ValueError("No market data for requested period")

    eval_start = max(0, first - INDUSTRY_PERSISTENCE_WARMUP_DAYS)
    base_chunks: list[pl.DataFrame] = []
    for begin in range(eval_start, last + 1, 252):
        stop = min(last, begin + 251)
        panel = _mark_base_universe(main.filter(C("sid").is_between(begin - 36, stop)))
        base_chunks.append(
            panel.filter((C("sid") >= begin) & C("base")).select(
                "sid", "trade_date", "ts_code"
            )
        )
        del panel
    base_rows = (
        pl.concat(base_chunks)
        if base_chunks
        else pl.DataFrame(
            schema={"sid": pl.Int32, "trade_date": pl.Date, "ts_code": pl.String}
        )
    )
    selected_cls, resolved = resolve_daily_industry(
        base_rows, industry_history, classification=classification
    )

    # Causal change count vs each stock's previous resolved non-null label.
    if not resolved.is_empty():
        resolved = (
            resolved.sort(["ts_code", "sid"])
            .with_columns(
                _last_code=C("industry_code").forward_fill().shift(1).over("ts_code")
            )
            .with_columns(
                _changed=(
                    C("industry_code").is_not_null()
                    & C("_last_code").is_not_null()
                    & (C("industry_code") != C("_last_code"))
                )
            )
        )
        daily_stats = {
            int(row["sid"]): row
            for row in resolved.group_by("sid")
            .agg(
                base_count=pl.len(),
                covered_base=C("industry_code").is_not_null().sum(),
                missing_history_count=(~C("has_history")).sum(),
                explicit_unknown_count=(
                    C("has_history") & ~C("is_conflict") & C("industry_code").is_null()
                ).sum(),
                duplicate_attribution_count=C("is_conflict").sum(),
                classification_change_count=C("_changed").sum(),
            )
            .iter_rows(named=True)
        }
        ind_counts = (
            resolved.filter(C("industry_code").is_not_null())
            .group_by(["sid", "industry_code"])
            .len()
            .group_by("sid")
            .agg(
                total_industries=pl.len(),
                scorable_industries=(C("len") >= MIN_INDUSTRY_MEMBERS).sum(),
            )
        )
        ind_stats = {int(row["sid"]): row for row in ind_counts.iter_rows(named=True)}
    else:
        daily_stats = {}
        ind_stats = {}

    quality_by_sid: dict[int, bool] = {}
    for sid in range(eval_start, last + 1):
        stat = daily_stats.get(sid)
        base_count = int(stat["base_count"]) if stat else 0
        covered = int(stat["covered_base"]) if stat else 0
        ratio = covered / base_count if base_count > 0 else 0.0
        scorable = int(ind_stats[sid]["scorable_industries"]) if sid in ind_stats else 0
        quality_by_sid[sid] = (
            base_count > 0
            and ratio >= MIN_COVERAGE_RATIO
            and scorable >= MIN_SCORABLE_INDUSTRIES
        )

    day_by_sid = {
        int(sid): day
        for sid, day in axis.filter(C("sid").is_between(first, last))
        .select("sid", "trade_date")
        .iter_rows()
    }
    coverage_days: list[IndustryCoverageDay] = []
    for sid in range(first, last + 1):
        day = day_by_sid[sid]
        stat = daily_stats.get(sid)
        base_count = int(stat["base_count"]) if stat else 0
        covered = int(stat["covered_base"]) if stat else 0
        ratio = covered / base_count if base_count > 0 else 0.0
        missing_hist = int(stat["missing_history_count"]) if stat else 0
        explicit_unknown = int(stat["explicit_unknown_count"]) if stat else 0
        dup_count = int(stat["duplicate_attribution_count"]) if stat else 0
        chg_count = int(stat["classification_change_count"]) if stat else 0
        total_inds = int(ind_stats[sid]["total_industries"]) if sid in ind_stats else 0
        scorable = int(ind_stats[sid]["scorable_industries"]) if sid in ind_stats else 0
        quality_passed = quality_by_sid[sid]
        warmup_ready = all(
            quality_by_sid.get(prev_sid, False)
            for prev_sid in range(sid - INDUSTRY_PERSISTENCE_WARMUP_DAYS, sid + 1)
        )
        market_warmed = all(
            prev_sid in observed for prev_sid in range(sid - MARKET_WARMUP_DAYS, sid)
        )
        evaluable = market_warmed and warmup_ready
        coverage_days.append(
            IndustryCoverageDay(
                day=day,
                base_count=base_count,
                covered_base=covered,
                coverage_ratio=ratio,
                unknown_label_count=base_count - covered,
                missing_history_count=missing_hist,
                explicit_unknown_count=explicit_unknown,
                duplicate_attribution_count=dup_count,
                classification_change_count=chg_count,
                total_industries=total_inds,
                scorable_industries=scorable,
                quality_passed=quality_passed,
                industry_warmup_ready=warmup_ready,
                market_warmed=market_warmed,
                evaluable=evaluable,
            )
        )

    usable: list[UsableInterval] = []
    run_start: date | None = None
    run_end: date | None = None
    run_len = 0
    for item in coverage_days:
        if item.evaluable:
            if run_start is None:
                run_start = item.day
                run_len = 1
            else:
                run_len += 1
            run_end = item.day
        elif run_start is not None and run_end is not None:
            usable.append(UsableInterval(run_start, run_end, run_len))
            run_start = None
            run_end = None
            run_len = 0
    if run_start is not None and run_end is not None:
        usable.append(UsableInterval(run_start, run_end, run_len))

    perf_start = next((item.day for item in coverage_days if item.market_warmed), None)
    market_warmup_days = sum(not item.market_warmed for item in coverage_days)
    industry_warmup_days = sum(
        item.market_warmed and not item.industry_warmup_ready and item.quality_passed
        for item in coverage_days
    )
    evaluable_days = sum(item.evaluable for item in coverage_days)
    unevaluable_days = sum(
        item.market_warmed and not item.evaluable for item in coverage_days
    )
    quality_failed_days = sum(not item.quality_passed for item in coverage_days)
    non_empty_ratios = [
        item.coverage_ratio for item in coverage_days if item.base_count > 0
    ]

    has_history_rows = not industry_history.is_empty() and (
        selected_cls is None
        or not industry_history.filter(C("classification") == selected_cls).is_empty()
    )
    if not has_history_rows:
        cov_eligible = False
        formal_eligible = False
        rejection_reason: str | None = "NO_HISTORICAL_INDUSTRY_DATA"
    elif not usable:
        cov_eligible = False
        formal_eligible = False
        rejection_reason = "NO_USABLE_INDUSTRY_INTERVAL"
    elif perf_start is None or usable[0].start > perf_start:
        cov_eligible = False
        formal_eligible = False
        rejection_reason = "MISSING_EVIDENCE_FOR_REQUESTED_RANGE"
    elif warnings:
        cov_eligible = True
        formal_eligible = False
        rejection_reason = "MISSING_DELISTING_FLAGS"
    else:
        cov_eligible = True
        formal_eligible = True
        rejection_reason = None

    (
        snap_count,
        sources,
        snap_versions,
        earliest_ev,
        latest_ev,
        snap_dates,
        max_gap,
    ) = _snapshot_metadata(industry_history, industry_snapshots, selected_cls)

    return IndustryDiagnostics(
        start=start,
        end=end,
        classification=selected_cls,
        performance_start=perf_start,
        sessions=len(coverage_days),
        market_warmup_days=market_warmup_days,
        industry_warmup_days=industry_warmup_days,
        evaluable_days=evaluable_days,
        unevaluable_days=unevaluable_days,
        quality_failed_days=quality_failed_days,
        min_coverage_ratio=min(non_empty_ratios) if non_empty_ratios else None,
        avg_coverage_ratio=(
            sum(non_empty_ratios) / len(non_empty_ratios) if non_empty_ratios else None
        ),
        duplicate_attribution_rows=sum(
            item.duplicate_attribution_count for item in coverage_days
        ),
        classification_change_rows=sum(
            item.classification_change_count for item in coverage_days
        ),
        unknown_label_rows=sum(item.unknown_label_count for item in coverage_days),
        missing_history_rows=sum(item.missing_history_count for item in coverage_days),
        explicit_unknown_rows=sum(
            item.explicit_unknown_count for item in coverage_days
        ),
        usable_intervals=tuple(usable),
        industry_coverage_eligible=cov_eligible,
        formal_backtest_eligible=formal_eligible,
        rejection_reason=rejection_reason,
        fallback_control=FALLBACK_CONTROL,
        snapshot_count=snap_count,
        sources=sources,
        snapshot_versions=snap_versions,
        earliest_evidence_date=earliest_ev,
        latest_evidence_date=latest_ev,
        snapshot_dates=snap_dates,
        max_snapshot_gap_days=max_gap,
        static_stock_basic_summary=_static_summary(stocks),
        warnings=warnings,
        days=tuple(coverage_days),
    )


def require_formal_industry_history(
    diagnostics: IndustryDiagnostics, *, allow_missing_delisting: bool = False
) -> None:
    """Reject formal industry backtests when historical PIT evidence is insufficient."""
    if not diagnostics.industry_coverage_eligible:
        usable_text = (
            ", ".join(
                f"{iv.start}..{iv.end} ({iv.trading_days}d)"
                for iv in diagnostics.usable_intervals
            )
            if diagnostics.usable_intervals
            else "none"
        )
        raise IndustryHistoryUnavailableError(
            f"Formal industry backtest refused ({diagnostics.rejection_reason}). "
            f"Usable intervals: {usable_text}. "
            f"Use {FALLBACK_CONTROL} as the industry-free control group.",
            reason=diagnostics.rejection_reason or "INDUSTRY_HISTORY_UNAVAILABLE",
            usable_intervals=diagnostics.usable_intervals,
        )
    if not allow_missing_delisting and not diagnostics.formal_backtest_eligible:
        raise IndustryHistoryUnavailableError(
            f"Formal industry backtest refused ({diagnostics.rejection_reason}). "
            f"Use --allow-missing-delisting for exploratory runs "
            f"or {FALLBACK_CONTROL}.",
            reason=diagnostics.rejection_reason or "MISSING_DELISTING_FLAGS",
            usable_intervals=diagnostics.usable_intervals,
        )
