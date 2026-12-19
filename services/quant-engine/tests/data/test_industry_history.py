"""Unit, point-in-time, storage, sync, and coverage tests for historical industries."""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from quant_engine.config import initialize_workspace
from quant_engine.data.base import DateRange, Partition, Row
from quant_engine.data.industry_history import (
    CSRC_CLASSIFICATION,
    FALLBACK_CONTROL,
    INDUSTRY_HISTORY_SCHEMA,
    INDUSTRY_SNAPSHOT_SCHEMA,
    IndustryHistoryUnavailableError,
    build_baostock_industry_snapshot,
    diagnose_industry_coverage,
    empty_industry_history,
    merge_industry_history,
    merge_industry_snapshots,
    parse_industry_label,
    require_formal_industry_history,
    resolve_daily_industry,
    validate_industry_frame,
)
from quant_engine.data.industry_sync import sample_snapshot_dates, sync_industry_history
from quant_engine.data.market_versions import list_market_versions
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.providers.local_parquet import LocalParquetProvider
from quant_engine.data.store import ParquetStore
from quant_engine.db.sqlite import initialize_database
from quant_engine.workspace import bundle


def _hist_row(
    ts_code: str,
    effective_start: date,
    industry_code: str | None,
    industry_name: str | None = None,
    *,
    effective_end: date | None = None,
    evidence_date: date | None = None,
    known_at: str = "2026-12-19T00:00:00Z",
    classification: str = CSRC_CLASSIFICATION,
    source: str = "baostock",
    snapshot_version: str | None = None,
) -> dict[str, Any]:
    return {
        "ts_code": ts_code,
        "classification": classification,
        "industry_code": industry_code,
        "industry_name": industry_name if industry_name is not None else industry_code,
        "source": source,
        "known_at": known_at,
        "evidence_date": evidence_date,
        "effective_start": effective_start,
        "effective_end": effective_end,
        "snapshot_version": snapshot_version
        or (
            f"{source}:{effective_start.isoformat()}"
            f":{ts_code}:{industry_code or 'empty'}"
        ),
    }


def _hist_frame(rows: list[dict[str, Any]]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=INDUSTRY_HISTORY_SCHEMA)


