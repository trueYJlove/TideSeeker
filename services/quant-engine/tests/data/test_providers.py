import json
import ssl
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from threading import Event

import httpx
import pytest

from quant_engine.data import base
from quant_engine.data.base import (
    DateRange,
    Partition,
    ProviderError,
    Row,
    TransientProviderError,
)
from quant_engine.data.providers._worker import AdapterWorker
from quant_engine.data.providers.akshare import AKShareIndexProvider
from quant_engine.data.providers.baostock import BaoStockProvider
from quant_engine.data.providers.tushare_pro import TushareProProvider


def _mock_https(
    monkeypatch: pytest.MonkeyPatch, respond: Callable[[httpx.Request], httpx.Response]
) -> None:
    constructor = httpx.Client

    def client(*, timeout: float, verify: bool, trust_env: bool) -> httpx.Client:
        assert verify is True
        assert trust_env is False
        return constructor(
            transport=httpx.MockTransport(respond), follow_redirects=True
        )

    monkeypatch.setattr(httpx, "Client", client)


def test_tushare_refuses_redirect_with_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visited = []

    def redirect(request: httpx.Request) -> httpx.Response:
        visited.append(str(request.url))
        return httpx.Response(307, headers={"Location": "http://example.invalid/"})

    _mock_https(monkeypatch, redirect)
    with closing(TushareProProvider("synthetic-only")) as source:
        with pytest.raises(ProviderError, match="307") as failure:
            source.calendar(DateRange(date(2025, 1, 2), date(2025, 1, 3)))
    assert visited == ["https://api.tushare.pro"]
    assert "synthetic-only" not in str(failure.value)


def test_tls_failure_never_falls_back_to_http(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts: list[str] = []

    def failed_handshake(request: httpx.Request) -> httpx.Response:
        attempts.append(request.url.scheme)
        raise httpx.ConnectError("TLS failure") from ssl.SSLCertVerificationError()

    _mock_https(monkeypatch, failed_handshake)
    with closing(TushareProProvider("synthetic-only")) as source:
        monkeypatch.setattr(source._abort_event, "wait", lambda _: False)
        with pytest.raises(ProviderError, match="transport error"):
            source.calendar(DateRange(date(2025, 1, 2), date(2025, 1, 3)))
    assert attempts and set(attempts) == {"https"}


def test_tushare_direct_post_converts_market_units(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[str] = []
    records = {
        "daily": {
            "ts_code": "600000.SH",
            "trade_date": "20250604",
            "open": 10.0,
            "high": 10.1,
            "low": 9.9,
            "close": 10.0,
            "pre_close": 10.0,
            "vol": 10.0,
            "amount": 10.0,
        },
        "daily_basic": {
            "ts_code": "600000.SH",
            "turnover_rate": 1.1,
            "pe_ttm": 6.0,
            "total_mv": 200.0,
            "circ_mv": 100.0,
        },
        "adj_factor": {"ts_code": "600000.SH", "adj_factor": 3.5},
    }

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.host == "api.tushare.pro"
        assert request.url.scheme == "https"
        payload = json.loads(request.content)
        assert payload["token"] == "test-token"
        assert payload["params"]["trade_date"] == "20250604"
        api = payload["api_name"]
        requests.append(api)
        data = records[api]
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "fields": list(data),
                    "items": [list(data.values())],
                },
            },
        )

    _mock_https(monkeypatch, respond)
    with closing(TushareProProvider("test-token")) as source:
        monkeypatch.setattr(source._bucket, "acquire", lambda: None)
        day = date(2025, 6, 4)
        rows = source.fetch(Partition("market", day.isoformat()), DateRange(day, day))[
            "daily_bars"
        ]
    assert requests == ["daily", "daily_basic", "adj_factor"]
    assert rows[0]["volume"] == 1000
    assert rows[0]["amount"] == 10_000
    assert rows[0]["total_mv"] == 2_000_000
    assert rows[0]["circ_mv"] == 1_000_000
    assert rows[0]["adj_factor"] == 3.5


class BaoResponses(AdapterWorker):
    def __init__(self, adjustment_rows: list[Row] | None = None) -> None:
        self.closed = 0
        self.attempts = 0
        self.adjustment_rows = adjustment_rows

    def close(self) -> None:
        self.closed += 1

    def query(self, api: str, **params: str | int) -> list[Row]:
        if api == "query_adjust_factor":
            self.attempts += 1
            if self.attempts == 1:
                raise TransientProviderError("session disconnected", disconnected=True)
            return (
                self.adjustment_rows
                if self.adjustment_rows is not None
                else [{"dividOperateDate": "2025-06-04", "backAdjustFactor": "2.0"}]
            )
        if api == "query_history_k_data_plus":
            assert params["adjustflag"] == "3"
            bar: Row = {"tradestatus": "1", "turn": "1.2", "isST": "0", "peTTM": "20"}
            return [
                dict(
                    bar,
                    date=day,
                    open=price,
                    high=price,
                    low=price,
                    close=price,
                    preclose=price,
                    volume="1000",
                    amount=amount,
                )
                for day, price, amount in (
                    ("2025-06-03", "100", "100000"),
                    ("2025-06-04", "50", "50000"),
                )
            ]
        if api == "query_profit_data":
            return []
        raise AssertionError(api)


