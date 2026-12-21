"""Index AKShare fallback and strictly-guarded BaoStock ex-rights reconciliation."""

from datetime import date
from pathlib import Path

import pytest

from quant_engine.config import initialize_workspace
from quant_engine.data.ashare_rules import validate_adjustment_continuity
from quant_engine.data.base import Batch, DateRange, Partition, ProviderError, Row
from quant_engine.data.etl import IncrementalETL
from quant_engine.data.providers._bao_units import reconcile_ex_discontinuities
from quant_engine.data.providers._worker import AdapterWorker
from quant_engine.data.providers.akshare import AKShareIndexProvider
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.sync_errors import MarketValidationError


def _raw_bar(
    day: str,
    close: float,
    preclose: float,
    *,
    opening: float | None = None,
    high: float | None = None,
    low: float | None = None,
    volume: int = 100_000,
    amount: float | None = None,
    tradestatus: str = "1",
) -> Row:
    op = close if opening is None else opening
    hi = max(op, close) if high is None else high
    lo = min(op, close) if low is None else low
    amt = close * volume if amount is None else amount
    return {
        "date": day,
        "open": op,
        "high": hi,
        "low": lo,
        "close": close,
        "preclose": preclose,
        "volume": volume,
        "amount": amt,
        "turn": 1.0,
        "tradestatus": tradestatus,
        "isST": "0",
        "peTTM": 15.0,
    }


class _StubWorker(AdapterWorker):
    def __init__(self, handler: object) -> None:
        self._handler = handler

    def close(self) -> None:
        return None

    def terminate(self) -> None:
        return None

    def query(self, api: str, **params: str | int) -> list[Row]:
        assert callable(self._handler)
        result: list[Row] = self._handler(api, **params)
        return result


class _StockSource(BaoStockProvider):
    def __init__(
        self,
        actions: list[Row],
        bars: list[Row],
        *,
        code: str = "sz.002166",
    ) -> None:
        super().__init__()
        self._actions = actions
        self._bars_data = bars
        self._code = code

    def _query(self, api: str, **params: str | int) -> list[Row]:
        if api == "query_adjust_factor":
            return [
                a
                for a in self._actions
                if str(a["dividOperateDate"]) <= str(params["end_date"])
            ]
        if api == "query_trade_dates":
            return [
                {"calendar_date": r["date"], "is_trading_day": "1"}
                for r in self._bars_data
            ]
        if api == "query_stock_industry":
            return []
        if api == "query_stock_basic":
            return [
                {
                    "code": self._code,
                    "type": "1",
                    "code_name": "sample",
                    "ipoDate": "2010-01-01",
                    "outDate": "",
                }
            ]
        assert api == "query_history_k_data_plus"
        return [
            r
            for r in self._bars_data
            if str(params["start_date"]) <= str(r["date"]) <= str(params["end_date"])
        ]