def _synthetic_market(
    num_stocks: int = 100,
    num_days: int = 195,
    num_industries: int = 10,
) -> tuple[list[date], pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    start = date(2024, 1, 2)
    days: list[date] = []
    cursor = start
    while len(days) < num_days:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    stocks_rows = []
    for idx in range(num_stocks):
        stocks_rows.append(
            {
                "ts_code": f"{idx + 1:06d}.SZ",
                "name": f"stock_{idx + 1}",
                "exchange": "SZ",
                "board": "MAIN",
                # Non-empty static label must never be used to backfill history.
                "industry_l1": (
                    f"C{20 + (idx % num_industries):02d}静态行业{idx % num_industries}"
                ),
                "list_date": date(2020, 1, 2),
                "delist_date": None,
                "is_delisted": False,
            }
        )
    bars_rows = []
    for idx in range(num_stocks):
        code = f"{idx + 1:06d}.SZ"
        for day in days:
            bars_rows.append(
                {
                    "ts_code": code,
                    "trade_date": day,
                    "open": 10.0,
                    "high": 10.5,
                    "low": 9.8,
                    "close": 10.2,
                    "pre_close": 10.0,
                    "adj_factor": 1.0,
                    "volume": 100_000.0,
                    "amount": 1_020_000.0,
                    "turnover_rate": 1.0,
                    "total_mv": 1_000_000_000.0,
                    "circ_mv": 800_000_000.0,
                    "up_limit": 11.0,
                    "down_limit": 9.0,
                    "is_suspended": False,
                    "is_st": False,
                    "is_delisting": False,
                }
            )
    return (
        days,
        pl.DataFrame(bars_rows),
        pl.DataFrame(stocks_rows),
        pl.DataFrame({"trade_date": days}),
    )


def _uniform_industry_history(
    num_stocks: int,
    effective_start: date,
    num_industries: int = 10,
    *,
    covered_count: int | None = None,
) -> pl.DataFrame:
    limit = num_stocks if covered_count is None else covered_count
    rows = []
    for idx in range(num_stocks):
        ind_idx = idx % num_industries
        code = f"{ind_idx + 1:02d}"
        if idx < limit:
            rows.append(
                _hist_row(
                    f"{idx + 1:06d}.SZ",
                    effective_start,
                    f"C{code}",
                    f"行业{code}",
                    evidence_date=effective_start,
                )
            )
        else:
            rows.append(
                _hist_row(
                    f"{idx + 1:06d}.SZ",
                    effective_start,
                    None,
                    None,
                    evidence_date=effective_start,
                )
            )
    return _hist_frame(rows)


def test_parse_industry_label_csrc_and_other() -> None:
    assert parse_industry_label("C27医药制造业", CSRC_CLASSIFICATION) == (
        "C27",
        "医药制造业",
    )
    assert parse_industry_label("I65 ", CSRC_CLASSIFICATION) == ("I65", "I65")
    assert parse_industry_label("   ", CSRC_CLASSIFICATION) == (None, None)
    assert parse_industry_label(None, CSRC_CLASSIFICATION) == (None, None)
    assert parse_industry_label("Banks", "CUSTOM") == ("Banks", "Banks")


def test_store_duckdb_bundle_and_market_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, daily_bars: pl.DataFrame
) -> None:
    root = tmp_path / "ws"
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(root))
    config = initialize_workspace()
    initialize_database(config.database_path)
    store = ParquetStore(config.data_dir)
    history = _hist_frame(
        [
            _hist_row(
                "000001.SZ",
                date(2025, 1, 2),
                "J66",
                "货币金融服务",
                evidence_date=date(2025, 1, 2),
            )
        ]
    )
    snapshots = pl.DataFrame(
        [
            {
                "snapshot_version": "baostock:2025-01-02:abc123",
                "source": "baostock",
                "classification": CSRC_CLASSIFICATION,
                "evidence_date": date(2025, 1, 2),
                "effective_start": date(2025, 1, 2),
                "known_at": "2026-12-19T00:00:00Z",
                "row_count": 1,
                "non_empty_count": 1,
                "duplicate_count": 0,
            }
        ],
        schema=INDUSTRY_SNAPSHOT_SCHEMA,
    )
    store.write("daily_bars", daily_bars, year=2025)
    store.write("industry_history", history)
    store.write("industry_snapshots", snapshots)

    assert_frame_equal(store.read("industry_history"), history)
    assert_frame_equal(store.read("industry_snapshots"), snapshots)
    with store.duckdb_views() as db:
        assert db.execute("SELECT count(*) FROM industry_history").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM industry_snapshots").fetchone() == (1,)

    versions = list_market_versions(config)
    assert versions.versions and versions.versions[0].protection == "current"

    target = tmp_path / "with-industry.tidebackup"
    exported = bundle.export_backup(config, target)
    preview = bundle.preview_backup(target)
    assert preview.preview_token == exported.preview_token
    restore_parent = tmp_path / "restore"
    restore_parent.mkdir()
    restored = bundle.restore_backup(
        config, target, restore_parent, exported.preview_token
    )
    restored_store = ParquetStore(restore_parent / restored.folder_name / "data")
    assert_frame_equal(restored_store.read("industry_history"), history)
    assert_frame_equal(restored_store.read("industry_snapshots"), snapshots)


