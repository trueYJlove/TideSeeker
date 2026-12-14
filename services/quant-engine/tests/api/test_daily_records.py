"""Read-only daily inspection must preserve stored rows and explain absences."""

from datetime import date
from pathlib import Path

import polars as pl
from fastapi.testclient import TestClient

from quant_engine.config import initialize_workspace
from quant_engine.data.store import ParquetStore
from quant_engine.local_api import create_app

_PATH = "/api/v1/stocks/000001.SZ/daily-records"
_TOKEN = "test-daily-records"
_HEADERS = {"X-Session-Token": _TOKEN}


def test_daily_records(
    workspace: Path, stock_basic: pl.DataFrame, daily_bars: pl.DataFrame
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    store.write("stock_basic", stock_basic)
    sessions = [date(2025, 6, day) for day in (2, 3, 4, 5, 6, 9, 11)]
    store.write("trade_calendar", pl.DataFrame({"trade_date": sessions}))
    unrelated = daily_bars.head(1).with_columns(
        pl.lit("000002.SZ").alias("ts_code"),
        pl.lit(date(2025, 6, 2)).alias("trade_date"),
    )
    quotes = pl.concat([daily_bars, unrelated])
    store.write("daily_bars", quotes, year=2025)
    with TestClient(
        create_app(8766, _TOKEN, config),
        base_url="http://127.0.0.1:8766",
        headers=_HEADERS,
    ) as client:
        params = {"start": "2025-06-01", "end": "2025-06-11"}
        response = client.get(_PATH, params=params)
        assert response.status_code == 200
        result = response.json()
        assert (result["name"], result["ts_code"]) == ("合成样本甲", "000001.SZ")
        rows = result["items"]
        assert [r["date"] for r in rows] == [
            date(2025, 6, i).isoformat() for i in range(11, 0, -1)
        ]
        assert [r["status"] for r in rows] == [
            "MISSING",
            "CALENDAR_UNKNOWN",
            "MISSING",
            "NON_TRADING",
            "NON_TRADING",
            "MISSING",
            "SUSPENSION_FLAG",
            "RECORDED",
            "RECORDED",
            "MISSING",
            "CALENDAR_UNKNOWN",
        ]
        assert all(r["bar"] is None for r in rows[:6] + rows[9:])
        assert rows[6]["bar"]["volume"] == 0
        assert rows[7]["bar"]["close"] == 50
        assert rows[8]["bar"]["close"] == 100  # Not adjusted by the later split.
        assert rows[8]["bar"]["total_mv"] == 200_000_000
        second = client.get(_PATH.replace("000001", "000002"), params=params)
        assert second.json()["items"][5]["status"] == "DELISTED"
        store.write(
            "stock_basic",
            stock_basic.with_columns(pl.lit(date(2025, 6, 3)).alias("list_date")),
        )
        assert (
            client.get(_PATH, params=params).json()["items"][9]["status"]
            == "NOT_LISTED"
        )
        assert store.read("daily_bars").equals(quotes)


def test_daily_records_bounds_auth_and_no_inferred_data(
    workspace: Path, daily_bars: pl.DataFrame
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    with TestClient(
        create_app(8766, _TOKEN, config), base_url="http://127.0.0.1:8766"
    ) as client:
        day = {"start": "2025-06-03", "end": "2025-06-03"}
        assert client.get(_PATH, params=day).status_code == 401
        client.headers.update(_HEADERS)
        assert client.get(_PATH).status_code == 422
        assert client.get(_PATH, params=day).status_code == 404
        assert (
            client.get(_PATH.replace("000001.SZ", "510300.SH"), params=day).status_code
            == 400
        )
        for begin in ("2000-01-01", "2025-06-04"):
            assert client.get(_PATH, params={**day, "start": begin}).status_code == 400
        store.write("daily_bars", daily_bars, year=2025)
        rows = client.get(_PATH, params=day).json()["items"]
        assert len(rows) == 1 and rows[0]["status"] == "RECORDED"
        query = {"start": "2024-12-31", "end": "2025-06-03"}
        assert client.get(_PATH, params=query).json()["items"][-1] == {
            "date": "2024-12-31",
            "status": "CALENDAR_UNKNOWN",
            "bar": None,
        }
        store.write(
            "trade_calendar", pl.DataFrame({"trade_date": [date(2024, 12, 31)]})
        )
        assert (
            client.get(_PATH, params=query).json()["items"][-1]["status"]
            == "LISTING_UNKNOWN"
        )
