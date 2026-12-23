"""Unit and PIT safety tests for AKShare quasi-PIT financial sync."""

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from quant_engine.data.base import Row
from quant_engine.data.financial_sync import (
    normalize_akshare_financial_quarter,
    quarter_ends_between,
    sync_akshare_financials,
)
from quant_engine.data.pit import join_financial_asof
from quant_engine.data.store import ParquetStore


class _StubAdapterWorker:
    def __init__(self, responses: dict[tuple[str, str], list[Row]]) -> None:
        self._responses = responses
        self.calls: list[tuple[str, dict[str, str | int]]] = []
        self.closed = False

    def query(self, api: str, **params: str | int) -> list[Row]:
        self.calls.append((api, params))
        return self._responses.get((api, str(params.get("date", ""))), [])

    def close(self) -> None:
        self.closed = True


def test_quarter_ends_between() -> None:
    assert quarter_ends_between(date(2024, 1, 1), date(2024, 10, 1)) == [
        date(2024, 3, 31),
        date(2024, 6, 30),
        date(2024, 9, 30),
    ]
    with pytest.raises(ValueError, match="precedes"):
        quarter_ends_between(date(2025, 1, 1), date(2024, 1, 1))


def test_normalize_akshare_financial_quarter_exact_and_fallback() -> None:
    yjbb: list[Row] = [
        {
            "股票代码": "600519",
            "净利润-净利润": 240.0,
            "净资产收益率": 9.0,
            "每股经营现金流量": 5.0,
            "每股净资产": 25.0,
            "每股收益": 2.5,
            "营业总收入-同比增长": 18.0,
            "净利润-同比增长": 16.0,
            "销售毛利率": 92.0,
        },
        {
            "股票代码": "000001",
            "净利润-净利润": 100.0,
            "净资产收益率": 3.0,
            "每股经营现金流量": 10.0,
            "每股净资产": 10.0,
            "每股收益": 0.5,
            "营业总收入-同比增长": -2.0,
            "净利润-同比增长": 1.0,
            "销售毛利率": 40.0,
        },
        # BSE/NEEQ code must be excluded
        {
            "股票代码": "830799",
            "净利润-净利润": 1.0,
            "净资产收益率": 5.0,
        },
        # Loss-making stock must NOT receive a positive clipped ocf_to_eps score
        {
            "股票代码": "000002",
            "净利润-净利润": -1.0,
            "净资产收益率": -2.0,
            "每股经营现金流量": 0.2,
            "每股净资产": 5.0,
            "每股收益": -0.05,
        },
    ]
    yysj: list[Row] = [
        {"股票代码": "600519", "实际披露时间": "2024-04-27"},
        # Bogus future/restated lag > 240d must fall back to statutory deadline
        {"股票代码": "000001", "实际披露时间": "2025-04-20"},
    ]
    rows, exact_n, fallback_n = normalize_akshare_financial_quarter(
        yjbb, yysj, date(2024, 3, 31)
    )
    assert exact_n == 1
    assert fallback_n == 2
    assert [r["ts_code"] for r in rows] == ["000001.SZ", "000002.SZ", "600519.SH"]

    moutai = rows[2]
    assert moutai["ann_date"] == "2024-04-27"
    assert moutai["roe_ann"] == pytest.approx(36.0)
    assert moutai["ocf_to_bv"] == pytest.approx(0.2)
    assert moutai["ocf_to_eps"] == pytest.approx(2.0)

    vanke = rows[1]
    assert vanke["ocf_to_eps"] is None

    pingan = rows[0]
    assert pingan["ann_date"] is None
    assert pingan["ocf_to_eps"] == pytest.approx(5.0)  # clipped at 5.0


