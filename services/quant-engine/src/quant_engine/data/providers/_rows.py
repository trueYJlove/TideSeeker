"""Convert source records to the common portable row format."""

from datetime import date, datetime
from math import isfinite
from typing import Any, Mapping

from quant_engine.data.ashare_rules import board_for_code, normalize_code
from quant_engine.data.base import Row, Value, date_text


def portable_row(raw: Mapping[str, Any]) -> Row:
    return {
        key: value.date().isoformat()
        if isinstance(value, datetime)
        else value.isoformat()
        if isinstance(value, date)
        else None
        if isinstance(value, float) and not isfinite(value)
        else value
        for key, value in raw.items()
    }


def stock_row(
    code: str, name: Value, listed: Value, delisted: Value, industry: Value
) -> Row:
    normalized = normalize_code(code)
    return {
        "ts_code": normalized,
        "name": name,
        "exchange": normalized[-2:],
        "board": board_for_code(normalized),
        "industry_l1": industry,
        "list_date": date_text(listed),
        "delist_date": date_text(delisted),
        "is_delisted": date_text(delisted) is not None,
    }