def test_index_partial_missing_falls_back_to_akshare_and_filters_holidays(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def bao_handler(api: str, **params: str | int) -> list[Row]:
        assert api == "query_history_k_data_plus"
        return [
            {
                "date": "2018-06-15",
                "open": 6000.0,
                "high": 6050.0,
                "low": 5950.0,
                "close": 5928.0,
                "pctChg": -1.0,
                "amount": 1.0e11,
            }
        ]

    def ak_handler(api: str, **params: str | int) -> list[Row]:
        assert api == "index_hist_csindex" and params["symbol"] == "000852"
        return [
            {
                "指数代码": "000852",
                "日期": "2018-06-15",
                "开盘": 6000.0,
                "最高": 6050.0,
                "最低": 5950.0,
                "收盘": 5928.0,
                "涨跌幅": -1.0,
                "成交金额": 1000.0,
            },
            {
                "指数代码": "000852",
                "日期": "2018-06-18",
                "开盘": float("nan"),
                "最高": float("nan"),
                "最低": float("nan"),
                "收盘": 5928.07,
                "涨跌幅": 0.0,
                "成交金额": 0.0,
            },
            {
                "指数代码": "000852",
                "日期": "2018-06-19",
                "开盘": 5900.0,
                "最高": 5920.0,
                "最低": 5700.0,
                "收盘": 5720.0,
                "涨跌幅": -3.5,
                "成交金额": 1200.0,
            },
        ]

    bao_worker = _StubWorker(bao_handler)
    ak_provider = AKShareIndexProvider(_StubWorker(ak_handler))
    source = BaoStockProvider(bao_worker, index_source=ak_provider)
    monkeypatch.setattr(source._bucket, "acquire", lambda: None)
    monkeypatch.setattr(ak_provider._bucket, "acquire", lambda: None)

    window = DateRange(date(2018, 6, 15), date(2018, 6, 19))
    sessions = frozenset({date(2018, 6, 15), date(2018, 6, 19)})
    fetched = IncrementalETL._fetch(
        source, Partition("index", "000852.SH"), window, sessions
    )
    assert fetched.error is None
    assert fetched.data is not None
    assert [r["trade_date"] for r in fetched.data["index_daily"]] == [
        "2018-06-15",
        "2018-06-19",
    ]
    assert "BAOSTOCK_INDEX_AKSHARE_FALLBACK 000852.SH" in caplog.text


def test_index_empty_falls_back_in_provider_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bao_worker = _StubWorker(lambda api, **params: [])
    ak_provider = AKShareIndexProvider(
        _StubWorker(
            lambda api, **params: [
                {
                    "指数代码": "000852",
                    "日期": "2011-01-04",
                    "开盘": 5179.36,
                    "最高": 5230.74,
                    "最低": 5160.53,
                    "收盘": 5230.74,
                    "涨跌幅": 1.46,
                    "成交金额": 389.64,
                }
            ]
        )
    )
    source = BaoStockProvider(bao_worker, index_source=ak_provider)
    monkeypatch.setattr(source._bucket, "acquire", lambda: None)
    monkeypatch.setattr(ak_provider._bucket, "acquire", lambda: None)

    day = date(2011, 1, 4)
    batch = source.fetch(Partition("index", "000852.SH"), DateRange(day, day))
    assert batch["index_daily"][0]["index_code"] == "000852.SH"
    assert batch["index_daily"][0]["close"] == pytest.approx(5230.74)


def test_index_fallback_still_fails_if_fallback_also_missing_session() -> None:
    class _Incomplete(BaoStockProvider):
        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            return {
                "index_daily": [
                    {
                        "index_code": "000852.SH",
                        "trade_date": "2018-06-15",
                        "open": 6000.0,
                        "high": 6050.0,
                        "low": 5950.0,
                        "close": 5928.0,
                        "pct_chg": -1.0,
                        "amount": 1.0e11,
                    }
                ]
            }

        def fetch_index_fallback(
            self, partition: Partition, window: DateRange
        ) -> Batch | None:
            return self.fetch(partition, window)

    window = DateRange(date(2018, 6, 15), date(2018, 6, 19))
    sessions = frozenset({date(2018, 6, 15), date(2018, 6, 19)})
    fetched = IncrementalETL._fetch(
        _Incomplete(), Partition("index", "000852.SH"), window, sessions
    )
    assert fetched.error == "SYNC_FETCH_FAILED"


def test_pattern_a_late_factor_one_day_and_seven_days(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Like 002166.SZ: ex-rights on 2019-04-17, factor dated 2019-04-18 (+1 day).
    actions_2166: list[Row] = [
        {
            "dividOperateDate": "2018-06-13",
            "foreAdjustFactor": "0.791708",
            "backAdjustFactor": "6.077332",
        },
        {
            "dividOperateDate": "2019-04-18",
            "foreAdjustFactor": "0.922749",
            "backAdjustFactor": "7.083236",
        },
    ]
    bars_2166 = [
        _raw_bar("2019-04-11", 10.14, 10.14),
        _raw_bar("2019-04-16", 10.14, 10.14, volume=0, amount=0, tradestatus="0"),
        _raw_bar("2019-04-17", 9.57, 8.70),
        _raw_bar("2019-04-18", 10.53, 9.57),
    ]
    source_2166 = _StockSource(actions_2166, bars_2166, code="sz.002166")
    out = source_2166.fetch(
        Partition("stock", "002166.SZ"),
        DateRange(date(2019, 4, 11), date(2019, 4, 18)),
    )["daily_bars"]
    assert [r["adj_factor"] for r in out] == pytest.approx(
        [6.077332, 6.077332, 7.083236, 7.083236]
    )
    assert "BAOSTOCK_LATE_EX_FACTOR_ALIGNED 002166.SZ 2019-04-17 -> 2019-04-18" in (
        caplog.text
    )

    # Like 002466.SZ: ex-rights on 2019-12-26, factor dated 2020-01-02 (+7 days).
    actions_2466: list[Row] = [
        {
            "dividOperateDate": "2019-06-19",
            "foreAdjustFactor": "0.775574",
            "backAdjustFactor": "6.523621",
        },
        {
            "dividOperateDate": "2020-01-02",
            "foreAdjustFactor": "0.921807",
            "backAdjustFactor": "7.753637",
        },
    ]
    bars_2466 = [
        _raw_bar("2019-12-19", 29.06, 29.06),
        _raw_bar("2019-12-25", 29.06, 29.06, volume=0, amount=0, tradestatus="0"),
        _raw_bar("2019-12-26", 26.90, 24.45),
        _raw_bar("2019-12-27", 28.47, 26.90),
        _raw_bar("2020-01-02", 29.50, 28.47),
    ]
    source_2466 = _StockSource(actions_2466, bars_2466, code="sz.002466")
    out2 = source_2466.fetch(
        Partition("stock", "002466.SZ"),
        DateRange(date(2019, 12, 19), date(2020, 1, 2)),
    )["daily_bars"]
    assert [r["adj_factor"] for r in out2] == pytest.approx(
        [6.523621, 6.523621, 7.753637, 7.753637, 7.753637]
    )


def test_pattern_b_recoded_first_action_anchors_prefix(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Like 001914.SZ: dividend on 2019-06-06 (10.80 -> 10.50) at first action date.
    actions: list[Row] = [
        {
            "dividOperateDate": "2019-06-06",
            "foreAdjustFactor": "0.913520",
            "backAdjustFactor": "6.411102",
        }
    ]
    bars = [
        _raw_bar("2019-06-05", 10.80, 10.79),
        _raw_bar("2019-06-06", 9.96, 10.50),
        _raw_bar("2019-06-10", 10.20, 9.96),
    ]
    source = _StockSource(actions, bars, code="sz.001914")
    out = source.fetch(
        Partition("stock", "001914.SZ"),
        DateRange(date(2019, 6, 5), date(2019, 6, 10)),
    )["daily_bars"]
    expected_prefix = 6.411102 * (10.50 / 10.80)
    assert out[0]["adj_factor"] == pytest.approx(expected_prefix)
    assert out[1]["adj_factor"] == pytest.approx(6.411102)
    assert out[2]["adj_factor"] == pytest.approx(6.411102)
    validate_adjustment_continuity(out[0], out[1])
    assert "BAOSTOCK_PRE_FIRST_FACTOR_ANCHORED 001914.SZ 2019-06-06" in caplog.text


def test_pattern_c_and_b_combined_like_001872_anchors_prefix_and_publishes(
    workspace: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    del workspace
    actions: list[Row] = [
        {
            "dividOperateDate": "2018-12-26",
            "foreAdjustFactor": "0.802161",
            "backAdjustFactor": "3.526478",
        }
    ]
    bars = [
        _raw_bar("2017-11-17", 24.14, 24.14),
        _raw_bar("2018-07-09", 22.82, 22.82, volume=0, amount=0, tradestatus="0"),
        _raw_bar("2018-07-10", 21.33, 22.82),
        _raw_bar("2018-12-19", 16.72, 21.33),
        _raw_bar("2018-12-20", 16.46, 16.72),
        _raw_bar("2018-12-26", 16.54, 16.46),
        _raw_bar("2020-01-03", 15.00, 16.54),
    ]
    source = _StockSource(actions, bars, code="sz.001872")
    out = source.fetch(
        Partition("stock", "001872.SZ"),
        DateRange(date(2017, 11, 17), date(2020, 1, 3)),
    )["daily_bars"]
    assert out[-1]["adj_factor"] == pytest.approx(3.526478)
    assert out[-2]["adj_factor"] == pytest.approx(3.526478)
    assert out[2]["adj_factor"] == pytest.approx(3.526478)
    assert out[0]["adj_factor"] == pytest.approx(3.526478 * (22.82 / 24.14))
    assert "BAOSTOCK_MISSING_EX_FACTOR_REPAIRED 001872.SZ 2018-07-10" in caplog.text
    assert "BAOSTOCK_PRE_FIRST_FACTOR_ANCHORED 001872.SZ 2018-12-26" in caplog.text


def test_pattern_c_post_first_action_uncorroborated_break_still_rejected() -> None:
    actions: list[Row] = [
        {
            "dividOperateDate": "2020-01-01",
            "foreAdjustFactor": "0.9",
            "backAdjustFactor": "2.0",
        }
    ]
    bars = [
        _raw_bar("2020-06-16", 10.0, 10.0),
        _raw_bar("2020-06-17", 8.2, 8.0),
    ]
    source = _StockSource(actions, bars, code="sz.000001")
    with pytest.raises(MarketValidationError):
        source.fetch(
            Partition("stock", "000001.SZ"),
            DateRange(date(2020, 6, 16), date(2020, 6, 17)),
        )


def test_pattern_c_with_left_anchor_not_repaired() -> None:
    actions: list[Row] = [
        {
            "dividOperateDate": "2020-12-26",
            "foreAdjustFactor": "0.9",
            "backAdjustFactor": "2.0",
        }
    ]
    bars: list[Row] = [
        {
            **_raw_bar("2020-06-16", 10.0, 10.0),
            "ts_code": "000001.SZ",
            "trade_date": "2020-06-16",
            "pre_close": 10.0,
            "is_suspended": False,
            "adj_factor": 1.0,
        },
        {
            **_raw_bar("2020-06-17", 8.2, 8.0),
            "ts_code": "000001.SZ",
            "trade_date": "2020-06-17",
            "pre_close": 8.0,
            "is_suspended": False,
            "adj_factor": 1.0,
        },
    ]
    reconcile_ex_discontinuities(
        "000001.SZ",
        bars,
        actions,
        [1.0, 1.0],
        has_left_anchor=True,
    )
    assert bars[0]["adj_factor"] == 1.0
    assert bars[1]["adj_factor"] == 1.0


@pytest.mark.parametrize(
    "case",
    ["upward-gap", "extreme-ratio", "corrupt-volume", "empty-actions"],
)
def test_reconcile_ex_discontinuities_fails_closed(case: str) -> None:
    actions: list[Row] = (
        []
        if case == "empty-actions"
        else [
            {
                "dividOperateDate": "2019-01-01",
                "foreAdjustFactor": "0.9",
                "backAdjustFactor": "2.0",
            }
        ]
    )
    bars = [
        _raw_bar("2019-06-16", 10.0, 10.0),
        _raw_bar("2019-06-17", 10.0, 15.0)
        if case == "upward-gap"
        else _raw_bar("2019-06-17", 1.5, 1.5)
        if case == "extreme-ratio"
        else _raw_bar("2019-06-17", 8.2, 8.0, amount=10.0)
        if case == "corrupt-volume"
        else _raw_bar("2019-06-17", 8.2, 8.0),
    ]
    source = _StockSource(actions, bars, code="sz.000001")
    with pytest.raises((MarketValidationError, ProviderError)):
        source.fetch(
            Partition("stock", "000001.SZ"),
            DateRange(date(2019, 6, 16), date(2019, 6, 17)),
        )


def test_etl_sync_completes_with_index_fallback_and_keeps_snapshot_clean(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    day1 = date(2018, 6, 15)
    day2 = date(2018, 6, 19)

    class _SyncSource(_StockSource):
        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            if partition.scope == "index":
                return {
                    "index_daily": [
                        {
                            "index_code": partition.key,
                            "trade_date": day1.isoformat(),
                            "open": 3000.0,
                            "high": 3010.0,
                            "low": 2990.0,
                            "close": 3000.0,
                            "pct_chg": 0.0,
                            "amount": 1.0e11,
                        }
                    ]
                }
            return super().fetch(partition, window)

        def fetch_index_fallback(
            self, partition: Partition, window: DateRange
        ) -> Batch | None:
            return {
                "index_daily": [
                    {
                        "index_code": partition.key,
                        "trade_date": day1.isoformat(),
                        "open": 3000.0,
                        "high": 3010.0,
                        "low": 2990.0,
                        "close": 3000.0,
                        "pct_chg": 0.0,
                        "amount": 1.0e11,
                    },
                    {
                        "index_code": partition.key,
                        "trade_date": "2018-06-18",
                        "open": None,
                        "high": None,
                        "low": None,
                        "close": 3000.0,
                        "pct_chg": 0.0,
                        "amount": 0.0,
                    },
                    {
                        "index_code": partition.key,
                        "trade_date": day2.isoformat(),
                        "open": 2990.0,
                        "high": 3000.0,
                        "low": 2950.0,
                        "close": 2960.0,
                        "pct_chg": -1.33,
                        "amount": 1.1e11,
                    },
                ]
            }

    del monkeypatch
    bars = [
        _raw_bar(day1.isoformat(), 10.0, 10.0),
        _raw_bar(day2.isoformat(), 10.1, 10.0),
    ]
    source = _SyncSource([], bars, code="sz.000001")
    result = etl.sync(DateRange(day1, day2), source)
    assert result.status == "DONE"
    idx = etl.store.read("index_daily")
    assert sorted(idx["trade_date"].unique().to_list()) == [day1, day2]
