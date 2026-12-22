import json
import os
import subprocess
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from quant_engine.db.repositories import ManualTrade, WorkspaceRepository
from quant_engine.db.sqlite import initialize_database, transaction


def _sessions() -> list[date]:
    dates = [date(2025, 1, 2) + timedelta(days=offset) for offset in range(150)]
    return [day for day in dates if day.weekday() < 5][:90]


def _local_source(root: Path, days: list[date]) -> None:
    stocks = ["000001.SZ", "600000.SH"]
    reference = root / "reference"
    index = root / "market" / "index_daily"
    daily = root / "market" / "daily_bars" / "year=2025"
    reports = root / "fundamental"
    for directory in (reference, index, daily, reports):
        directory.mkdir(parents=True)
    pl.DataFrame({"trade_date": days}).write_parquet(
        reference / "trade_calendar.parquet"
    )
    pl.DataFrame(
        {
            "ts_code": stocks,
            "name": ["sample one", "sample two"],
            "list_date": [date(1999, 1, 4)] * 2,
            "industry_l1": ["sample"] * 2,
        }
    ).write_parquet(reference / "stock_basic.parquet")
    bars = []
    for asset, code in enumerate(stocks):
        for position, day in enumerate(days):
            close = 10.0 + asset + position * (0.02 + asset * 0.015)
            bars.append(
                {
                    "trade_date": day,
                    "ts_code": code,
                    "open": close,
                    "high": close * 1.01,
                    "low": close * 0.99,
                    "close": close,
                    "pre_close": close - 0.02,
                    "adj_factor": 1.0,
                    "volume": 1000.0,
                    "amount": close * 1000,
                    "turnover_rate": 1.0,
                    "total_mv": 1_000_000.0,
                    "circ_mv": 800_000.0,
                    "is_suspended": False,
                    "is_st": False,
                }
            )
    pl.DataFrame(bars).write_parquet(daily / "part.parquet")
    pl.DataFrame(
        [
            {
                "index_code": code,
                "trade_date": day,
                "close": 100 * (1 + growth) ** position,
                "amount": 10_000.0,
            }
            for position, day in enumerate(days)
            for code, growth in (
                ("000300.SH", 0.007),
                ("000852.SH", 0.003),
                ("000985.CSI", 0.005),
            )
        ]
    ).write_parquet(index / "part.parquet")
    pl.DataFrame(
        [
            {
                "ts_code": code,
                "report_period": period,
                "ann_date": days[offset],
                "net_profit_cum": profit,
                "equity_begin": 500_000.0,
                "equity_end": 510_000.0,
            }
            for code in stocks
            for period, offset, profit in (
                (date(2023, 12, 31), 1, 20_000.0),
                (date(2024, 12, 31), 15, 40_000.0),
            )
        ]
    ).write_parquet(reports / "financial_reports.parquet")


def _command(workspace: Path, *args: str, expected: int = 0) -> dict[str, Any]:
    launcher = Path(sys.executable).with_name(
        "quant-engine.exe" if os.name == "nt" else "quant-engine"
    )
    result = subprocess.run(
        [str(launcher), *args],
        capture_output=True,
        encoding="utf-8",
        timeout=45,
        env={
            **os.environ,
            "QUANT_WORKSPACE_DIR": str(workspace),
            "PYTHONIOENCODING": "utf-8",
        },
    )
    assert result.returncode == expected, result.stderr
    if expected != 0 and not result.stdout.strip():
        return {"error": result.stderr}
    data = json.loads(result.stdout)
    assert isinstance(data, dict)
    return data


def test_sync_industry_and_diagnostics_cli(tmp_path: Path) -> None:
    dates = _sessions()
    source, workspace = tmp_path / "input", tmp_path / "workspace"
    _local_source(source, dates)
    interval = ("--start", dates[0].isoformat(), "--end", dates[-1].isoformat())
    _command(
        workspace,
        "sync",
        "--provider",
        "local_parquet",
        "--source-dir",
        str(source),
        *interval,
    )
    # Free snapshots without delisting flags require --allow-missing-delisting.
    refused = _command(workspace, "industry-diagnostics", *interval, expected=1)[
        "error"
    ]
    assert "--allow-missing-delisting" in refused

    # Without history, static stock_basic.industry_l1 is NOT backfilled.
    before = _command(
        workspace, "industry-diagnostics", *interval, "--allow-missing-delisting"
    )
    assert not before["industry_coverage_eligible"]
    assert not before["formal_backtest_eligible"]
    assert before["rejection_reason"] == "NO_HISTORICAL_INDUSTRY_DATA"
    assert before["static_stock_basic_summary"]["static_only_not_backfilled"] is True

    # Import dated industry snapshots via local_parquet.
    ind_drop = tmp_path / "ind_drop"
    (ind_drop / "reference").mkdir(parents=True)
    pl.DataFrame(
        {
            "ts_code": ["000001.SZ", "600000.SH"],
            "classification": ["证监会行业分类"] * 2,
            "industry_code": ["J66", "J66"],
            "industry_name": ["货币金融服务"] * 2,
            "source": ["local_parquet"] * 2,
            "known_at": ["2026-12-19T00:00:00Z"] * 2,
            "evidence_date": [dates[0], dates[0]],
            "effective_start": [dates[0], dates[0]],
            "effective_end": pl.Series([None, None], dtype=pl.Date),
            "snapshot_version": ["local:v1"] * 2,
        }
    ).write_parquet(ind_drop / "reference/industry_history.parquet")
    synced = _command(
        workspace,
        "sync-industry",
        "--provider",
        "local_parquet",
        "--source-dir",
        str(ind_drop),
    )
    assert synced["total_history_rows"] == 2
    assert synced["earliest_evidence_date"] == dates[0].isoformat()

    after = _command(
        workspace, "industry-diagnostics", *interval, "--allow-missing-delisting"
    )
    assert after["snapshot_count"] == 1
    assert after["earliest_evidence_date"] == dates[0].isoformat()
    # Only 2 stocks (<10 scorable industries), so eligibility remains False.
    assert not after["industry_coverage_eligible"]
    assert after["rejection_reason"] == "NO_USABLE_INDUSTRY_INTERVAL"


