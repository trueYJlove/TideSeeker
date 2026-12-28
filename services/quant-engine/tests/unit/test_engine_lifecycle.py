import ctypes
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from time import perf_counter, sleep
from typing import BinaryIO

import httpx
import pytest

_HEALTH = "/api/v1/system/health"
_NOISY_START = """
import os
import quant_engine.config as cfg
from quant_engine.main import main
original = cfg.initialize_workspace
def noisy_init():
    print('testing redirected Python stdout')
    os.write(1, b'testing redirected native stdout\\n')
    return original()
cfg.initialize_workspace = noisy_init
raise SystemExit(main())
"""
_LOADED_START = """
import asyncio
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from quant_engine import local_api
from quant_engine.main import main
# Check the listener directly. A timing-only assertion can pass even when
# Nagle and delayed ACKs consume nearly the whole loopback latency budget.
startup = local_api._EngineServer.startup
async def check_listener(self, sockets=None):
    assert sockets[0].getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY) == 1
    await startup(self, sockets=sockets)
local_api._EngineServer.startup = check_listener

original = local_api.create_app
def instrumented(port, token):
    app = original(port, token)
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=4))
    active = 0
    @app.post('/test-load')
    async def load():
        nonlocal active
        active += 1
        try:
            await asyncio.to_thread(time.sleep, 0.8)
        finally:
            active -= 1
        return {'done': True}
    @app.get('/test-load')
    async def load_status():
        return {'active': active}
    return app
local_api.create_app = instrumented
raise SystemExit(main())
"""
_INFLIGHT_SYNC_START = """
import os
import subprocess
import sys
from pathlib import Path
from quant_engine.api.routes import data
from quant_engine.data.etl import IncrementalETL, SyncResult

class Provider:
    def __init__(self):
        self.child = subprocess.Popen(
            [sys.executable, '-c', 'import time; time.sleep(60)']
        )
        marker = Path(os.environ['QUANT_WORKSPACE_DIR']) / 'adapter_pid.txt'
        marker.write_text(str(self.child.pid), encoding='utf-8')
    def abort(self):
        if self.child.poll() is None:
            self.child.kill()
            self.child.wait(timeout=1)
    def close(self):
        self.abort()

data._provider = lambda *_: Provider()
def blocking_sync(self, window, provider, *, run_id=None, cancel_event=None,
                  progress_callback=None):
    assert cancel_event is not None
    cancel_event.wait(30)
    return SyncResult(run_id or 'shutdown-run', 'DONE')
IncrementalETL.sync = blocking_sync

from quant_engine.main import main
raise SystemExit(main())
"""
_INFLIGHT_BACKTEST_START = """
import os
from datetime import date
from pathlib import Path
from threading import Lock
from quant_engine.api.routes import backtest
from quant_engine.backtest.run import BacktestCancelled
from quant_engine.data.store import ParquetStore

ParquetStore.market_date_bounds = lambda self: (date(2025, 6, 3), date(2025, 6, 5))
marker = Path(os.environ['QUANT_WORKSPACE_DIR']) / 'backtest_workers.txt'
marker_lock = Lock()
def blocking_backtest(*args, cancel_event=None, **kwargs):
    with marker_lock:
        current = int(marker.read_text(encoding='utf-8')) if marker.exists() else 0
        marker.write_text(str(current + 1), encoding='utf-8')
    assert cancel_event is not None
    cancel_event.wait(30)
    raise BacktestCancelled('cancelled by lifecycle test')
backtest.run_backtest = blocking_backtest

from quant_engine.main import main
raise SystemExit(main())
"""


def _read_line(stream: BinaryIO, output: Queue[bytes]) -> None:
    output.put(stream.readline())


