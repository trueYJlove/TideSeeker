import io
import json
import ssl
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from pathlib import Path
from queue import Queue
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
from quant_engine.data.providers import _worker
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


@pytest.mark.parametrize(
    "wire",
    [
        b"invalid-json\n",
        b"[]\n",
        b'{"id":2,"rows":[]}\n',
        b'{"id":1,"rows":[[1]]}\n',
        b'{"id":1,"rows":[{"value":NaN}]}\n',
        b'{"id":1,"rows":[],"extra":0}\n',
        b'{"id":1,"rows":[]}',
    ],
)
def test_adapter_rejects_invalid_frames(wire: bytes) -> None:
    with pytest.raises(ProviderError, match="adapter"):
        _worker._response(wire, 1)


def test_adapter_bounds_wire_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_worker, "_MAX_REPLY_BYTES", 32)
    replies: Queue[bytes] = Queue()
    stream = io.BytesIO(b"x" * 100)
    _worker._read_reply(stream, replies)
    assert stream.tell() == 33
    with pytest.raises(ProviderError, match="byte limit"):
        _worker._response(replies.get_nowait(), 1)


def test_adapter_separates_native_and_python_stdout(tmp_path: Path) -> None:
    worker = Path(__file__).resolve().parents[3] / "data-adapters" / "worker.py"
    program = """
import os, runpy, sys
from unittest.mock import patch
worker = runpy.run_path(sys.argv[1])
def sample(*args):
    print('synthetic python output')
    os.write(1, b'synthetic native output\\n')
    return {'rows': [{'value': 7}]}
with patch.dict(worker['main'].__globals__, _handle=sample):
    worker['main']()
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", program, str(worker)],
        input=b'{"id":1}\n',
        capture_output=True,
        cwd=tmp_path,
        check=True,
        timeout=10,
    )
    assert _worker._response(result.stdout, 1) == [{"value": 7}]
    assert b"synthetic native" in result.stderr and b"synthetic python" in result.stderr


def test_tushare_financial_restatements_and_transport_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from quant_engine.data.pit import build_financial_pit

    attempts = 0
    queries: list[tuple[str, str]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        payload = json.loads(request.content)
        api = payload["api_name"]
        queries.append((api, payload["fields"]))
        if api == "balancesheet":
            attempts += 1
            if attempts == 1:
                raise httpx.ConnectError("transient disconnect")
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": [
                            "ann_date",
                            "f_ann_date",
                            "end_date",
                            "report_type",
                            "total_hldr_eqy_exc_min_int",
                        ],
                        "items": [
                            ["20250420", "20250420", "20241231", "5", 100.0],
                            ["20250515", "20250420", "20241231", "1", 120.0],
                        ],
                    },
                },
            )
        if api == "income":
            assert "n_income_attr_p" in payload["fields"].split(",")
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": [
                            "ann_date",
                            "f_ann_date",
                            "end_date",
                            "report_type",
                            "n_income_attr_p",
                        ],
                        "items": [
                            ["20250420", "20250420", "20241231", "5", 10.0],
                            ["20250515", "20250420", "20241231", "1", 12.0],
                        ],
                    },
                },
            )
        if api == "namechange":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"fields": ["name", "start_date", "end_date"], "items": []},
                },
            )
        raise AssertionError(api)

    _mock_https(monkeypatch, respond)
    with closing(TushareProProvider("test-token")) as source:
        monkeypatch.setattr(source._bucket, "acquire", lambda: None)
        monkeypatch.setattr(source._abort_event, "wait", lambda _: False)
        day = date(2025, 6, 4)
        batch = source.fetch(
            Partition("financial", "600000.SH"),
            DateRange(date(2025, 1, 2), day),
        )
    assert attempts == 2
    reports = batch["financial_reports"]
    assert [row["ann_date"] for row in reports] == ["2025-04-20", "2025-05-15"]
    assert [row["revision_seq"] for row in reports] == [0, 3]
    assert [row["net_profit_cum"] for row in reports] == [10.0, 12.0]
    pit = build_financial_pit(
        reports,
        [],
        (date(2025, 4, 18), date(2025, 4, 21), date(2025, 5, 16)),
        sample_end=day,
    )
    assert len(pit) == 2
    assert [row["effective_date"] for row in pit] == ["2025-04-21", "2025-05-16"]


def test_adapter_worker_json_cell_and_terminate_safety() -> None:
    import runpy

    worker_path = Path(__file__).resolve().parents[3] / "data-adapters" / "worker.py"
    ns = runpy.run_path(str(worker_path))
    json_cell = ns["_json_cell"]

    class NaTType:
        pass

    class ScalarLike:
        def item(self) -> float:
            return 3.5

    assert json_cell(NaTType()) is None
    assert json_cell(float("nan")) is None
    assert json_cell(ScalarLike()) == 3.5
    assert json_cell(date(2025, 1, 2)) == "2025-01-02"

    class BrokenStream:
        def close(self) -> None:
            raise ValueError("I/O operation on closed file")

    class FakeProc:
        pid = 999999
        stdin = BrokenStream()
        stdout = BrokenStream()

        def poll(self) -> int:
            return 0

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def kill(self) -> None:
            pass

    worker = AdapterWorker("baostock")
    worker._process = FakeProc()  # type: ignore[assignment]
    worker.terminate()
    assert worker._process is None


def test_adapter_worker_bao_error_classification() -> None:
    import runpy
    from types import SimpleNamespace

    worker_path = Path(__file__).resolve().parents[3] / "data-adapters" / "worker.py"
    bao_error = runpy.run_path(str(worker_path))["_bao_error"]

    assert bao_error(SimpleNamespace(error_msg="请求频率过高")) == {
        "error": "BaoStock query failed",
        "kind": "limited",
    }
    assert bao_error(SimpleNamespace(error_msg="Too many requests"))["kind"] == (
        "limited"
    )
    assert bao_error(SimpleNamespace(error_msg="socket timeout"))["kind"] == (
        "disconnected"
    )
    assert bao_error(SimpleNamespace(error_msg="网络连接断开"))["kind"] == (
        "disconnected"
    )
    assert bao_error(SimpleNamespace(error_msg="invalid parameter"))["kind"] == (
        "permanent"
    )


def test_adapter_worker_bao_session_lifecycle_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import runpy
    from types import SimpleNamespace

    worker_path = Path(__file__).resolve().parents[3] / "data-adapters" / "worker.py"
    ns = runpy.run_path(str(worker_path))
    bao_cls = ns["BaoSession"]

    class FakeResult:
        def __init__(
            self,
            code: str,
            msg: str,
            fields: list[str],
            rows: list[list[str]],
            mid_error: str | None = None,
        ) -> None:
            self.error_code = code
            self.error_msg = msg
            self.fields = fields
            self._rows = rows
            self._index = -1
            self._mid_error = mid_error

        def next(self) -> bool:
            self._index += 1
            if self._index == 1 and self._mid_error is not None:
                self.error_code = "10002"
                self.error_msg = self._mid_error
                return False
            return self._index < len(self._rows)

        def get_row_data(self) -> list[str]:
            return self._rows[self._index]

    session = bao_cls()
    with pytest.raises(ValueError, match="Unsupported BaoStock operation"):
        session.query("query_forbidden", {})

    logout_calls = 0

    def fake_logout() -> None:
        nonlocal logout_calls
        logout_calls += 1

    # Login failure keeps connected=False.
    session.module = SimpleNamespace(
        login=lambda: SimpleNamespace(error_code="100", error_msg="login timeout"),
        logout=fake_logout,
    )
    assert session.query("query_trade_dates", {}) == {
        "error": "BaoStock query failed",
        "kind": "disconnected",
    }
    assert session.connected is False

    # Successful paging and logout.
    session.module = SimpleNamespace(
        login=lambda: SimpleNamespace(error_code="0", error_msg=""),
        logout=fake_logout,
        query_trade_dates=lambda **_: FakeResult(
            "0", "", ["calendar_date", "is_trading_day"], [["2025-01-02", "1"]]
        ),
    )
    assert session.query("query_trade_dates", {}) == {
        "rows": [{"calendar_date": "2025-01-02", "is_trading_day": "1"}]
    }
    assert session.connected is True

    # Mid-stream error must not return truncated rows.
    session.module.query_trade_dates = lambda **_: FakeResult(
        "0",
        "",
        ["calendar_date"],
        [["2025-01-02"], ["2025-01-03"]],
        mid_error="broken pipe",
    )
    assert session.query("query_trade_dates", {}) == {
        "error": "BaoStock query failed",
        "kind": "disconnected",
    }
    session.close()
    assert logout_calls == 1


def test_adapter_worker_handle_akshare_missing_and_transitive_error() -> None:
    import runpy
    from unittest.mock import patch

    worker_path = Path(__file__).resolve().parents[3] / "data-adapters" / "worker.py"
    ns = runpy.run_path(str(worker_path))
    handle = ns["_handle"]
    bao = ns["BaoSession"]()

    with pytest.raises(ValueError, match="Unsupported adapter operation"):
        handle(bao, {"provider": "unknown", "api": "foo", "params": {}})

    with patch.dict(
        handle.__globals__,
        import_module=lambda name: (_ for _ in ()).throw(
            ModuleNotFoundError("no akshare", name="akshare")
        ),
    ):
        assert handle(
            bao,
            {"provider": "akshare", "api": "index_hist_csindex", "params": {}},
        ) == {
            "error": "Install the akshare extra in services/data-adapters",
            "kind": "permanent",
        }

    with patch.dict(
        handle.__globals__,
        import_module=lambda name: (_ for _ in ()).throw(
            ModuleNotFoundError("no dep", name="missing_dep")
        ),
    ):
        with pytest.raises(ModuleNotFoundError, match="no dep"):
            handle(
                bao,
                {"provider": "akshare", "api": "index_hist_csindex", "params": {}},
            )


def test_adapter_worker_main_logs_error_type_to_stderr_and_preserves_wire_schema(
    tmp_path: Path,
) -> None:
    worker = Path(__file__).resolve().parents[3] / "data-adapters" / "worker.py"
    program = """