def test_sync_akshare_financials_writes_pit_and_respects_asof(tmp_path: Path) -> None:
    store = ParquetStore(tmp_path / "data")
    cal_dates = [
        date(2024, 4, 26),
        date(2024, 4, 29),
        date(2024, 4, 30),
        date(2024, 5, 6),
        date(2024, 5, 7),
    ]
    store.write("trade_calendar", pl.DataFrame({"trade_date": cal_dates}))
    worker = _StubAdapterWorker(
        {
            ("stock_yjbb_em", "20240331"): [
                {
                    "股票代码": "600519",
                    "净利润-净利润": 240.0,
                    "净资产收益率": 9.0,
                    "每股经营现金流量": 5.0,
                    "每股净资产": 25.0,
                    "每股收益": 2.5,
                    "营业总收入-同比增长": 18.0,
                    "净利润-同比增长": 16.0,
                    "销售毛利率": 92.0,
                },
                {
                    "股票代码": "000001",
                    "净利润-净利润": 100.0,
                    "净资产收益率": 3.0,
                    "每股经营现金流量": 1.0,
                    "每股净资产": 10.0,
                    "每股收益": 0.5,
                    "营业总收入-同比增长": 2.0,
                    "净利润-同比增长": 1.0,
                    "销售毛利率": 40.0,
                },
            ],
            ("stock_yysj_em", "20240331"): [
                {"股票代码": "600519", "实际披露时间": "2024-04-26"},
                # missing 000001 -> statutory deadline 2024-05-01 -> 2024-05-06
            ],
        }
    )
    summary = sync_akshare_financials(
        store, start=date(2024, 3, 31), end=date(2024, 3, 31), worker=worker
    )
    assert summary["rows_written"] == 2
    assert summary["exact_ann_rows"] == 1
    assert summary["statutory_fallback_rows"] == 1

    pit = store.read("financial_pit")
    assert set(pit.columns) == set(store.schema("financial_pit").names())
    by_code = {r["ts_code"]: r for r in pit.iter_rows(named=True)}
    assert by_code["600519.SH"]["effective_date"] == date(2024, 4, 29)
    assert by_code["600519.SH"]["is_statutory_fallback"] is False
    assert by_code["000001.SZ"]["effective_date"] == date(2024, 5, 6)
    assert by_code["000001.SZ"]["is_statutory_fallback"] is True

    # Zero-lookahead join_asof check
    daily = pl.DataFrame(
        {
            "ts_code": ["600519.SH", "600519.SH", "000001.SZ", "000001.SZ"],
            "trade_date": [
                date(2024, 4, 26),
                date(2024, 4, 29),
                date(2024, 4, 30),
                date(2024, 5, 6),
            ],
        }
    )
    joined = join_financial_asof(daily, pit).sort(["ts_code", "trade_date"])
    vals = {
        (r["ts_code"], r["trade_date"]): r["roe_ann"]
        for r in joined.iter_rows(named=True)
    }
    assert vals[("600519.SH", date(2024, 4, 26))] is None
    assert vals[("600519.SH", date(2024, 4, 29))] == pytest.approx(36.0)
    assert vals[("000001.SZ", date(2024, 4, 30))] is None
    assert vals[("000001.SZ", date(2024, 5, 6))] == pytest.approx(12.0)


def test_legacy_financial_pit_schema_auto_upgrades(tmp_path: Path) -> None:
    store = ParquetStore(tmp_path / "data")
    legacy_cols = [
        "ts_code",
        "report_type",
        "report_period",
        "ann_date",
        "effective_date",
        "is_statutory_fallback",
        "net_profit_ttm",
        "net_profit_cum",
        "net_profit_cum_ly",
        "equity_begin",
        "equity_end",
    ]
    full_schema = store.schema("financial_pit")
    legacy = pl.DataFrame(
        {
            "ts_code": ["600000.SH"],
            "report_type": ["Q1"],
            "report_period": [date(2024, 3, 31)],
            "ann_date": [date(2024, 4, 25)],
            "effective_date": [date(2024, 4, 26)],
            "is_statutory_fallback": [False],
            "net_profit_ttm": [100.0],
            "net_profit_cum": [25.0],
            "net_profit_cum_ly": [20.0],
            "equity_begin": [1000.0],
            "equity_end": [1025.0],
        },
        schema={k: full_schema[k] for k in legacy_cols},
    )
    path = tmp_path / "data" / "fundamental" / "financial_pit.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_parquet(path, metadata={"schema_version": "1"})
    loaded = store.read("financial_pit")
    assert set(loaded.columns) == set(full_schema.names())
    assert loaded["roe_ann"][0] is None


