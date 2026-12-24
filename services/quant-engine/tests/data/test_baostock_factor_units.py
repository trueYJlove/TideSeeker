"""Backfill with a recorded BaoStock unit change and an existing newer slice."""

from datetime import date
from pathlib import Path
from time import monotonic, sleep

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.config import initialize_workspace
from quant_engine.data.base import DEFAULT_ETF_SYNC_CODES, DateRange, Partition, Row
from quant_engine.data.etl import IncrementalETL
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.sync_errors import MarketValidationError, ValidationCode
from quant_engine.db.sqlite import transaction
from quant_engine.local_api import create_app

_WINDOW = DateRange(date(2020, 1, 5), date(2023, 1, 5))
_TARGET = Partition("stock", "000001.SZ")
_SCALE = 119.960317 / 99.787353


def _bar(day: str, previous: float, close: float) -> Row:
    return {
        "date": day,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "preclose": previous,
        "volume": 1000,
        "amount": close * 1000,
        "tradestatus": "1",
        "isST": "0",
    }


class _Source(BaoStockProvider):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []
        self.actions: list[Row] = [
            {
                "dividOperateDate": day,
                "foreAdjustFactor": fore,
                "backAdjustFactor": back,
            }
            for day, fore, back in (
                ("2020-05-28", ".781647", "119.960317"),
                ("2020-12-31", ".781647", "99.787353"),
                ("2021-05-14", ".787793", "100.572054"),
                ("2022-07-22", ".801971", "102.382020"),
            )
        ]
        # Recorded close/preclose at both boundaries; synthetic intervening
        # price paths, OHLC and turnover except for the exact 2023-01-05 overlap.
        self.history = [
            _bar("2020-12-30", 19.1, 19.2),
            _bar("2020-12-31", 19.2, 19.34),
            _bar("2021-05-13", 19.34, 23.07),
            _bar("2021-05-14", 22.89, 22.90),
            _bar("2022-07-22", 22.5, 14.32),
            dict(
                _bar("2023-01-05", 14.32, 14.48),
                open=14.4,
                high=14.74,
                low=14.37,
                volume=166542518,
                amount=2417272355.99,
            ),
            _bar("2023-01-06", 14.48, 14.62),
            _bar("2024-01-02", 14.62, 14.6),
            _bar("2024-01-03", 14.6, 14.61),
        ]

    def _query(self, api: str, **params: str | int) -> list[Row]:
        self.calls.append(api)
        if api == "query_adjust_factor":
            return [
                row
                for row in self.actions[::-1]
                if str(row["dividOperateDate"]) <= str(params["end_date"])
            ]
        if api == "query_trade_dates":
            return [
                {"calendar_date": row["date"], "is_trading_day": "1"}
                for row in self.history
            ]
        if api == "query_stock_industry":
            return []
        if api == "query_stock_basic":
            return [
                {
                    "code": "sz.000001",
                    "type": "1",
                    "code_name": "sample",
                    "ipoDate": "1991-01-01",
                    "outDate": "",
                }
            ]
        assert api == "query_history_k_data_plus" and params["adjustflag"] == "3"
        return [
            dict(row, pctChg="0")
            for row in self.history[::-1]
            if str(params["start_date"]) <= str(row["date"]) <= str(params["end_date"])
        ]


def test_prefix_ex_dividend_and_suffix_keep_their_economic_returns() -> None:
    before = _Source().fetch(_TARGET, DateRange(_WINDOW.start, date(2020, 12, 30)))[
        "daily_bars"
    ]
    bars = _Source().fetch(_TARGET, _WINDOW)["daily_bars"]
    assert bars[:1] == before
    assert [r["close"] for r in bars] == [19.2, 19.34, 23.07, 22.9, 14.32, 14.48]
    factors = [r["adj_factor"] for r in bars]
    assert factors == pytest.approx(
        [119.960317] * 3 + [100.572054 * _SCALE] + [102.38202 * _SCALE] * 2
    )
    assert bars[3]["pre_close"] == 22.89


@pytest.mark.parametrize(
    "fault",
    [
        "forward-change",
        "no-forward",
        "duplicate",
        "price-gap",
        "bad-volume",
        "suspended",
        "bad-envelope",
        "second-break",
    ],
)
def test_ambiguous_or_corrupt_evidence_is_not_rebased(fault: str) -> None:
    source = _Source()
    if fault == "forward-change":
        source.actions[1]["foreAdjustFactor"] = "0.65"
    elif fault == "no-forward":
        source.actions[0].pop("foreAdjustFactor")
    elif fault == "duplicate":
        source.actions.append(source.actions[1])
    elif fault == "price-gap":
        source.history[1]["preclose"] = 19.18
    elif fault == "bad-volume":
        source.history[0]["volume"] = 0
    elif fault == "suspended":
        source.history[1].update(volume=0, amount=0, tradestatus="0")
    elif fault == "bad-envelope":
        source.history[1]["low"] = 21
    else:
        source.history[3]["preclose"] = 20
    with pytest.raises(MarketValidationError):
        source.fetch(_TARGET, _WINDOW)


