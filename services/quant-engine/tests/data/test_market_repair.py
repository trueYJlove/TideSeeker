from datetime import date
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.config import initialize_workspace
from quant_engine.data.ashare_rules import validate_adjustment_continuity
from quant_engine.data.base import Batch, DateRange, Partition, Row
from quant_engine.data.etl import IncrementalETL
from quant_engine.data.market_repair import (
    MarketCorrection,
    RepairUnavailable,
    TradeTotals,
    repair_adjustments,
    repair_suspensions,
    repair_trade_totals,
)
from quant_engine.data.providers._rows import portable_row
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.sync_errors import MarketValidationError, ValidationCode
from quant_engine.db.sqlite import transaction
from quant_engine.local_api import create_app

DAY = date(2020, 6, 17)
PREVIOUS = date(2020, 6, 16)
WINDOW = DateRange(DAY, DAY)
CODE = "000001.SZ"
OTHER = "000002.SZ"
SOURCE = "https://static.cninfo.com.cn/finalpage/test.pdf"


def row(day: date, price: float, reference: float) -> Row:
    return {
        "ts_code": CODE,
        "trade_date": day.isoformat(),
        "open": price,
        "high": price,
        "low": price,
        "close": price,
        "pre_close": reference,
        "volume": 100,
        "amount": 100 * price,
        "turnover_rate": 1.3,
        "is_suspended": False,
        "adj_factor": 2.0,
    }


def test_evidence_safe_suspension_or_reject() -> None:
    first = row(PREVIOUS, 10, 10)
    halt = dict(row(DAY, 10, 10), is_suspended=True, amount=0)
    fact = MarketCorrection(CODE, DAY, "suspension", 10, 10, SOURCE)
    with pytest.raises(MarketValidationError) as exc:
        repair_suspensions([first, dict(halt, amount=1000)], [fact])
    assert exc.value.code == ValidationCode.REPAIR_MISMATCH
    assert exc.value.trade_date == DAY
    repair_suspensions([first, halt], [fact])
    assert halt["is_suspended"] and halt["volume"] == halt["turnover_rate"] == 0
    assert first["volume"] == 100
    assert halt["close"] == 10


def test_documented_adjustment_preserves_raw_prices_and_does_not_backfill() -> None:
    first = row(PREVIOUS, 10, 10)
    ex = row(DAY, 8.2, 8)
    later = row(date(2020, 6, 18), 8.3, 8.2)
    wrong = MarketCorrection(CODE, DAY, "ex_reference", 10, 7, SOURCE)
    with pytest.raises(MarketValidationError, match="evidence"):
        repair_adjustments([first.copy(), ex.copy()], [wrong])
    fact = MarketCorrection(CODE, DAY, "ex_reference", 10, 8, SOURCE)
    assert repair_adjustments([first, ex, later], [fact]) == pytest.approx(1.25)
    assert [first["adj_factor"], ex["adj_factor"], later["adj_factor"]] == [2, 2.5, 2.5]
    assert (ex["close"], ex["pre_close"], ex["amount"]) == (8.2, 8, 100 * 8.2)
    validate_adjustment_continuity(first, ex)
    validate_adjustment_continuity(ex, later)
    with pytest.raises(MarketValidationError, match="evidence"):
        repair_adjustments([first, ex], [fact])


def test_late_provider_factor_is_not_applied_twice() -> None:
    next_day = date(2020, 6, 18)
    data = [row(PREVIOUS, 10, 10), row(DAY, 8.2, 8), row(next_day, 8.3, 8.2)]
    data[-1]["adj_factor"] = 2.5
    evidence = MarketCorrection(CODE, DAY, "ex_reference", 10, 8, SOURCE)
    rows = [bar.copy() for bar in data]
    assert repair_adjustments(rows, [evidence], frozenset({next_day})) == 1
    assert [bar["adj_factor"] for bar in rows] == [2, 2.5, 2.5]
    validate_adjustment_continuity(rows[1], rows[2])
    repair_adjustments(data, [evidence])
    with pytest.raises(MarketValidationError):
        validate_adjustment_continuity(data[1], data[2])