def test_baostock_reconnect_raw_price_factor_and_pe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker = BaoResponses()
    source = BaoStockProvider(worker)
    monkeypatch.setattr(source._bucket, "acquire", lambda: None)
    delays: list[float] = []
    monkeypatch.setattr(source._abort_event, "wait", delays.append)
    monkeypatch.setattr(base, "uniform", lambda low, high: 1.0)
    days = DateRange(date(2025, 6, 3), date(2025, 6, 4))
    result = source.fetch(Partition("stock", "600000.SH"), days)["daily_bars"]
    assert worker.closed == 1 and source.retry_count == 1 and delays == [2]
    assert [row["close"] for row in result] == [100, 50]
    assert [row["adj_factor"] for row in result] == [1, 2]
    assert [row["amount"] for row in result] == [100_000, 50_000]
    assert [row["pe_ttm"] for row in result] == [20, 20]


@pytest.mark.parametrize(
    "adjustment_rows",
    [
        [],
        [{"dividOperateDate": "2025-06-04", "backAdjustFactor": "10765.421466"}],
    ],
    ids=("empty-adjustment-response", "extreme-factor-jump"),
)
def test_baostock_rejects_adjustment_reference_discontinuity(
    adjustment_rows: list[Row], monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = BaoResponses(adjustment_rows)
    source = BaoStockProvider(worker)
    monkeypatch.setattr(source._bucket, "acquire", lambda: None)
    days = DateRange(date(2025, 6, 3), date(2025, 6, 4))

    with pytest.raises(
        ValueError,
        match=r"Adjustment factor continuity failed for 600000\.SH on 2025-06-04",
    ):
        source.fetch(Partition("stock", "600000.SH"), days)


def test_provider_abort_interrupts_retry_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered = Event()
    worker = BaoResponses()
    monkeypatch.setattr(worker, "terminate", worker.close)
    source = BaoStockProvider(worker)
    wait = source._abort_event.wait
    transient = TransientProviderError("synthetic retry")
    attempts = 0

    def observe_wait(delay: float) -> bool:
        entered.set()
        return wait(delay)

    def action() -> str:
        nonlocal attempts
        attempts += 1
        raise transient

    monkeypatch.setattr(source._abort_event, "wait", observe_wait)
    monkeypatch.setattr(base, "uniform", lambda *_: 1.3)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(source.request, action)
        try:
            assert entered.wait(2)
            assert not result.done()
        finally:
            source.abort()
        with pytest.raises(
            ProviderError, match="Provider request cancelled"
        ) as failure:
            result.result(timeout=1)
    assert failure.value.__cause__ is transient
    assert attempts == 1


def test_rate_limits_halve_the_provider_rate_and_use_exponential_backoff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = BaoStockProvider(BaoResponses())
    delays: list[float] = []
    monkeypatch.setattr(source._abort_event, "wait", delays.append)
    monkeypatch.setattr(base, "uniform", lambda low, high: 1.0)
    monkeypatch.setattr(source._bucket, "acquire", lambda: None)
    count = 0

    def action() -> str:
        nonlocal count
        count += 1
        if count <= 3:
            raise TransientProviderError("rate limited", limited=True)
        return "ok"

    assert source.request(action) == "ok"
    assert delays == [2, 4, 8]
    assert source._bucket._rate == 1


def test_baostock_missing_csi_index_uses_same_code_from_akshare(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = BaoResponses(), BaoResponses()
    akshare = AKShareIndexProvider(second)
    source = BaoStockProvider(first, index_source=akshare)
    monkeypatch.setattr(source._bucket, "acquire", lambda: None)
    monkeypatch.setattr(akshare._bucket, "acquire", lambda: None)
    monkeypatch.setattr(first, "query", lambda api, **params: [])

    def csi_query(api: str, **params: str | int) -> list[Row]:
        assert api == "index_hist_csindex" and params["symbol"] == "000985"
        return [
            {
                "指数代码": "000985",
                "日期": "2025-06-03",
                "开盘": 4751.05,
                "最高": 4794.81,
                "最低": 4751.05,
                "收盘": 4788.37,
                "涨跌幅": 0.50,
                "成交金额": 11_213.13,
            }
        ]

    monkeypatch.setattr(second, "query", csi_query)
    day = date(2025, 6, 3)
    batch = source.fetch(Partition("index", "000985.CSI"), DateRange(day, day))
    assert batch["index_daily"][0]["index_code"] == "000985.CSI"
    assert batch["index_daily"][0]["amount"] == pytest.approx(1_121_313_000_000.0)