def test_backfill_resume_through_api_keeps_old_snapshot_and_future_increment(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    newer = DateRange(_WINDOW.end, date(2024, 1, 2))
    assert etl.sync(newer, _Source()).status == "DONE"
    current = config.data_dir / "CURRENT"
    snapshot = current.read_text().strip()
    old_read = config.data_dir / ".generations" / snapshot
    digest = {p: p.read_bytes() for p in old_read.rglob("*.parquet")}
    assert digest
    original = etl.store.read("daily_bars").sort("trade_date")
    assert original["adj_factor"].to_list() == [102.38202] * 3
    invalid = _Source()
    invalid.actions[0].pop("foreAdjustFactor")
    blocked = etl.sync(_WINDOW, invalid)
    assert blocked.status == "PARTIAL"
    assert blocked.failures == ((_TARGET, ValidationCode.ADJUSTMENT),)
    checkpoints = etl._checkpoints(blocked.run_id)
    assert (
        len(checkpoints) == 4 + len(DEFAULT_ETF_SYNC_CODES)
        and current.read_text().strip() == snapshot
    )
    source = _Source()
    monkeypatch.setattr("quant_engine.api.routes.data._provider", lambda *_: source)
    with TestClient(
        create_app(8765, "sync-test", config),
        base_url="http://127.0.0.1:8765",
        headers={"X-Session-Token": "sync-test"},
    ) as client:
        payload = {
            "provider": "baostock",
            "start": _WINDOW.start.isoformat(),
            "end": _WINDOW.end.isoformat(),
            "run_id": blocked.run_id,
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
        run = client.get(f"/api/v1/data/sync-runs/{blocked.run_id}").json()
    assert job["status"] == "SUCCEEDED"
    assert run["status"] == "REVIEW_REQUIRED" and run["id"] == blocked.run_id
    assert etl._checkpoints(blocked.run_id) == checkpoints | {_TARGET}
    assert source.calls == ["query_adjust_factor", "query_history_k_data_plus"]
    assert current.read_text().strip() == snapshot
    assert all(p.read_bytes() == data for p, data in digest.items())
    assert etl.store.read("daily_bars").sort("trade_date").equals(original)

    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(workspace / "verified-source"))
    etl = IncrementalETL(initialize_workspace())
    assert etl.sync(newer, _Source()).status == "DONE"
    assert etl.sync(_WINDOW, _Source()).status == "DONE"
    bars = etl.store.read("daily_bars").sort("trade_date")
    assert bars.tail(3).drop("adj_factor").equals(original.drop("adj_factor"))
    assert bars.tail(3)["adj_factor"].to_list() == [102.38202 * _SCALE] * 3
    next_day = date(2024, 1, 3)
    assert etl.sync(DateRange(next_day, next_day), _Source()).status == "DONE"
    again = etl.store.read("daily_bars").sort("trade_date")
    assert again.head(bars.height).equals(bars)
    assert again[-1, "adj_factor"] == 102.38202 * _SCALE


@pytest.mark.parametrize(
    "fault", ["missing-overlap", "mixed-source", "bad-raw", "bad-factor", "bad-right"]
)
def test_unproven_newer_seam_preserves_original(workspace: Path, fault: str) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    start = date(2023, 1, 6) if fault == "missing-overlap" else _WINDOW.end
    assert etl.sync(DateRange(start, date(2024, 1, 2)), _Source()).status == "DONE"
    if fault == "mixed-source":
        with transaction(config.database_path, immediate=True) as db:
            db.execute("UPDATE sync_provenance SET provider='local_parquet'")
    if fault in ("bad-right", "bad-factor"):
        old = etl.store.read("daily_bars").filter(
            pl.col("trade_date").dt.year() == 2023
        )
        bad = date(2023, 1, 6) if fault == "bad-right" else _WINDOW.end
        etl.store.write(
            "daily_bars",
            old.with_columns(
                pl.when(pl.col("trade_date") == bad)
                .then(117.0)
                .otherwise(pl.col("adj_factor"))
                .alias("adj_factor")
            ),
            year=2023,
        )
    current = config.data_dir / "CURRENT"
    before = current.read_bytes()
    source = _Source()
    if fault == "bad-raw":
        source.history[5]["open"] = 14.42
    failed = etl.sync(_WINDOW, source)
    assert failed.status == "PARTIAL"
    assert failed.failures[0][1] == ValidationCode.ADJUSTMENT
    assert current.read_bytes() == before


@pytest.mark.parametrize("suspended", [True, False])
def test_increment_after_reset_replays_the_correct_warmup_segment(
    workspace: Path, suspended: bool
) -> None:
    etl = IncrementalETL(initialize_workspace())
    source = _Source()
    closed = dict(_bar("2021-01-04", 19.34, 19.34))
    if suspended:
        closed.update(volume=0, amount=0, tradestatus="0")
    source.history[2:2] = [closed, _bar("2021-01-05", 19.34, 19.38)]
    first_end = date(2021, 1, 4) if suspended else date(2020, 12, 31)
    first = DateRange(_WINDOW.start, first_end)
    assert etl.sync(first, source).status == "DONE"
    original = etl.store.read("daily_bars")
    next_day = date(2021, 1, 5) if suspended else date(2021, 1, 4)
    window = DateRange(next_day, next_day)
    assert etl.sync(window, source).status == "DONE"
    after = etl.store.read("daily_bars")
    assert after.head(original.height).equals(original)
    assert after[-1, "adj_factor"] == pytest.approx(119.960317)
    # A fresh provider gets the same proof from the new generation.
    retry = _Source()
    retry.history = source.history
    assert etl.sync(window, retry).status == "DONE"
    assert etl.store.read("daily_bars").equals(after)
    warmup = retry.fetch(_TARGET, window)["daily_bars"]
    assert warmup[0]["adj_factor"] == 119.960317
    assert warmup[1]["adj_factor"] == pytest.approx(119.960317)


def test_carry_matches_earlier_reset_prefix_when_later_reset_unrebased() -> None:
    from quant_engine.data.providers._bao_units import FactorContext

    actions: list[Row] = [
        {
            "dividOperateDate": day,
            "foreAdjustFactor": fore,
            "backAdjustFactor": back,
        }
        for day, fore, back in (
            ("2020-08-14", "0.846987", "114.364397"),
            ("2020-11-16", "0.846987", "115.094135"),
            ("2020-11-19", "0.846987", "112.152874"),
            ("2020-11-20", "0.846987", "115.094135"),
            ("2023-08-25", "1.000000", "135.886551"),
            ("2025-01-09", "1.000000", "134.284605"),
        )
    ]
    native = 134.284605
    expected_scale = 114.364397 / 115.094135
    published = native * expected_scale
    overlap_day = date(2026, 12, 14)

    def make_bars() -> list[Row]:
        return [
            {
                "ts_code": "000002.SZ",
                "trade_date": overlap_day.isoformat(),
                "open": 3.07,
                "high": 3.09,
                "low": 3.02,
                "close": 3.07,
                "pre_close": 3.03,
                "volume": 323678703.0,
                "amount": 990000000.0,
                "adj_factor": native,
                "is_suspended": False,
            },
            {
                "ts_code": "000002.SZ",
                "trade_date": "2026-12-15",
                "open": 3.03,
                "high": 3.04,
                "low": 2.98,
                "close": 2.99,
                "pre_close": 3.07,
                "volume": 209536906.0,
                "amount": 630000000.0,
                "adj_factor": native,
                "is_suspended": False,
            },
        ]

    window = DateRange(date(2026, 12, 15), date(2026, 12, 18))
    edge = dict(make_bars()[0], adj_factor=published)
    context = FactorContext(
        start=window.start,
        end=window.end,
        edges={("000002.SZ", overlap_day): edge},
        trusted=True,
    )
    bars = make_bars()
    context.repair("000002.SZ", bars, actions, window)
    assert bars[0]["adj_factor"] == pytest.approx(published, rel=1e-12)
    assert bars[1]["adj_factor"] == pytest.approx(published, rel=1e-12)

    # Untrusted context must still reject.
    untrusted = FactorContext(
        start=window.start,
        end=window.end,
        edges={("000002.SZ", overlap_day): edge},
        trusted=False,
    )
    with pytest.raises(MarketValidationError) as exc_info:
        untrusted.repair("000002.SZ", make_bars(), actions, window)
    assert exc_info.value.code == ValidationCode.ADJUSTMENT

    # Arbitrary uncorroborated factor must still reject.
    bad_edge = dict(make_bars()[0], adj_factor=130.0)
    bad_context = FactorContext(
        start=window.start,
        end=window.end,
        edges={("000002.SZ", overlap_day): bad_edge},
        trusted=True,
    )
    with pytest.raises(MarketValidationError) as exc_info2:
        bad_context.repair("000002.SZ", make_bars(), actions, window)
    assert exc_info2.value.code == ValidationCode.ADJUSTMENT