def test_left_closed_right_open_and_explicit_clear() -> None:
    history = _hist_frame(
        [
            _hist_row(
                "000004.SZ",
                date(2020, 1, 6),
                "C27",
                "医药制造业",
                effective_end=date(2020, 12, 7),
                evidence_date=date(2020, 1, 6),
            ),
            _hist_row(
                "000004.SZ",
                date(2020, 12, 7),
                "I65",
                "软件和信息技术服务业",
                effective_end=date(2026, 7, 27),
                evidence_date=date(2020, 12, 7),
            ),
            _hist_row(
                "000004.SZ",
                date(2026, 7, 27),
                None,
                None,
                evidence_date=date(2026, 7, 27),
            ),
        ]
    )
    targets = pl.DataFrame(
        {
            "ts_code": ["000004.SZ"] * 6,
            "trade_date": [
                date(2020, 1, 3),
                date(2020, 1, 6),
                date(2020, 12, 4),
                date(2020, 12, 7),
                date(2026, 7, 24),
                date(2026, 7, 27),
            ],
        }
    )
    selected, resolved = resolve_daily_industry(targets, history)
    assert selected == CSRC_CLASSIFICATION
    assert resolved["industry_code"].to_list() == [
        None,
        "C27",
        "C27",
        "I65",
        "I65",
        None,
    ]
    assert resolved["has_history"].to_list() == [
        False,
        True,
        True,
        True,
        True,
        True,
    ]
    assert resolved["is_conflict"].to_list() == [False] * 6


def test_anti_backfill_and_interval_validation() -> None:
    with pytest.raises(ValueError, match="cannot be backfilled"):
        validate_industry_frame(
            _hist_frame(
                [
                    _hist_row(
                        "000001.SZ",
                        date(2026, 12, 18),
                        "J66",
                        evidence_date=None,
                        known_at="2026-12-19T00:00:00Z",
                    )
                ]
            )
        )
    with pytest.raises(ValueError, match="precedes evidence_date"):
        validate_industry_frame(
            _hist_frame(
                [
                    _hist_row(
                        "000001.SZ",
                        date(2024, 5, 31),
                        "J66",
                        evidence_date=date(2024, 6, 3),
                    )
                ]
            )
        )
    with pytest.raises(ValueError, match="effective_end > effective_start"):
        validate_industry_frame(
            _hist_frame(
                [
                    _hist_row(
                        "000001.SZ",
                        date(2024, 6, 3),
                        "J66",
                        effective_end=date(2024, 6, 3),
                        evidence_date=date(2024, 6, 3),
                    )
                ]
            )
        )


def test_out_of_order_snapshot_merge_matches_chronological() -> None:
    s2020 = _hist_frame(
        [
            _hist_row(
                "000004.SZ",
                date(2020, 1, 6),
                "C27",
                "医药制造业",
                evidence_date=date(2020, 1, 6),
                known_at="2020-01-06T12:00:00Z",
            )
        ]
    )
    s2022 = _hist_frame(
        [
            _hist_row(
                "000004.SZ",
                date(2022, 6, 1),
                "I65",
                "软件和信息技术服务业",
                evidence_date=date(2022, 6, 1),
                known_at="2022-06-01T12:00:00Z",
            )
        ]
    )
    s2026 = _hist_frame(
        [
            _hist_row(
                "000004.SZ",
                date(2026, 1, 5),
                "I65",
                "软件和信息技术服务业",
                evidence_date=date(2026, 1, 5),
                known_at="2026-01-05T12:00:00Z",
            )
        ]
    )
    chrono = empty_industry_history()
    for frame in (s2020, s2022, s2026):
        chrono = merge_industry_history(chrono, frame, mode="snapshot")

    reverse = empty_industry_history()
    for frame in (s2026, s2020, s2022):
        reverse = merge_industry_history(reverse, frame, mode="snapshot")

    assert_frame_equal(chrono, reverse)
    assert chrono["effective_start"].to_list() == [date(2020, 1, 6), date(2022, 6, 1)]
    assert chrono["effective_end"].to_list() == [date(2022, 6, 1), None]
    assert chrono["industry_code"].to_list() == ["C27", "I65"]