import runpy, sys
from unittest.mock import patch
worker = runpy.run_path(sys.argv[1])
def boom(*args):
    raise RuntimeError("secret-token-should-not-leak")
with patch.dict(worker['main'].__globals__, _handle=boom):
    worker['main']()
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", program, str(worker)],
        input=b'{"id":1}\n',
        capture_output=True,
        cwd=tmp_path,
        check=True,
        timeout=10,
    )
    reply = json.loads(result.stdout.decode("utf-8"))
    assert reply == {
        "id": 1,
        "error": "Adapter request failed",
        "kind": "permanent",
    }
    assert b"adapter error: RuntimeError" in result.stderr
    assert b"secret-token-should-not-leak" not in result.stdout
    assert b"secret-token-should-not-leak" not in result.stderr


def test_adapter_worker_disables_bytecode_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_python = tmp_path / "python.exe"
    fake_python.write_bytes(b"")
    recorded: list[str] = []

    def fake_popen(args: list[str], **kwargs: object) -> object:
        recorded.extend(args)
        return object()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    worker = AdapterWorker("baostock", python=fake_python)
    worker._connect()
    assert recorded[:4] == [str(fake_python), "-I", "-B", "-X"]


def test_adapter_worker_windows_job_object_terminates_child_on_close(
    tmp_path: Path,
) -> None:
    import os

    if os.name != "nt":
        pytest.skip("Windows Job Object test")
    sleeper = tmp_path / "sleep_worker.py"
    sleeper.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    worker = AdapterWorker("baostock", python=Path(sys.executable))
    worker._script = sleeper
    proc = worker._connect()
    try:
        assert worker._job_handle is not None
        assert proc.poll() is None
        job_handle, worker._job_handle = worker._job_handle, None
        _worker._close_windows_job(job_handle)
        proc.wait(timeout=3)
        assert proc.poll() is not None
    finally:
        worker.terminate()