@contextmanager
def _engine(
    workspace: Path, code: str | None = None
) -> Iterator[tuple[subprocess.Popen[bytes], dict[str, object], str]]:
    command = (
        [sys.executable, "-m", "quant_engine.main"]
        if code is None
        else [sys.executable, "-c", code]
    )
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "QUANT_WORKSPACE_DIR": str(workspace)},
    ) as process:
        assert process.stdout is not None and process.stderr is not None
        ready: Queue[bytes] = Queue()
        Thread(target=_read_line, args=(process.stdout, ready), daemon=True).start()
        try:
            log = workspace / "logs" / "engine.log"
            try:
                line = ready.get(timeout=12)
            except Empty as error:
                details = (
                    log.read_text(encoding="utf-8") if log.exists() else str(error)
                )
                pytest.fail(f"Engine did not announce readiness. {details}")
            assert line, (
                log.read_text(encoding="utf-8") if log.exists() else process.poll()
            )
            handshake = json.loads(line)
            assert handshake["event"] == "ENGINE_READY"
            yield process, handshake, f"http://127.0.0.1:{handshake['port']}"
        finally:
            if process.poll() is None:
                if process.stdin is not None and not process.stdin.closed:
                    process.stdin.close()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


def _assert_exited(pid: int) -> None:
    if sys.platform != "win32":
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    kernel.WaitForSingleObject.restype = ctypes.c_ulong
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, 0, pid)
    if not handle:
        assert (
            ctypes.get_last_error() == 87
        )  # ERROR_INVALID_PARAMETER: PID no longer exists.
        return
    try:
        assert kernel.WaitForSingleObject(handle, 0) == 0
    finally:
        kernel.CloseHandle(handle)


def test_dynamic_loopback_port_authentication_handshake_and_eof(tmp_path: Path) -> None:
    workspace = tmp_path / "first"
    with (
        _engine(workspace, _NOISY_START) as (proc, ready, base_url),
        _engine(tmp_path / "second") as (
            other,
            second,
            _,
        ),
    ):
        assert (
            ready["port"] != second["port"]
            and ready["host"] == second["host"] == "127.0.0.1"
        )
        pid, other_pid = ready["pid"], second["pid"]
        assert isinstance(pid, int) and isinstance(other_pid, int) and pid != other_pid
        if sys.platform != "win32":
            assert pid == proc.pid and other_pid == other.pid
        token = str(ready["session_token"])
        assert token != second["session_token"] and len(token) >= 32
        headers = {"X-Session-Token": token}
        with httpx.Client(base_url=base_url, trust_env=False, timeout=2) as client:
            good = client.get(_HEALTH, headers=headers)
            assert good.status_code == 200 and good.json() == {"status": "ok"}
            bad_host = client.get(
                _HEALTH, headers={**headers, "Host": "outside.example"}
            )
            assert bad_host.status_code == 403
            assert bad_host.json()["error"]["code"] == "FORBIDDEN_HOST"
            wrong_port = client.get(_HEALTH, headers={**headers, "Host": "127.0.0.1:9"})
            assert wrong_port.status_code == 403
            assert wrong_port.json()["error"]["code"] == "FORBIDDEN_HOST"
            bad_token = client.get(_HEALTH, headers={"X-Session-Token": "incorrect"})
            assert bad_token.status_code == 401
            assert bad_token.json()["error"]["code"] == "UNAUTHORIZED"
            missing_token = client.get(_HEALTH)
            assert missing_token.status_code == 401
            assert missing_token.json()["error"]["code"] == "UNAUTHORIZED"
            duplicated = [("X-Session-Token", token), ("X-Session-Token", token)]
            assert client.get(_HEALTH, headers=duplicated).status_code == 401
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(b"parent still alive\n")
        proc.stdin.flush()
        assert proc.poll() is None
        began = perf_counter()
        proc.stdin.close()
        assert proc.wait(timeout=2) == 0
        elapsed = perf_counter() - began
        assert elapsed < 2
        print(f"Engine exited {elapsed:.3f} s after stdin EOF")
        _assert_exited(pid)
        assert proc.stdout.read() == b""
        log = (workspace / "logs" / "engine.log").read_text(encoding="utf-8")
        assert "testing redirected Python stdout" in log
        assert "testing redirected native stdout" in log
        assert token not in log


