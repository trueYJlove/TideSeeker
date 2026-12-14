from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from quant_engine.config import initialize_workspace
from quant_engine.data.store import ParquetStore, SnapshotReader
from quant_engine.local_api import create_app


def test_stock_directory_projects_only_the_current_a_share_master(
    workspace: Path, stock_basic: pl.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    path = "/api/v1/stocks/directory"
    token = "synthetic-directory"
    headers = {"X-Session-Token": token}
    with TestClient(
        create_app(8766, token, config), base_url="http://127.0.0.1:8766"
    ) as client:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=headers).json() == {"items": []}
        invalid = stock_basic.head(1).with_columns(pl.lit("510300.SH").alias("ts_code"))
        store.write("stock_basic", pl.concat([stock_basic.reverse(), invalid]))
        scan = SnapshotReader.scan
        scanned: list[str] = []

        def record_scan(read: SnapshotReader, name: str) -> pl.LazyFrame:
            scanned.append(name)
            return scan(read, name)

        with monkeypatch.context() as patch:
            patch.setattr(SnapshotReader, "scan", record_scan)
            response = client.get(path, headers=headers)
        assert scanned == ["stock_basic"]
        assert response.status_code == 200
        assert response.json() == {
            "items": [
                {"ts_code": "000001.SZ", "name": "合成样本甲", "is_delisted": False},
                {"ts_code": "000002.SZ", "name": "合成样本乙", "is_delisted": True},
            ]
        }
        store.write(
            "stock_basic", stock_basic.with_columns(pl.lit("新名").alias("name"))
        )
        assert client.get(path, headers=headers).json()["items"][0]["name"] == "新名"
