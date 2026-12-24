"""BaoStock daily trade evidence must survive validation and checkpoint resume."""

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from quant_engine.config import initialize_workspace
from quant_engine.data.base import (
    DEFAULT_ETF_SYNC_CODES,
    INDICES,
    DateRange,
    Partition,
    Row,
)
from quant_engine.data.etl import IncrementalETL
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.sync_errors import MarketValidationError, ValidationCode

_WINDOW = DateRange(date(2024, 6, 12), date(2024, 7, 1))
_TARGET = Partition("stock", "002087.SZ")


def _history() -> list[Row]:
    # Only the conflicting day needs exact source prices and quantities.
    base: Row = {
        "open": "0.16",
        "high": "0.16",
        "low": "0.16",
        "close": "0.16",
        "preclose": "0.16",
        "volume": "1000",
        "amount": "160",
        "tradestatus": "1",
        "isST": "0",
    }
    return [
        dict(base, date="2024-06-12", high="0.17", close="0.17"),
        dict(
            base,
            date="2024-06-13",
            tradestatus="0",
            open="0.17",
            high="0.18",
            preclose="0.17",
            volume="20061549",
            amount="3286917.84",
            turn="2.4596",
        ),
        dict(base, date="2024-06-14"),
        dict(base, date="2024-06-28", tradestatus="0", volume="", amount=""),
    ]


class _RecordedBaoStock(BaoStockProvider):
    def __init__(self) -> None:
        super().__init__()
        self.history = _history()
        self.calls: list[str] = []

    def _query(self, api: str, **params: str | int) -> list[Row]:
        self.calls.append(api)
        if api == "query_adjust_factor":
            return [{"dividOperateDate": "2024-01-01", "backAdjustFactor": "2.364799"}]
        assert api == "query_history_k_data_plus" and params["adjustflag"] == "3"
        return self.history


@pytest.mark.parametrize("blank", ["", "0"])
def test_trade_evidence_and_actual_suspension(blank: str) -> None:
    provider = _RecordedBaoStock()
    provider.history[-1].update(volume=blank, amount=blank)
    bars = provider.fetch(_TARGET, _WINDOW)["daily_bars"]
    assert [row["is_suspended"] for row in bars] == [False, False, False, True]
    assert bars[1]["volume"] == 20_061_549 and bars[1]["amount"] == 3_286_917.84
    assert bars[1]["turnover_rate"] == 2.4596
    assert bars[1]["adj_factor"] == 2.364799


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"open": "0.19"}, ValidationCode.PRICE),
        ({"low": "nan"}, ValidationCode.PRICE),
        ({"amount": "0"}, ValidationCode.UNITS),
        ({"volume": ""}, ValidationCode.UNITS),
        ({"volume": "-1"}, ValidationCode.UNITS),
        ({"amount": "inf"}, ValidationCode.UNITS),
        ({"amount": "328691784"}, ValidationCode.UNITS),
        ({"preclose": "0.16"}, ValidationCode.ADJUSTMENT),
    ],
)
def test_conflicting_trade_requires_valid_prices_units_and_continuity(
    override: Row, code: ValidationCode
) -> None:
    provider = _RecordedBaoStock()
    provider.history[1].update(override)
    with pytest.raises(MarketValidationError) as error:
        provider.fetch(Partition("stock", "600000.SH"), _WINDOW)
    assert error.value.code == code
    assert "600000.SH on 2024-06-13" in str(error.value)


def test_baostock_resume_reuses_done_parts_and_stages_history(
    workspace: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Sample(_RecordedBaoStock):
        def _query(self, api: str, **params: str | int) -> list[Row]:
            dates = (
                "2024-06-12",
                "2024-06-13",
                "2024-06-14",
                "2024-06-28",
                "2024-07-01",
            )
            if api == "query_trade_dates":
                return [{"calendar_date": d, "is_trading_day": "1"} for d in dates]
            if api == "query_stock_industry":
                return []
            if api == "query_stock_basic":
                return [
                    {
                        "code": code,
                        "code_name": "sample",
                        "type": "1",
                        "ipoDate": "2007-01-01",
                        "outDate": "2024-07-01" if code == "sz.002087" else "",
                    }
                    for code in ("sz.000001", "sz.002087")
                ]
            if api == "query_history_k_data_plus" and params["code"] == "sz.000001":
                return [_history()[0]]
            if api == "query_history_k_data_plus" and params["code"] != "sz.002087":
                return [
                    {
                        "date": d,
                        "open": "1",
                        "high": "1",
                        "low": "1",
                        "close": "1",
                        "amount": "1",
                        "pctChg": "0",
                    }
                    for d in dates
                ]
            return super()._query(api, **params)

    config = initialize_workspace()
    etl = IncrementalETL(config, batch_parts=1)
    source = Sample()
    # Without evidence on June 13 the adjusted reference really is discontinuous.
    source.history[1].update(volume="", amount="")
    first = etl.sync(_WINDOW, source)
    assert first.status == "PARTIAL"
    assert first.failures == ((_TARGET, ValidationCode.ADJUSTMENT),)
    done = etl._checkpoints(first.run_id)
    assert done == {
        Partition("reference", "stocks"),
        Partition("stock", "000001.SZ"),
        *(Partition("index", code) for code in INDICES),
        *(Partition("etf", code) for code in DEFAULT_ETF_SYNC_CODES),
    }
    assert etl.store.read("daily_bars").is_empty()

    # Retrying a different bad reference must not advance the checkpoint or publish.
    retry = _RecordedBaoStock()
    retry.history[2]["preclose"] = "0.18"
    second = etl.sync(_WINDOW, retry, run_id=first.run_id)
    assert second.status == "PARTIAL" and second.failures == first.failures
    assert etl._checkpoints(first.run_id) == done
    assert etl.store.read("daily_bars").is_empty()

    # A fresh provider has no calendar, reference or index responses to re-fetch.
    resumed = _RecordedBaoStock()
    last = IncrementalETL(config).sync(_WINDOW, resumed, run_id=first.run_id)
    assert last.status == "REVIEW_REQUIRED" and last.run_id == first.run_id
    assert resumed.calls == ["query_adjust_factor", "query_history_k_data_plus"]
    assert etl._checkpoints(first.run_id) == done | {_TARGET}
    assert etl.store.read("daily_bars").is_empty()
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(workspace / "verified-source"))
    etl = IncrementalETL(initialize_workspace())
    assert etl.sync(_WINDOW, Sample()).status == "DONE"
    target = pl.col("ts_code") == _TARGET.key
    assert etl.store.read("stock_basic").filter(target)["is_delisted"].item()
    published = etl.store.read("daily_bars").sort("trade_date")
    assert published.filter(~target)["volume"].to_list() == [1000, 0, 0, 0, 0]
    bars = published.filter(target)
    assert bars["trade_date"].to_list() == [date(2024, 6, d) for d in (12, 13, 14, 28)]
    assert bars["is_suspended"].to_list() == [False, False, False, True]
    assert bars["volume"].to_list() == [1000, 20_061_549, 1000, 0]
    assert bars["close"].to_list() == [0.17, 0.16, 0.16, 0.16]
    assert bars["amount"].to_list() == [160, 3_286_917.84, 160, 0]
    assert bars["adj_factor"].to_list() == [2.364799] * 4
