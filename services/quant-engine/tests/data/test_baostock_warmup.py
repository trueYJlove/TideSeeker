"""A factor break confined to raw ST observations cannot create a return."""

from datetime import date, timedelta
from pathlib import Path
from time import monotonic, sleep

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.config import initialize_workspace
from quant_engine.data.ashare_rules import complete_daily_bars
from quant_engine.data.base import DEFAULT_ETF_SYNC_CODES, DateRange, Partition, Row
from quant_engine.data.etl import IncrementalETL
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.sync_errors import MarketValidationError, ValidationCode
from quant_engine.local_api import create_app

_WINDOW = DateRange(date(2023, 1, 5), date(2026, 1, 5))
_TARGET = Partition("stock", "600321.SH")


def _history() -> list[Row]:
    # The two observed October prices agree across the factor break. A synthetic
    # bridge replaces the uneventful days before the two observed January bars.
    return [
        {
            "date": day,
            "open": opening,
            "high": high,
            "low": low,
            "close": close,
            "preclose": pre_close,
            "volume": volume,
            "amount": amount,
            "tradestatus": "1",
            "isST": "0",
            "peTTM": "-20",
        }
        for day, opening, high, low, close, pre_close, volume, amount in (
            ("2022-10-21", 1.82, 1.83, 1.81, 1.81, 1.81, 5879100, 10685888),
            ("2022-10-24", 1.82, 1.82, 1.75, 1.75, 1.81, 13772500, 24603663),
            ("2023-01-03", 1.75, 1.83, 1.75, 1.83, 1.75, 1000, 1800),
            ("2023-01-04", 1.83, 1.87, 1.81, 1.85, 1.83, 16657000, 30716332),
            ("2023-01-05", 1.86, 1.87, 1.84, 1.84, 1.85, 7392601, 13664120.84),
        )
    ]


class _Recorded(BaoStockProvider):
    def __init__(self) -> None:
        super().__init__()
        self.history = _history()
        self.actions: list[Row] = [
            {"dividOperateDate": "2021-01-01", "backAdjustFactor": "6.042542"},
            {"dividOperateDate": "2022-10-24", "backAdjustFactor": "7.855290"},
        ]
        self.calls: list[str] = []

    def _query(self, api: str, **params: str | int) -> list[Row]:
        self.calls.append(api)
        if api == "query_adjust_factor":
            return self.actions
        if api == "query_trade_dates":
            return [
                {"calendar_date": r["date"], "is_trading_day": "1"}
                for r in self.history
            ]
        if api == "query_stock_industry":
            return []
        if api == "query_stock_basic":
            return [
                {
                    "code": "sh.600321",
                    "type": "1",
                    "code_name": "sample",
                    "ipoDate": "2001-05-24",
                    "outDate": "2024-06-27",
                }
            ]
        assert api == "query_history_k_data_plus" and params["adjustflag"] == "3"
        if "tradestatus" not in str(params["fields"]):
            return [dict(self.history[-1], pctChg="0")]
        return self.history[::-1]