def test_immutability_and_conflict_preserved_as_unknown() -> None:
    original = _hist_frame(
        [
            _hist_row(
                "000001.SZ",
                date(2024, 1, 2),
                "J66",
                "货币金融服务",
                evidence_date=date(2024, 1, 2),
                known_at="2024-01-02T10:00:00Z",
                snapshot_version="v1",
            )
        ]
    )
    duplicate_same = _hist_frame(
        [
            _hist_row(
                "000001.SZ",
                date(2024, 1, 2),
                "J66",
                "货币金融服务",
                evidence_date=date(2024, 1, 2),
                known_at="2024-01-09T10:00:00Z",
                snapshot_version="v2",
            )
        ]
    )
    idempotent = merge_industry_history(original, duplicate_same, mode="snapshot")
    assert idempotent.height == 1
    assert idempotent["known_at"][0] == "2024-01-02T10:00:00Z"
    assert idempotent["snapshot_version"][0] == "v1"

    conflicting = _hist_frame(
        [
            _hist_row(
                "000001.SZ",
                date(2024, 1, 2),
                "K70",
                "房地产业",
                evidence_date=date(2024, 1, 2),
                known_at="2024-01-10T10:00:00Z",
                snapshot_version="v3",
            )
        ]
    )
    merged_conflict = merge_industry_history(original, conflicting, mode="snapshot")
    assert merged_conflict.height == 2
    targets = pl.DataFrame({"ts_code": ["000001.SZ"], "trade_date": [date(2024, 1, 5)]})
    _, resolved = resolve_daily_industry(targets, merged_conflict)
    assert resolved["industry_code"][0] is None
    assert resolved["has_history"][0] is True
    assert resolved["is_conflict"][0] is True

    # Overlapping imported intervals must also resolve conflict spans to unknown.
    overlap_a = _hist_row(
        "000002.SZ",
        date(2024, 1, 1),
        "C26",
        effective_end=date(2024, 1, 20),
        evidence_date=date(2024, 1, 1),
        snapshot_version="ov1",
    )
    overlap_b = _hist_row(
        "000002.SZ",
        date(2024, 1, 10),
        "C27",
        effective_end=date(2024, 1, 30),
        evidence_date=date(2024, 1, 10),
        snapshot_version="ov2",
    )
    merged_ov = merge_industry_history(
        _hist_frame([overlap_a]), _hist_frame([overlap_b]), mode="intervals"
    )
    ov_targets = pl.DataFrame(
        {
            "ts_code": ["000002.SZ"] * 3,
            "trade_date": [date(2024, 1, 5), date(2024, 1, 15), date(2024, 1, 25)],
        }
    )
    _, ov_resolved = resolve_daily_industry(ov_targets, merged_ov)
    assert ov_resolved["industry_code"].to_list() == ["C26", None, "C27"]
    assert ov_resolved["is_conflict"].to_list() == [False, True, False]


def test_t_plus_5_first_known_and_formal_refusal() -> None:
    days, bars, stocks, calendar = _synthetic_market(num_stocks=100, num_days=195)
    t_day = days[180]
    first_known = days[185]
    history = _uniform_industry_history(100, first_known)

    diag = diagnose_industry_coverage(
        bars, stocks, calendar, history, start=t_day, end=days[190]
    )
    assert not diag.formal_backtest_eligible
    assert not diag.industry_coverage_eligible
    assert diag.rejection_reason == "MISSING_EVIDENCE_FOR_REQUESTED_RANGE"
    # T+5..T+7 are 3-day industry warmup; T+8..T+10 are evaluable.
    assert len(diag.usable_intervals) == 1
    assert diag.usable_intervals[0].start == days[188]
    assert diag.usable_intervals[0].end == days[190]
    assert diag.usable_intervals[0].trading_days == 3

    for item in diag.days[:5]:
        assert item.covered_base == 0
        assert item.missing_history_count == 100
        assert not item.quality_passed

    with pytest.raises(IndustryHistoryUnavailableError) as err:
        require_formal_industry_history(diag)
    assert FALLBACK_CONTROL in str(err.value)
    assert str(days[188]) in str(err.value)

    # Static stock_basic.industry_l1 must never backfill when industry_history is empty.
    empty_diag = diagnose_industry_coverage(
        bars, stocks, calendar, empty_industry_history(), start=t_day, end=days[190]
    )
    assert empty_diag.rejection_reason == "NO_HISTORICAL_INDUSTRY_DATA"
    assert empty_diag.static_stock_basic_summary["non_empty_main_industry_l1"] == 100
    assert empty_diag.static_stock_basic_summary["static_only_not_backfilled"] is True