def test_sync_akshare_financials_rejects_concurrent_sync_writer(
    tmp_path: Path,
) -> None:
    from quant_engine.data.sync_state import sync_writer

    store = ParquetStore(tmp_path / "data")
    store.write(
        "trade_calendar",
        pl.DataFrame({"trade_date": [date(2024, 4, 29), date(2024, 5, 6)]}),
    )
    worker = _StubAdapterWorker({})
    with sync_writer(store._data_dir) as acquired:
        assert acquired is True
        with pytest.raises(RuntimeError, match="Another sync writer"):
            sync_akshare_financials(
                store,
                start=date(2024, 3, 31),
                end=date(2024, 3, 31),
                worker=worker,
            )


def test_sync_akshare_financials_updates_provenance_and_coverage_warning(
    tmp_path: Path,
) -> None:
    from quant_engine.api.routes.data import _coverage
    from quant_engine.db.sqlite import initialize_database

    store = ParquetStore(tmp_path / "data")
    store.write(
        "trade_calendar",
        pl.DataFrame(
            {
                "trade_date": [
                    date(2024, 4, 26),
                    date(2024, 4, 29),
                    date(2024, 4, 30),
                    date(2024, 5, 6),
                    date(2024, 5, 7),
                ]
            }
        ),
    )
    db_path = tmp_path / "workspace.db"
    initialize_database(db_path)

    worker = _StubAdapterWorker(
        {
            ("stock_yjbb_em", "20240331"): [
                {
                    "股票代码": "600519",
                    "净利润-净利润": 100.0,
                    "净资产收益率": 9.0,
                    "每股经营现金流": 10.0,
                    "每股净资产": 100.0,
                    "营业总收入-同比增长": 10.0,
                    "净利润-同比增长": 12.0,
                    "销售毛利率": 90.0,
                },
                {
                    "股票代码": "000001",
                    "净利润-净利润": 50.0,
                    "净资产收益率": 3.0,
                    "每股经营现金流": 2.0,
                    "每股净资产": 20.0,
                    "营业总收入-同比增长": 2.0,
                    "净利润-同比增长": 1.0,
                    "销售毛利率": 40.0,
                },
            ],
            ("stock_yysj_em", "20240331"): [
                {"股票代码": "600519", "实际披露时间": "2024-04-26"},
            ],
        }
    )
    summary = sync_akshare_financials(
        store,
        start=date(2024, 3, 31),
        end=date(2024, 3, 31),
        worker=worker,
        database_path=db_path,
    )
    assert summary["pit_mode"] == "STATUTORY_FALLBACK"
    assert summary["quasi_pit"] is True

    coverage = _coverage(store, db_path)
    fin = coverage["financial_pit"]
    assert isinstance(fin, dict)
    assert fin["pit_mode"] == "STATUTORY_FALLBACK"
    warnings = coverage["warnings"]
    assert isinstance(warnings, list)
    assert any(w["code"] == "QUASI_PIT_FINANCIALS" for w in warnings)

    # Unrelated generation update preserves quasi-PIT metadata.
    store.write("stock_basic", pl.DataFrame(schema=store.schema("stock_basic")))
    coverage_after = _coverage(store, db_path)
    warnings_after = coverage_after["warnings"]
    assert isinstance(warnings_after, list)
    assert any(w["code"] == "QUASI_PIT_FINANCIALS" for w in warnings_after)

    # Rewriting financial_pit without quasi-PIT metadata clears the warning.
    store.write("financial_pit", store.read("financial_pit"))
    coverage_cleared = _coverage(store, db_path)
    warnings_cleared = coverage_cleared["warnings"]
    assert isinstance(warnings_cleared, list)
    assert not any(w["code"] == "QUASI_PIT_FINANCIALS" for w in warnings_cleared)