def test_verified_trade_totals_require_the_exact_bad_source_row() -> None:
    first = row(PREVIOUS, 10, 10)
    target = dict(row(DAY, 10, 10), amount=200)
    correction = MarketCorrection(
        CODE,
        DAY,
        "trade_totals",
        10,
        10,
        SOURCE,
        TradeTotals(100, 200, 100, 1000),
    )
    with pytest.raises(MarketValidationError, match="evidence"):
        repair_trade_totals([first, dict(target, amount=201)], [correction])
    repair_trade_totals([first, target], [correction])
    assert (target["amount"], target["close"], target["pre_close"]) == (1000, 10, 10)


def test_late_publish_failure_identifies_only_inconsistent_stock_partitions() -> None:
    target = dict(row(DAY, 10, 10), amount=200)
    clean = dict(row(DAY, 10, 10), ts_code=OTHER)
    items = IncrementalETL._late_stock_issues(
        {"daily_bars": [target, clean]},
        [Partition("stock", CODE), Partition("stock", OTHER)],
        WINDOW,
    )
    assert [(f.partition.key, f.error, f.error_date) for f in items] == [
        (CODE, "SYNC_INVALID_UNITS", str(DAY)),
    ]


def test_repair_api_rejects_unrelated_records_without_starting_job(
    workspace: Path,
) -> None:
    del workspace
    with TestClient(
        create_app(8765, "repair-test"),
        base_url="http://127.0.0.1:8765",
        headers={"X-Session-Token": "repair-test"},
    ) as client:
        payload = {
            "provider": "baostock",
            "start": str(DAY),
            "end": str(DAY),
            "run_id": str(uuid4()),
            "repair": {"expected_revision": 1},
        }
        response = client.post("/api/v1/data/sync", json=payload)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "SYNC_REPAIR_UNAVAILABLE"
        payload["provider"] = "akshare"
        assert client.post("/api/v1/data/sync", json=payload).status_code == 422