def test_four_installed_commands_share_the_workspace_and_record_results(
    tmp_path: Path,
) -> None:
    dates = _sessions()
    source, workspace = tmp_path / "input", tmp_path / "workspace"
    _local_source(source, dates)
    run = _command(
        workspace,
        "sync",
        "--provider",
        "local_parquet",
        "--source-dir",
        str(source),
        "--start",
        dates[0].isoformat(),
        "--end",
        dates[-1].isoformat(),
    )
    assert run["status"] == "DONE" and run["run"]["checkpoints"]["DONE"] >= 4
    regime = _command(workspace, "regime", "--date", dates[-1].isoformat())
    assert regime["regime"]["confirmed_regime"] == "BULL_LARGE"

    spoof = workspace / "strategies" / "a_share_mf_focus_v3.yaml"
    canonical = (
        Path(__file__).resolve().parents[4]
        / "strategies/builtin/a_share_mf_focus_v3.yaml"
    )
    canonical_text = canonical.read_text(encoding="utf-8")
    shadow = dict(yaml.safe_load(canonical_text), version="shadow")
    spoof.write_text(yaml.safe_dump(shadow), encoding="utf-8")
    arguments = ("screen", "--date", dates[-1].isoformat(), "--override", "OSC_SMALL")
    rejected = _command(workspace, *arguments, "--strategy", str(spoof), expected=1)
    assert "uses a built-in ID" in rejected["error"]
    plugin = canonical.parents[1] / "examples" / "custom_factor_template.py"
    plugin_args = (*arguments, "--plugin", str(plugin))
    assert (
        "--trust-plugin-sha256"
        in _command(workspace, *plugin_args, expected=1)["error"]
    )
    assert (
        "mismatch"
        in _command(
            workspace, *plugin_args, "--trust-plugin-sha256", "0" * 64, expected=1
        )["error"]
    )
    digest = sha256(plugin.read_bytes()).hexdigest()
    assert _command(workspace, *plugin_args, "--trust-plugin-sha256", digest)[
        "trusted_plugin_sha256"
    ] == [digest]
    screen = _command(workspace, *arguments)
    assert screen["auto_regime"] == "BULL_LARGE"
    assert screen["effective_regime"] == "OSC_SMALL" and screen["is_manual_override"]
    assert screen["strategy"] == "a_share_mf_focus_v3"
    with transaction(workspace / "workspace.db", immediate=True) as db:
        version, is_builtin, saved = db.execute(
            "SELECT version, is_builtin, yaml_content FROM strategies "
            "WHERE id='a_share_mf_focus_v3'"
        ).fetchone()
        assert version and is_builtin and saved == canonical.read_text(encoding="utf-8")

    backtest = _command(workspace, "backtest", "--strategy", "a_share_mf_focus_v3")
    assert set(path.name for path in Path(backtest["artifact_dir"]).iterdir()) == {
        "quantile_stats.parquet",
        "daily_nav.parquet",
        "trades.parquet",
        "audit_summary.json",
    }
    assert backtest["audit"]["pit_mode"] == "EXACT_ANN_DATE"
    repository = WorkspaceRepository(workspace / "workspace.db")
    saved_bt = repository.backtest_run(backtest["run_id"])
    assert saved_bt is not None and saved_bt["artifact_dir"] == backtest["artifact_dir"]
    assert repository.strategy("a_share_mf_focus_v3") is not None
    custom = dict(shadow, id="custom_cli")
    custom_path = spoof.parent / "custom_cli.yml"
    custom_path.write_text(yaml.safe_dump(custom), encoding="utf-8")
    custom_result = _command(workspace, *arguments, "--strategy", "custom_cli")
    assert custom_result["strategy"] == "custom_cli"


def test_sync_partial_returns_machine_readable_error_and_checkpoint(
    tmp_path: Path,
) -> None:
    data = _command(
        tmp_path,
        "sync",
        "--provider",
        "local_parquet",
        "--source-dir",
        str(tmp_path / "missing"),
        "--start",
        "2025-01-02",
        "--end",
        "2025-01-03",
        expected=1,
    )
    assert data["status"] == "PARTIAL" and data["run"]["checkpoints"]["FAILED"] == 1
    assert data["failures"][0]["message"] == "SYNC_PLAN_FAILED"
    assert str(tmp_path) not in json.dumps(data)
    with transaction(tmp_path / "workspace.db") as db:
        scope = db.execute("SELECT sync_scope FROM data_sync_runs").fetchone()[0]
        assert str(tmp_path) not in scope


def test_manual_journal_repository_uses_distinct_user_records(tmp_path: Path) -> None:
    path = tmp_path / "workspace.db"
    initialize_database(path)
    repository = WorkspaceRepository(path)
    trade_id = repository.record_trade(
        ManualTrade("600000.SH", date(2025, 6, 3), 10.5, 100)
    )
    record = repository.journal_trade(trade_id)
    assert record is not None
    assert (record["ts_code"], record["entry_date"], record["entry_shares"]) == (
        "600000.SH",
        "2025-06-03",
        100,
    )