def test_coverage_boundaries_warmup_dip_and_truncation_invariance() -> None:
    days, bars, stocks, calendar = _synthetic_market(num_stocks=120, num_days=198)
    start_day = days[180]
    end_day = days[195]

    # Exact 90% coverage (108/120) with 10 industries >=10 passes; 107/120 fails.
    h90 = _uniform_industry_history(
        120, days[170], num_industries=10, covered_count=108
    )
    d90 = diagnose_industry_coverage(
        bars, stocks, calendar, h90, start=start_day, end=end_day
    )
    assert d90.industry_coverage_eligible
    assert d90.formal_backtest_eligible
    assert d90.min_coverage_ratio == pytest.approx(0.90)
    assert d90.days[0].scorable_industries == 10

    h89 = _uniform_industry_history(
        120, days[170], num_industries=10, covered_count=107
    )
    d89 = diagnose_industry_coverage(
        bars, stocks, calendar, h89, start=start_day, end=end_day
    )
    assert not d89.industry_coverage_eligible
    assert d89.rejection_reason == "NO_USABLE_INDUSTRY_INTERVAL"

    # 9 scorable industries (<10) fails.
    h9_inds = _uniform_industry_history(120, days[170], num_industries=9)
    d9_inds = diagnose_industry_coverage(
        bars, stocks, calendar, h9_inds, start=start_day, end=end_day
    )
    assert not d9_inds.industry_coverage_eligible
    assert d9_inds.days[0].scorable_industries == 9

    # Single-day quality dip mid-interval counts as unevaluable and resets warmup.
    dip_day = days[185]
    resume_day = days[186]
    extra_conflict = _hist_frame(
        [
            _hist_row(
                f"{idx + 1:06d}.SZ",
                dip_day,
                "X99",
                "冲突行业",
                effective_end=resume_day,
                evidence_date=dip_day,
                snapshot_version=f"dip:{idx}",
            )
            for idx in range(15)
        ]
    )
    h_dip = merge_industry_history(
        _uniform_industry_history(120, days[170]), extra_conflict, mode="intervals"
    )
    d_dip = diagnose_industry_coverage(
        bars, stocks, calendar, h_dip, start=start_day, end=end_day
    )
    assert d_dip.duplicate_attribution_rows == 15
    assert d_dip.quality_failed_days == 1
    assert d_dip.unevaluable_days == 4  # dip day + 3-day warmup recovery
    assert len(d_dip.usable_intervals) == 2

    # Truncating history at cutoff produces identical daily diagnostics up to cutoff.
    cutoff = days[189]
    future_change = _hist_frame(
        [
            _hist_row(
                "000001.SZ",
                days[192],
                "Z88",
                "未来行业",
                evidence_date=days[192],
            )
        ]
    )
    h_full = merge_industry_history(h_dip, future_change, mode="snapshot")
    full_diag = diagnose_industry_coverage(
        bars, stocks, calendar, h_full, start=start_day, end=end_day
    )
    trunc_diag = diagnose_industry_coverage(
        bars.filter(pl.col("trade_date") <= cutoff),
        stocks,
        calendar.filter(pl.col("trade_date") <= cutoff),
        h_full.filter(pl.col("effective_start") <= cutoff),
        start=start_day,
        end=cutoff,
    )
    n = len(trunc_diag.days)
    assert full_diag.days[:n] == trunc_diag.days
    assert full_diag.classification_change_rows == 1


