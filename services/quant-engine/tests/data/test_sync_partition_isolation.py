"""Failed stock validation must not strand unrelated download checkpoints."""

from datetime import date
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.config import initialize_workspace
from quant_engine.data.base import (
    DEFAULT_ETF_SYNC_CODES,
    DateRange,
    Row,
    TransientProviderError,
)
from quant_engine.data.etl import IncrementalETL, SyncCancelled
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.sync_errors import ValidationCode
from quant_engine.db.sqlite import transaction
from quant_engine.local_api import create_app

_WINDOW = DateRange(date(2025, 6, 3), date(2025, 6, 4))
_CODES = ("sz.000001", "sz.000002", "sz.000003", "sz.000004")


class _Sample(BaoStockProvider):
    """Exercise real provider validation; substitute only public SDK responses."""

    def __init__(self, *, broken: bool = True, offline: bool = False) -> None:
        super().__init__()
        self.broken = broken
        self.offline = offline
        self.requested: list[str] = []

    def _query(self, api: str, **params: str | int) -> list[Row]:
        days = (_WINDOW.start.isoformat(), _WINDOW.end.isoformat())
        if api == "query_trade_dates":
            return [{"calendar_date": day, "is_trading_day": 1} for day in days]
        if api == "query_stock_industry":
            return []
        if api == "query_stock_basic":
            return [
                dict(
                    code=code,
                    code_name="sample",
                    type=1,
                    ipoDate="2001-01-01",
                    outDate="",
                )
                for code in _CODES
            ]
        code = str(params["code"])
        if api == "query_adjust_factor":
            if code in _CODES:
                self.requested.append(code)
            if self.offline and code == _CODES[1]:
                raise TransientProviderError("offline", disconnected=True)
            return []
        assert api == "query_history_k_data_plus"
        rows: list[Row] = [
            dict(
                date=day,
                open=10,
                high=10,
                low=10,
                close=10,
                preclose=10,
                volume=100,
                amount=1000,
                tradestatus=1,
                isST=0,
                pctChg=0,
            )
            for day in days
        ]
        if self.broken and code == _CODES[0]:
            rows[-1]["preclose"] = 15
        if self.broken and code == _CODES[2]:
            rows[-1].update(tradestatus=0, volume=0)
        return rows


def _submit(client: TestClient, **params: str) -> dict[str, Any]:
    payload = {"provider": "baostock", "start": "2025-06-03", "end": "2025-06-04"}
    response = client.post("/api/v1/data/sync", json={**payload, **params})
    assert response.status_code == 202
    job_id = response.json()["job"]["id"]
    deadline = monotonic() + 10
    while True:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] not in {"QUEUED", "RUNNING"}:
            assert job["status"] == "SUCCEEDED"
            return dict(job["result"])
        assert monotonic() < deadline
        sleep(0.01)


def test_sync_api_keeps_valid_stocks_and_retries_only_rejected_ones(
    workspace: Path, daily_bars: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = initialize_workspace()
    etl = IncrementalETL(config)
    before = daily_bars.head(1)
    etl.store.write("daily_bars", before, year=2025)
    pointer = config.data_dir / "CURRENT"
    published = pointer.read_bytes()
    source = _Sample()
    monkeypatch.setattr("quant_engine.api.routes.data._provider", lambda *_: source)
    with TestClient(
        create_app(8765, "sync-test", config),
        base_url="http://127.0.0.1:8765",
        headers={"X-Session-Token": "sync-test"},
    ) as client:
        partial = _submit(client)
        assert partial["status"] == "PARTIAL"
        assert source.requested == list(_CODES)
        assert partial["failures"] == [
            {
                "scope": "stock",
                "key": "000001.SZ",
                "message": ValidationCode.ADJUSTMENT,
            },
            {"scope": "stock", "key": "000003.SZ", "message": ValidationCode.UNITS},
        ]
        run_id = partial["run_id"]
        path = f"/api/v1/data/sync-runs/{run_id}"
        detail = client.get(path).json()
        assert detail["status"] == "PARTIAL"
        parts = detail["checkpoints"]
        assert len(parts) == 8 + len(DEFAULT_ETF_SYNC_CODES)
        assert sum(p["status"] == "DONE" for p in parts) == 6 + len(
            DEFAULT_ETF_SYNC_CODES
        )
        assert {
            p["partition_key"]: p["error_message"]
            for p in parts
            if p["status"] == "FAILED"
        } == {"000001.SZ": ValidationCode.ADJUSTMENT, "000003.SZ": ValidationCode.UNITS}
        assert pointer.read_bytes() == published
        assert etl.store.read("daily_bars").equals(before)

        source = _Sample(broken=False)
        assert _submit(client, run_id=run_id) == {
            "run_id": run_id,
            "status": "REVIEW_REQUIRED",
            "failures": [],
        }
        assert source.requested == [_CODES[0], _CODES[2]]
        detail = client.get(path).json()
        assert detail["status"] == "REVIEW_REQUIRED"
        assert all(
            p["status"] == "DONE" and p["error_message"] is None
            for p in detail["checkpoints"]
        )
    assert pointer.read_bytes() == published
    assert etl.store.read("daily_bars").equals(before)


@pytest.mark.parametrize("cancel", [True, False], ids=["cancel", "disconnect"])
def test_stop_after_isolated_error_and_preserve_batch(
    workspace: Path, cancel: bool
) -> None:
    config = initialize_workspace()
    source = _Sample(offline=not cancel)
    event = Event()

    def progress(percent: float, stage: str, message: str) -> None:
        if cancel and len(source.requested) == 2:
            event.set()

    def run() -> None:
        IncrementalETL(config).sync(
            _WINDOW, source, cancel_event=event, progress_callback=progress
        )

    if cancel:
        with pytest.raises(SyncCancelled):
            run()
    else:
        run()

    assert source.requested == list(_CODES[:2])
    with transaction(config.database_path) as db:
        assert db.execute("SELECT status FROM data_sync_runs").fetchone() == (
            "PARTIAL",
        )
        assert db.execute(
            """SELECT status,error_message FROM sync_checkpoints
            WHERE sync_scope='stock' ORDER BY partition_key"""
        ).fetchall() == [
            ("FAILED", f"{ValidationCode.ADJUSTMENT}|2025-06-04|adjustment"),
            ("DONE", None) if cancel else ("FAILED", "SYNC_DISCONNECTED"),
            ("PENDING", None),
            ("PENDING", None),
        ]
    assert not (config.data_dir / "CURRENT").exists()