def test_factor_only_jump_in_st_history_preserves_raw_observations(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = _Recorded()
    bars = source.fetch(_TARGET, _WINDOW)["daily_bars"]
    assert [r["close"] for r in bars] == [1.81, 1.75, 1.83, 1.85, 1.84]
    assert [r["adj_factor"] for r in bars] == [6.042542] + [7.85529] * 4
    assert "BAOSTOCK_WARMUP_FACTOR_BREAK 600321.SH 2022-10-24" in caplog.text


@pytest.mark.parametrize(
    "start",
    [date(2022, 10, 21), date(2022, 10, 24), date(2023, 1, 3)],
    ids=["inside-request", "at-opening", "no-later-warmup-anchor"],
)
def test_affected_publication_still_rejected(start: date) -> None:
    with pytest.raises(MarketValidationError) as error:
        _Recorded().fetch(_TARGET, DateRange(start, _WINDOW.end))
    assert error.value.code == ValidationCode.ADJUSTMENT


@pytest.mark.parametrize(
    ("pos", "change"),
    [
        (0, {"low": 1.82}),
        (1, {"preclose": 1.80}),
        (1, {"volume": 0}),
        (3, {"high": None}),
        (3, {"amount": 0}),
        (4, {"preclose": 1.70}),
        (4, {"preclose": 1.84}),
        (4, {"open": 0}),
        (4, {"tradestatus": "0", "volume": 0, "amount": 0}),
    ],
)
def test_unsupported_warmup_break_fails_closed(pos: int, change: Row) -> None:
    source = _Recorded()
    source.history[pos].update(change)
    with pytest.raises(MarketValidationError):
        source.fetch(Partition("stock", "000001.SZ"), _WINDOW)


def test_second_break_or_missing_opening_rejected() -> None:
    source = _Recorded()
    source.history.pop()
    with pytest.raises(MarketValidationError):
        source.fetch(_TARGET, _WINDOW)
    source = _Recorded()
    source.actions.append(
        {"dividOperateDate": "2023-01-03", "backAdjustFactor": "6.042542"}
    )
    with pytest.raises(MarketValidationError):
        source.fetch(_TARGET, _WINDOW)


def test_resume_through_sync_api_stages_before_market_review(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    blocked = _Recorded()
    blocked.history[1]["preclose"] = 1.80
    first = etl.sync(_WINDOW, blocked)
    assert first.status == "PARTIAL"
    assert first.failures == ((_TARGET, ValidationCode.ADJUSTMENT),)
    done = etl._checkpoints(first.run_id)
    assert len(done) == 4 + len(DEFAULT_ETF_SYNC_CODES)
    assert not (config.data_dir / "CURRENT").exists()

    retry = _Recorded()
    monkeypatch.setattr("quant_engine.api.routes.data._provider", lambda *_: retry)
    with TestClient(
        create_app(8765, "sync-test", config),
        base_url="http://127.0.0.1:8765",
        headers={"X-Session-Token": "sync-test"},
    ) as client:
        payload = {
            "provider": "baostock",
            "start": _WINDOW.start.isoformat(),
            "end": _WINDOW.end.isoformat(),
            "run_id": first.run_id,
        }
        response = client.post("/api/v1/data/sync", json=payload)
        assert response.status_code == 202
        job_id = response.json()["job"]["id"]
        deadline = monotonic() + 10
        while True:
            job = client.get(f"/api/v1/jobs/{job_id}").json()
            if job["status"] not in {"RUNNING", "QUEUED"}:
                break
            assert monotonic() < deadline
            sleep(0.01)
        run = client.get(f"/api/v1/data/sync-runs/{first.run_id}").json()
    assert job["status"] == "SUCCEEDED"
    assert run["status"] == "REVIEW_REQUIRED" and run["id"] == first.run_id
    assert etl._checkpoints(first.run_id) == done | {_TARGET}
    assert retry.calls == ["query_adjust_factor", "query_history_k_data_plus"]
    assert etl.store.read("daily_bars").is_empty()
    assert not (config.data_dir / "CURRENT").exists()
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(workspace / "verified-source"))
    etl = IncrementalETL(initialize_workspace())
    assert etl.sync(_WINDOW, _Recorded()).status == "DONE"
    bars = etl.store.read("daily_bars")
    assert bars["trade_date"].to_list() == [_WINDOW.start]
    assert bars["close"].item() == 1.84 and bars["adj_factor"].item() == 7.85529
    assert etl.store.read("valuation_daily")["trade_date"].to_list() == [_WINDOW.start]


@pytest.mark.parametrize("conflicting", [True, False])
def test_published_history_is_neither_bypassed_nor_replaced_by_warmup(
    workspace: Path, daily_bars: pl.DataFrame, conflicting: bool
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    prior = daily_bars.head(1).with_columns(
        ts_code=pl.lit(_TARGET.key),
        trade_date=pl.lit(date(2023, 1, 4)),
        open=1.85,
        high=1.85,
        low=1.85,
        close=1.85,
        pre_close=1.85,
        adj_factor=6.042542 if conflicting else 7.85529,
        amount=1850.0,
    )
    etl.store.write("daily_bars", prior, year=2023)
    current = config.data_dir / "CURRENT"
    before = current.read_bytes()
    result = etl.sync(_WINDOW, _Recorded())
    published = etl.store.read("daily_bars").sort("trade_date")
    assert published.head(1).equals(prior)
    if conflicting:
        assert result.status == "PARTIAL"
        assert result.failures == (
            (Partition("publish", "workspace"), ValidationCode.ADJUSTMENT),
        )
        assert published.height == 1 and current.read_bytes() == before
    else:
        assert result.status == "DONE"
        assert published.height == 2 and published["close"].to_list() == [1.85, 1.84]


def test_prebreak_observations_still_count_for_st_inference() -> None:
    source = _Recorded()
    calendar = tuple(_WINDOW.start - timedelta(days=i) for i in reversed(range(60)))
    source.actions = [
        {"dividOperateDate": calendar[30].isoformat(), "backAdjustFactor": "1.3"}
    ]
    source.history = []
    previous = 10.0
    for pos, day in enumerate(calendar):
        price = 10.5 if pos in (1, 3) else 10.0
        source.history.append(
            {
                "date": day.isoformat(),
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "preclose": previous,
                "volume": 1000,
                "amount": price * 1000,
                "tradestatus": "1",
            }
        )
        previous = price
    bars = source.fetch(_TARGET, _WINDOW)["daily_bars"]
    rows, inferred = complete_daily_bars(
        [{"ts_code": _TARGET.key, "board": "MAIN", "list_date": "2001-05-24"}],
        [],
        bars,
        [],
        calendar,
        _WINDOW,
    )
    assert inferred and len(rows) == 1
    assert rows[0]["is_st"] is True and rows[0]["adj_factor"] == 1.3


def test_subsequent_adjustment_in_the_requested_window_must_still_match() -> None:
    source = _Recorded()
    source.actions.append(
        {"dividOperateDate": "2023-01-06", "backAdjustFactor": "15.71058"}
    )
    source.history.append(
        dict(
            source.history[-1],
            date="2023-01-06",
            open=0.92,
            high=0.92,
            low=0.92,
            close=0.92,
            preclose=0.92,
            volume=1000,
            amount=920,
        )
    )
    bars = source.fetch(_TARGET, _WINDOW)["daily_bars"]
    assert bars[-1]["adj_factor"] == 15.71058
    source.history[-1]["preclose"] = 1.84
    with pytest.raises(MarketValidationError, match="2023-01-06"):
        source.fetch(_TARGET, _WINDOW)