def test_multiple_classifications_require_explicit_selection() -> None:
    targets = pl.DataFrame({"ts_code": ["000001.SZ"], "trade_date": [date(2024, 1, 5)]})
    history = _hist_frame(
        [
            _hist_row(
                "000001.SZ", date(2024, 1, 2), "J66", classification="证监会行业分类"
            ),
            _hist_row(
                "000001.SZ", date(2024, 1, 2), "480", classification="申万行业分类"
            ),
        ]
    )
    with pytest.raises(ValueError, match="Multiple industry classifications"):
        resolve_daily_industry(targets, history)
    selected, resolved = resolve_daily_industry(
        targets, history, classification="申万行业分类"
    )
    assert selected == "申万行业分类"
    assert resolved["industry_code"][0] == "480"


def test_baostock_snapshot_builder_and_normal_sync_capture() -> None:
    raw: list[Row] = [
        {
            "updateDate": "2024-06-03",
            "code": "sz.000001",
            "code_name": "平安银行",
            "industry": "J66货币金融服务",
            "industryClassification": "证监会行业分类",
        },
        # Exact duplicate ignored.
        {
            "updateDate": "2024-06-03",
            "code": "sz.000001",
            "code_name": "平安银行",
            "industry": "J66货币金融服务",
            "industryClassification": "证监会行业分类",
        },
        # Conflicting duplicate preserved and counted.
        {
            "updateDate": "2024-06-03",
            "code": "sz.000004",
            "code_name": "国华网安",
            "industry": "I65软件和信息技术服务业",
            "industryClassification": "证监会行业分类",
        },
        {
            "updateDate": "2024-06-03",
            "code": "sz.000004",
            "code_name": "国华网安",
            "industry": "C27医药制造业",
            "industryClassification": "证监会行业分类",
        },
    ]
    h_rows, s_rows = build_baostock_industry_snapshot(
        raw, known_at="2026-12-19T00:00:00Z"
    )
    assert len(s_rows) == 1
    assert s_rows[0]["row_count"] == 3
    assert s_rows[0]["non_empty_count"] == 3
    assert s_rows[0]["duplicate_count"] == 1
    assert len(h_rows) == 3

    class StubBao(BaoStockProvider):
        def _query(self, api: str, **params: str | int) -> list[Row]:
            if api == "query_stock_industry":
                return raw[:1]
            if api == "query_stock_basic":
                return [
                    {
                        "code": "sz.000001",
                        "code_name": "平安银行",
                        "type": "1",
                        "ipoDate": "1991-04-03",
                        "outDate": "",
                    }
                ]
            raise AssertionError(api)

    provider = StubBao()
    batch = provider.fetch(
        Partition("reference", "stocks"),
        DateRange(date(2024, 6, 3), date(2024, 6, 4)),
    )
    assert "stock_basic" in batch
    assert "industry_history" in batch
    assert "industry_snapshots" in batch
    assert len(batch["industry_history"]) == 1
    assert batch["industry_history"][0]["industry_code"] == "J66"