def test_health_latency_with_all_four_worker_threads_busy(tmp_path: Path) -> None:
    with _engine(tmp_path, _LOADED_START) as (_, ready, base_url):
        headers = {"X-Session-Token": str(ready["session_token"])}

        def start_work() -> None:
            with httpx.Client(base_url=base_url, trust_env=False, timeout=3) as load:
                assert load.post("/test-load", headers=headers).status_code == 200

        with (
            httpx.Client(base_url=base_url, trust_env=False, timeout=2) as client,
            ThreadPoolExecutor(max_workers=4) as workers,
        ):
            assert client.get(_HEALTH, headers=headers).status_code == 200
            tasks = [workers.submit(start_work) for _ in range(4)]
            deadline = perf_counter() + 5
            while client.get("/test-load", headers=headers).json()["active"] < 4:
                assert perf_counter() < deadline
                sleep(0.005)
            timings = []
            for _ in range(12):
                began = perf_counter()
                assert client.get(_HEALTH, headers=headers).status_code == 200
                timings.append((perf_counter() - began) * 1000)
            assert client.get("/test-load", headers=headers).json()["active"] == 4
            for task in tasks:
                task.result(timeout=3)
        print(f"Health under four busy workers: maximum {max(timings):.2f} ms")
        assert max(timings) <= 50


def test_stdin_eof_cancels_inflight_sync_and_reaps_provider_child(
    tmp_path: Path,
) -> None:
    with _engine(tmp_path, _INFLIGHT_SYNC_START) as (process, ready, base_url):
        headers = {"X-Session-Token": str(ready["session_token"])}
        with httpx.Client(base_url=base_url, trust_env=False, timeout=2) as client:
            response = client.post(
                "/api/v1/data/sync",
                headers=headers,
                json={
                    "provider": "baostock",
                    "start": "2025-06-03",
                    "end": "2025-06-05",
                },
            )
            assert response.status_code == 202
            marker = tmp_path / "adapter_pid.txt"
            deadline = perf_counter() + 3
            while not marker.is_file():
                assert perf_counter() < deadline
                sleep(0.01)
            child_pid = int(marker.read_text(encoding="utf-8"))
            assert process.stdin is not None
            began = perf_counter()
            process.stdin.close()
            assert process.wait(timeout=2) == 0
            elapsed = perf_counter() - began
            assert elapsed < 2
            _assert_exited(child_pid)


def test_health_latency_during_two_concurrent_backtests(tmp_path: Path) -> None:
    with _engine(tmp_path, _INFLIGHT_BACKTEST_START) as (_, ready, base_url):
        headers = {"X-Session-Token": str(ready["session_token"])}
        body = {
            "strategy_id": "a_share_mf_focus_v3",
            "start": "2025-06-03",
            "end": "2025-06-05",
        }
        with httpx.Client(base_url=base_url, trust_env=False, timeout=2) as client:
            responses = [
                client.post("/api/v1/backtests", headers=headers, json=body)
                for _ in range(2)
            ]
            assert all(response.status_code == 202 for response in responses)
            marker = tmp_path / "backtest_workers.txt"
            deadline = perf_counter() + 5
            while not marker.is_file() or marker.read_text(encoding="utf-8") != "2":
                assert perf_counter() < deadline
                sleep(0.01)
            timings = []
            for _ in range(12):
                began = perf_counter()
                assert client.get(_HEALTH, headers=headers).status_code == 200
                timings.append((perf_counter() - began) * 1000)
            for response in responses:
                job_id = response.json()["job"]["id"]
                cancelled = client.post(
                    f"/api/v1/jobs/{job_id}/cancel", headers=headers
                )
                assert cancelled.status_code == 200
        print(f"Health during two backtests: maximum {max(timings):.2f} ms")
        assert max(timings) <= 50


