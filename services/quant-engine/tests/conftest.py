from datetime import date
from pathlib import Path

import polars as pl
import pytest


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def daily_bars() -> pl.DataFrame:
    """Normal session, split-adjusted session, and suspended skeleton row."""
    return pl.DataFrame(
        {
            "ts_code": ["000001.SZ"] * 3,
            "trade_date": [date(2025, 6, day) for day in (3, 4, 5)],
            "open": [100.0, 50.0, 50.0],
            "high": [101.0, 51.0, 50.0],
            "low": [99.0, 49.0, 50.0],
            "close": [100.0, 50.0, 50.0],
            "pre_close": [100.0, 50.0, 50.0],
            "adj_factor": [1.0, 2.0, 2.0],
            "volume": [1000.0, 2000.0, 0.0],
            "amount": [100_000.0, 100_000.0, 0.0],
            "turnover_rate": [0.1, 0.2, 0.0],
            "total_mv": [200_000_000.0] * 3,
            "circ_mv": [100_000_000.0] * 3,
            "up_limit": [110.0, 55.0, 55.0],
            "down_limit": [90.0, 45.0, 45.0],
            "is_suspended": [False, False, True],
            "is_st": [False] * 3,
        }
    )


@pytest.fixture
def financial_pit() -> pl.DataFrame:
    """An actual announcement and a report aligned by the statutory fallback."""
    return pl.DataFrame(
        {
            "ts_code": ["000001.SZ", "000002.SZ"],
            "report_type": ["ANNUAL", "ANNUAL"],
            "report_period": [date(2024, 12, 31)] * 2,
            "ann_date": [date(2025, 4, 24), None],
            "effective_date": [date(2025, 4, 25), date(2025, 5, 6)],
            "is_statutory_fallback": [False, True],
            "net_profit_ttm": [120.0, 210.0],
            "net_profit_cum": [120.0, 210.0],
            "net_profit_cum_ly": [100.0, 200.0],
            "equity_begin": [1000.0, 2000.0],
            "equity_end": [1100.0, 2200.0],
            "equity_begin_is_derived": [False, False],
            "revision_seq": pl.Series([None, None], dtype=pl.Int64),
        }
    )


@pytest.fixture
def stock_basic() -> pl.DataFrame:
    """Includes one active stock and one historical delisting."""
    return pl.DataFrame(
        {
            "ts_code": ["000001.SZ", "000002.SZ"],
            "name": ["合成样本甲", "合成样本乙"],
            "exchange": ["SZ", "SZ"],
            "board": ["MAIN", "MAIN"],
            "industry_l1": ["金融", "工业"],
            "list_date": [date(2000, 1, 4)] * 2,
            "delist_date": [None, date(2025, 6, 6)],
            "is_delisted": [False, True],
        }
    )
