"""Stdio adapter worker. Only this environment imports the upstream SDKs."""

import json
import math
import sys
from contextlib import redirect_stdout
from datetime import date
from importlib import import_module
from types import ModuleType
from typing import Any

_BAO_APIS = {
    "query_trade_dates",
    "query_stock_basic",
    "query_stock_industry",
    "query_history_k_data_plus",
    "query_adjust_factor",
    "query_profit_data",
}
_AK_APIS = {"index_hist_csindex", "calendar_trade_date_hist_sina"}


class BaoSession:
    def __init__(self) -> None:
        self.module: ModuleType | None = None
        self.connected = False

    def query(self, api: str, params: dict[str, str | int]) -> dict[str, object]:
        if api not in _BAO_APIS:
            raise ValueError("Unsupported BaoStock operation")
        if self.module is None:
            self.module = import_module("baostock")
        if not self.connected:
            login = self.module.login()
            if login.error_code != "0":
                return _bao_error(login)
            self.connected = True
        result = getattr(self.module, api)(**params)
        if result.error_code != "0":
            return _bao_error(result)
        rows = []
        while result.next():
            rows.append(dict(zip(result.fields, result.get_row_data(), strict=True)))
        if result.error_code != "0":
            return _bao_error(result)
        return {"rows": rows}

    def close(self) -> None:
        if self.connected and self.module is not None:
            self.module.logout()


def _bao_error(result: Any) -> dict[str, object]:
    message = str(result.error_msg)
    if any(term in message.lower() for term in ("频率", "限流", "too many requests")):
        kind = "limited"
    elif any(
        term in message.lower()
        for term in (
            "网络",
            "连接",
            "超时",
            "登录",
            "socket",
            "timeout",
            "connect",
            "broken pipe",
        )
    ):
        kind = "disconnected"
    else:
        kind = "permanent"
    return {"error": f"BaoStock {result.error_code}: {message}", "kind": kind}


def _json_cell(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _handle(bao: BaoSession, request: dict[str, Any]) -> dict[str, object]:
    provider, api, params = request["provider"], request["api"], request["params"]
    if provider == "baostock":
        return bao.query(api, params)
    if provider != "akshare" or api not in _AK_APIS:
        raise ValueError("Unsupported adapter operation")
    try:
        module = import_module("akshare")
    except ModuleNotFoundError as error:
        if error.name != "akshare":
            raise
        return {
            "error": "Install the akshare extra in services/data-adapters",
            "kind": "permanent",
        }
    frame = getattr(module, api)(**params)
    return {
        "rows": [
            {column: _json_cell(value) for column, value in row.items()}
            for row in frame.to_dict(orient="records")
        ]
    }


def main() -> None:
    output = sys.stdout
    bao = BaoSession()
    with redirect_stdout(sys.stderr):
        try:
            for line in sys.stdin:
                try:
                    response = _handle(bao, json.loads(line))
                    encoded = json.dumps(response, ensure_ascii=True, allow_nan=False)
                except (TimeoutError, ConnectionError, OSError) as error:
                    encoded = json.dumps({"error": str(error), "kind": "disconnected"})
                except Exception as error:
                    encoded = json.dumps({"error": str(error), "kind": "permanent"})
                print(encoded, file=output, flush=True)
        finally:
            bao.close()


if __name__ == "__main__":
    main()