def test_export_openapi_cli_emits_all_operations(tmp_path: Path) -> None:
    workspace = tmp_path / "unused-workspace"
    command = shutil.which("quant-engine")
    assert command is not None
    result = subprocess.run(
        [command, "export-openapi"],
        cwd=Path(__file__).resolve().parents[2],
        env={
            **os.environ,
            "QUANT_WORKSPACE_DIR": str(workspace),
            "PYTHONUTF8": "1",
        },
        capture_output=True,
        check=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    schema = json.loads(result.stdout)
    assert schema["openapi"] == "3.1.0"
    operation_ids = [
        operation["operationId"]
        for route in schema["paths"].values()
        for operation in route.values()
    ]
    assert len(operation_ids) == len(set(operation_ids))
    assert set(operation_ids) == {
        "getSystemHealth",
        "listMarketVersions", "cleanupMarketVersions", "exportWorkspaceBackup",
        "previewWorkspaceBackup", "restoreWorkspaceBackup",
        "getSystemStatus",
        "getJob",
        "cancelJob",
        "getDataCoverage",
        "startDataSync",
        "getLatestRegime",
        "runScreening",
        "listScreeningSnapshots",
        "getScreeningSnapshot",
        "listStrategies",
        "setStrategyArchive",
        "setBacktestArchive",
        "deleteBacktest",
        "deleteStrategy",
        "deleteDataSyncRun",
        "startBacktest",
        "listBacktests",
        "getBacktestDetail",
        "getBacktestNav",
        "getBacktestQuantiles",
        "listBacktestTrades",
        "listDataSyncRuns",
        "getDataSyncRun",
        "listJournalTrades",
        "getJournalPerformance",
        "createJournalTrade",
        "batchCreateJournalTrades",
        "updateJournalTrade",
        "partialCloseJournalTrade",
        "deleteJournalTrade",
        "listTradingAccounts",
        "createTradingAccount",
        "updateTradingAccount",
        "deleteTradingAccount",
        "listAccountCashFlows",
        "createAccountCashFlow",
        "calibrateTradingAccount",
        "deleteAccountCashFlow",
        "claimUnassignedTrades",
        "updateScreeningCandidate",
        "listStockDirectory",
        "getStockBars",
        "getStockDailyRecords",
        "getStockAttribution",
        "getStrategyDetail",
        "validateStrategy",
        "createStrategy",
        "updateStrategy",
    }
    components = schema["components"]["schemas"]
    for path_item in schema["paths"].values():
        for operation in path_item.values():
            operation_id = operation["operationId"]
            success_schemas = []
            for status_code in ("200", "201", "202"):
                response = operation["responses"].get(status_code)
                if response is not None:
                    success_schemas.append(
                        response["content"]["application/json"]["schema"]
                    )
            assert success_schemas, operation_id
            for response_schema in success_schemas:
                if "$ref" in response_schema:
                    component_name = response_schema["$ref"].rsplit("/", 1)[-1]
                    assert components[component_name].get("properties"), operation_id
                else:
                    assert response_schema.get("properties"), operation_id
            for status_code in ("400", "401", "403", "404", "409", "422", "500"):
                error_schema = operation["responses"][status_code]["content"][
                    "application/json"
                ]["schema"]
                component_name = error_schema["$ref"].rsplit("/", 1)[-1]
                assert components[component_name].get("properties"), operation_id
    assert not workspace.exists()
    output_path = tmp_path / "schema" / "openapi.json"
    written = subprocess.run(
        [command, "export-openapi", "--output", str(output_path)],
        cwd=Path(__file__).resolve().parents[2],
        env={
            **os.environ,
            "QUANT_WORKSPACE_DIR": str(workspace),
            "PYTHONUTF8": "1",
        },
        capture_output=True,
        check=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    assert written.stdout == ""
    assert json.loads(output_path.read_text(encoding="utf-8")) == schema
    assert not workspace.exists()


def test_health_latency_during_real_flagship_backtests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import date, timedelta

    import polars as pl

    from quant_engine.config import initialize_workspace
    from quant_engine.data.store import ParquetStore

    monkeypatch.setenv("QUANT_WORKSPACE_DIR", str(tmp_path))
    config = initialize_workspace()
    store = ParquetStore(config.data_dir)
    n_stocks, n_days = 150, 260
    sessions: list[date] = []
    cur = date(2023, 1, 3)
    while len(sessions) < n_days:
        if cur.weekday() < 5:
            sessions.append(cur)
        cur += timedelta(days=1)
    codes = [f"{600000 + i:06d}.SH" for i in range(n_stocks)]
    store.write("trade_calendar", pl.DataFrame({"trade_date": sessions}))
    store.write(
        "stock_basic",
        pl.DataFrame(
            {
                "ts_code": codes,
                "name": codes,
                "exchange": ["SH"] * n_stocks,
                "board": ["MAIN"] * n_stocks,
                "industry_l1": [f"I{i % 10}" for i in range(n_stocks)],
                "list_date": [date(2018, 1, 2)] * n_stocks,
                "delist_date": pl.Series([None] * n_stocks, dtype=pl.Date),
                "is_delisted": [False] * n_stocks,
            }
        ),
    )
    idx_rows = [
        (ic, d, 4000.0 + j, 4010.0 + j, 3990.0 + j, 4000.0 + j, 0.001, 2e11)
        for ic in ("000300.SH", "000852.SH", "000985.CSI")
        for j, d in enumerate(sessions)
    ]
    store.write(
        "index_daily",
        pl.DataFrame(idx_rows, schema=store.schema("index_daily"), orient="row"),
    )
    base = pl.DataFrame({"ts_code": codes, "_i": list(range(n_stocks))}).join(
        pl.DataFrame({"trade_date": sessions, "_j": list(range(n_days))}), how="cross"
    )
    bars = (
        base.with_columns(
            close=(10.0 + (pl.col("_i") % 20) + pl.col("_j") * 0.01).cast(pl.Float64)
        )
        .with_columns(
            open=pl.col("close") * 0.998,
            high=pl.col("close") * 1.01,
            low=pl.col("close") * 0.99,
            pre_close=pl.col("close") * 0.999,
            adj_factor=pl.lit(1.0),
            volume=pl.lit(5e6),
            amount=pl.col("close") * 5e6,
            turnover_rate=pl.lit(2.0),
            total_mv=pl.col("close") * 2e8,
            circ_mv=pl.col("close") * 1.5e8,
            up_limit=(pl.col("close") * 1.1).round(2),
            down_limit=(pl.col("close") * 0.9).round(2),
            is_suspended=pl.lit(False),
            is_st=pl.lit(False),
        )
        .drop("_i", "_j")
    )
    for year in sorted({d.year for d in sessions}):
        store.write(
            "daily_bars", bars.filter(pl.col("trade_date").dt.year() == year), year=year
        )
    store.write(
        "valuation_daily",
        bars.select("ts_code", "trade_date", pl.lit(15.0).alias("pe_ttm")),
    )
    fin_rows = [
        (
            c,
            "FY",
            date(2022, 12, 31),
            date(2023, 3, 20),
            sessions[60],
            False,
            1e8,
            1e8,
            9e7,
            5e8,
            6e8,
            True,
            0,
            12.0,
            0.2,
            1.1,
            10.0,
            12.0,
            30.0,
        )
        for c in codes
    ]
    store.write(
        "financial_pit",
        pl.DataFrame(fin_rows, schema=store.schema("financial_pit"), orient="row"),
    )

    with _engine(tmp_path) as (_, ready, base_url):
        headers = {"X-Session-Token": str(ready["session_token"])}
        with httpx.Client(base_url=base_url, trust_env=False, timeout=10) as client:
            bodies = [
                {
                    "strategy_id": "a_share_mf_focus_v3",
                    "start": sessions[140].isoformat(),
                    "end": sessions[-1].isoformat(),
                },
                {
                    "strategy_id": "a_share_st_focus_v2",
                    "start": sessions[140].isoformat(),
                    "end": sessions[-1].isoformat(),
                },
            ]
            job_ids = []
            for body in bodies:
                resp = client.post("/api/v1/backtests", headers=headers, json=body)
                assert resp.status_code == 202
                job_ids.append(resp.json()["job"]["id"])
            timings: list[float] = []
            deadline = perf_counter() + 30.0
            while perf_counter() < deadline:
                began = perf_counter()
                assert client.get(_HEALTH, headers=headers).status_code == 200
                timings.append((perf_counter() - began) * 1000.0)
                statuses = [
                    client.get(f"/api/v1/jobs/{jid}", headers=headers).json()["status"]
                    for jid in job_ids
                ]
                if all(st in ("SUCCEEDED", "FAILED", "CANCELLED") for st in statuses):
                    assert all(st == "SUCCEEDED" for st in statuses), statuses
                    break
                sleep(0.01)
            assert timings
            assert max(timings) <= 50.0, f"max health latency {max(timings):.2f}ms"