def test_repair_uses_only_failed_partition_and_keeps_previous_snapshot(
    workspace: Path,
    stock_basic: pl.DataFrame,
    daily_bars: pl.DataFrame,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del workspace
    config = initialize_workspace()
    run_id = str(uuid4())
    const_stock = portable_row(stock_basic.row(0, named=True))
    calls: list[Partition] = []
    corrected = False

    class Source(BaoStockProvider):
        def calendar(self, window: DateRange) -> tuple[date, ...]:
            return PREVIOUS, DAY

        def partitions(
            self,
            window: DateRange,
            calendar: tuple[date, ...],
        ) -> list[Partition]:
            return [
                Partition("reference", "stocks"),
                Partition("stock", CODE),
                Partition("stock", OTHER),
            ]

        def fetch(self, partition: Partition, window: DateRange) -> Batch:
            calls.append(partition)
            if partition.scope == "reference":
                return {
                    "stock_basic": [
                        dict(const_stock, ts_code=code) for code in (CODE, OTHER)
                    ]
                }
            if partition.key == CODE and not corrected:
                raise MarketValidationError(
                    ValidationCode.UNITS,
                    "external text not public",
                    trade_date=DAY,
                    check="amount_volume",
                )
            bar = dict(row(DAY, 10, 10), ts_code=partition.key)
            if partition.key == OTHER:
                # Plausible given OHLC, but not the fixture's true amount (1000).
                bar.update(low=9, high=11, amount=950)
            return {"daily_bars": [bar]}

    etl = IncrementalETL(config, batch_parts=1)
    prior = daily_bars.head(1)
    etl.store.write("daily_bars", prior, year=2025)
    current = config.data_dir / "CURRENT"
    baseline = current.read_bytes()
    assert etl.sync(WINDOW, Source(), run_id=run_id).status == "PARTIAL"
    assert etl.store.read("daily_bars").equals(prior)
    with transaction(config.database_path) as conn:
        rev = conn.execute(
            "SELECT record_revision FROM data_sync_runs WHERE id=?",
            (run_id,),
        ).fetchone()[0]
        values = conn.execute(
            "SELECT error_message FROM sync_checkpoints "
            "WHERE run_id=? AND status='FAILED'",
            (run_id,),
        ).fetchone()
        assert values == ("SYNC_INVALID_UNITS|2020-06-17|amount_volume",)
    calls.clear()
    with pytest.raises(RepairUnavailable):
        etl.sync(WINDOW, Source(), run_id=run_id, repair_revision=rev + 1)
    assert calls == []
    assert etl.store.read("daily_bars").equals(prior)
    corrected = True
    monkeypatch.setattr("quant_engine.api.routes.data._provider", lambda *_: Source())
    with TestClient(
        create_app(8765, "repair-test", config),
        base_url="http://127.0.0.1:8765",
        headers={"X-Session-Token": "repair-test"},
    ) as client:
        detail = client.get(f"/api/v1/data/sync-runs/{run_id}").json()
        failed = detail["checkpoints"][0]
        assert failed["partition_key"] == CODE
        assert failed["error_message"] == "SYNC_INVALID_UNITS"
        assert failed["error_date"] == str(DAY)
        assert failed["error_check"] == "amount_volume"
        response = client.post(
            "/api/v1/data/sync",
            json={
                "provider": "baostock",
                "start": str(WINDOW.start),
                "end": str(WINDOW.end),
                "run_id": run_id,
                "repair": {
                    "expected_revision": rev,
                    "corrections": [
                        {
                            "ts_code": CODE,
                            "trade_date": str(DAY),
                            "kind": "suspension",
                            "previous_close": 10,
                            "reference_price": 10,
                            "source_url": SOURCE,
                        }
                    ],
                },
            },
        )
        assert response.status_code == 202
        job_id = response.json()["job"]["id"]
        deadline = monotonic() + 10
        while True:
            job = client.get(f"/api/v1/jobs/{job_id}").json()
            if job["status"] not in {"PENDING", "QUEUED", "RUNNING"}:
                break
            assert monotonic() < deadline
            sleep(0.02)
        assert job["status"] == "SUCCEEDED", job
        assert job["result"]["status"] == "REVIEW_REQUIRED"
        held = client.get(f"/api/v1/data/sync-runs/{run_id}").json()
        assert held["status"] == "REVIEW_REQUIRED"
        assert held["publication_held"]
        assert held["review_issues"] == [
            {
                "partition_key": CODE, "error_date": str(DAY),
                "error_message": "SYNC_INVALID_UNITS", "error_check": "amount_volume",
            }
        ]
        response = client.delete(
            f"/api/v1/data/sync-runs/{run_id}",
            params={"expected_revision": held["record_revision"]},
        )
        assert response.status_code == 409
        assert job["params"]["repair"]["corrections"][0]["source_url"] == SOURCE
    assert calls == [Partition("stock", CODE)]
    etl = IncrementalETL(config)
    assert etl.sync(WINDOW, Source()).status == "REVIEW_REQUIRED"
    assert etl.sync(WINDOW, Source(), run_id=run_id).status == "REVIEW_REQUIRED"
    with pytest.raises(RepairUnavailable, match="held sync"):
        etl.sync(WINDOW, Source(), run_id=str(uuid4()))
    assert calls == [Partition("stock", CODE)]
    assert current.read_bytes() == baseline
    assert etl.store.read("daily_bars").equals(prior)
    staging = config.data_dir / ".staging" / f"run_{run_id}"
    staged = etl._load(staging, [Partition("stock", CODE), Partition("stock", OTHER)])
    assert {bar["ts_code"]: bar["amount"] for bar in staged["daily_bars"]} == {
        CODE: 1000, OTHER: 950,
    }