def test_sync_industry_history_probe_dedup_and_local_parquet(
    workspace: Path, tmp_path: Path
) -> None:
    dates = sample_snapshot_dates(date(2024, 1, 1), date(2024, 3, 15), "monthly")
    assert dates == (
        date(2024, 1, 1),
        date(2024, 2, 1),
        date(2024, 3, 1),
        date(2024, 3, 15),
    )

    class ProbeBao(BaoStockProvider):
        def __init__(self) -> None:
            super().__init__()
            self.full_calls: list[date | None] = []
            self.probe_calls: list[date | None] = []

        def probe_industry_update_date(
            self, query_date: date | None = None, *, anchor_code: str = "sh.600000"
        ) -> date | None:
            self.probe_calls.append(query_date)
            # Simulate March 1 and March 15 returning the same snapshot date.
            if query_date in (date(2024, 3, 1), date(2024, 3, 15)):
                return date(2024, 3, 4)
            return query_date

        def fetch_industry_snapshot(
            self, query_date: date | None = None
        ) -> tuple[list[Row], list[Row]]:
            self.full_calls.append(query_date)
            ev = date(2024, 3, 4) if query_date == date(2024, 3, 1) else query_date
            assert ev is not None
            return build_baostock_industry_snapshot(
                [
                    {
                        "updateDate": ev.isoformat(),
                        "code": "sz.000004",
                        "code_name": "国华网安",
                        "industry": "C27医药制造业"
                        if ev < date(2024, 2, 1)
                        else "I65软件和信息技术服务业",
                        "industryClassification": CSRC_CLASSIFICATION,
                    }
                ],
                known_at="2026-12-19T00:00:00Z",
            )

    config = initialize_workspace()
    initialize_database(config.database_path)
    bao = ProbeBao()
    first = sync_industry_history(
        config,
        provider="baostock",
        start=date(2024, 1, 1),
        end=date(2024, 3, 15),
        cadence="monthly",
        baostock_provider=bao,
    )
    assert first["snapshots_fetched"] == 3
    assert first["snapshots_skipped"] == 1
    assert len(bao.full_calls) == 3

    # Re-running the same window skips all calls via anchor probe.
    second = sync_industry_history(
        config,
        provider="baostock",
        start=date(2024, 1, 1),
        end=date(2024, 3, 15),
        cadence="monthly",
        baostock_provider=bao,
    )
    assert second["snapshots_fetched"] == 0
    assert second["snapshots_skipped"] == 4
    assert len(bao.full_calls) == 3

    # LocalParquetProvider carries industry_history and industry_snapshots cleanly.
    drop = tmp_path / "drop"
    (drop / "reference").mkdir(parents=True)
    store = ParquetStore(config.data_dir)
    hist = store.read("industry_history")
    snaps = store.read("industry_snapshots")
    hist.write_parquet(drop / "reference/industry_history.parquet")
    snaps.write_parquet(drop / "reference/industry_snapshots.parquet")
    pl.DataFrame(
        {
            "ts_code": ["000004.SZ"],
            "name": ["国华网安"],
            "exchange": ["SZ"],
            "board": ["MAIN"],
            "industry_l1": ["I65软件和信息技术服务业"],
            "list_date": [date(1990, 12, 1)],
            "delist_date": [None],
            "is_delisted": [False],
        }
    ).write_parquet(drop / "reference/stock_basic.parquet")
    pl.DataFrame({"trade_date": [date(2024, 3, 4)]}).write_parquet(
        drop / "reference/trade_calendar.parquet"
    )
    (drop / "market/daily_bars/year=2024").mkdir(parents=True)
    pl.DataFrame(
        {
            "ts_code": ["000004.SZ"],
            "trade_date": [date(2024, 3, 4)],
            "open": [10.0],
            "high": [10.2],
            "low": [9.9],
            "close": [10.1],
            "pre_close": [10.0],
            "adj_factor": [1.0],
            "volume": [1000.0],
            "amount": [10100.0],
            "turnover_rate": [1.0],
            "total_mv": [1_000_000.0],
            "circ_mv": [800_000.0],
            "is_suspended": [False],
            "is_st": [False],
        }
    ).write_parquet(drop / "market/daily_bars/year=2024/part.parquet")
    local = LocalParquetProvider(drop)
    win = DateRange(date(2024, 3, 4), date(2024, 3, 4))
    cal = local.calendar(win)
    parts = local.partitions(win, cal)
    assert {p.scope for p in parts} >= {"industry_history", "industry_snapshots"}
    for part in parts:
        if part.scope == "industry_history":
            fetched_hist = local.fetch(part, win)["industry_history"]
            assert len(fetched_hist) == 2
        if part.scope == "industry_snapshots":
            fetched_snaps = local.fetch(part, win)["industry_snapshots"]
            assert len(fetched_snaps) == 3
    local.close()

    # Merge snapshots check: idempotent.
    assert_frame_equal(merge_industry_snapshots(snaps, snaps), snaps)
