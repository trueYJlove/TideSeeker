"""Logical business records; never install SQLite pages or incoming SQL."""

import json
import math
import re
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import polars as pl
import yaml

from quant_engine.backtest.portfolio import _NAV_SCHEMA, _TRADE_SCHEMA
from quant_engine.backtest.quantile import _OUTPUT
from quant_engine.config import WorkspaceConfig
from quant_engine.data.generations import GenerationBusyError
from quant_engine.db.sqlite import DB_SCHEMA_VERSION, initialize_database, transaction
from quant_engine.factors.registry import FactorRegistry
from quant_engine.strategy.schema import BUILTIN_STRATEGIES, parse_strategy

# Portable business-record layout; v10 adds trading_accounts, account_cash_flows,
# and trade_journal.account_id.
DB_VERSION = 8
# Foreign-key order. Job envelopes, checkpoints, paths, messages and recovery
# intents are not business data. Keep the provenance row used by coverage.
TABLES = (
    "strategies",
    "purged_strategies",
    "daily_screening_snapshots",
    "screening_candidates",
    "screening_annotations",
    "trading_accounts",
    "account_cash_flows",
    "trade_journal",
    "backtest_runs",
    "sync_provenance",
)
_ARTIFACT_SCHEMAS = {
    "daily_nav.parquet": _NAV_SCHEMA,
    "trades.parquet": _TRADE_SCHEMA,
    "quantile_stats.parquet": _OUTPUT,
}
ARTIFACTS = (*_ARTIFACT_SCHEMAS, "audit_summary.json")
MAX_ROW = 4 * 1024 * 1024
MAX_YAML = 256 * 1024


def require(test: bool) -> None:
    if not test:
        raise ValueError("Invalid or unsupported workspace backup")


def safe_identifier(value: str) -> bool:
    return bool(
        re.fullmatch("[A-Za-z0-9_-]{1,128}", value)
        and not re.fullmatch("CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", value.upper())
    )


def table_file(name: str) -> str:
    return f"records/{name}.jsonl"


def _columns(db: sqlite3.Connection, table: str) -> dict[str, str]:
    # table is an internal constant, never a value read from an archive.
    return {row[1]: row[2] for row in db.execute(f"PRAGMA table_info({table})")}


def capture(
    config: WorkspaceConfig, writer: sqlite3.Connection, stage: Path
) -> set[str]:
    """Called with generation lease and IMMEDIATE transaction held by the caller."""
    if writer.execute(
        """SELECT 1 WHERE EXISTS (SELECT 1 FROM background_jobs
            WHERE status IN ('RUNNING', 'QUEUED'))
        OR EXISTS (SELECT 1 FROM data_sync_runs WHERE status='RUNNING')
        OR EXISTS (SELECT 1 FROM pending_backtest_purges)"""
    ).fetchone():
        raise GenerationBusyError()
    (stage / "records").mkdir()
    runs: set[str] = set()
    # Backup from a second WAL reader (backing up the writer transaction hangs).
    # SQLite's private temp DB can spill to disk. No raw pages enter the archive.
    with closing(sqlite3.connect("")) as snapshot:
        with closing(
            sqlite3.connect(config.database_path.as_uri() + "?mode=ro", uri=True)
        ) as reader:
            reader.backup(snapshot)
        version = snapshot.execute("PRAGMA user_version").fetchone()
        require(version == (DB_SCHEMA_VERSION,))
        require(snapshot.execute("PRAGMA integrity_check").fetchone() == ("ok",))
        for table in TABLES:
            columns = list(_columns(snapshot, table))
            with (stage / table_file(table)).open("xb") as file:
                for row in snapshot.execute(f"SELECT * FROM {table}"):
                    values = dict(zip(columns, row, strict=True))
                    if table == "backtest_runs":
                        run = values["id"]
                        require(safe_identifier(run))
                        relative = f"backtest_artifacts/{run}"
                        require(Path(values["artifact_dir"]) == config.root / relative)
                        values["artifact_dir"] = relative
                        runs.add(run)
                    line = json.dumps(values, ensure_ascii=False, allow_nan=False)
                    data = (line + "\n").encode("utf-8")
                    require(len(data) <= MAX_ROW)
                    file.write(data)
    return runs


def _strategy(name: str, content: str, registry: FactorRegistry) -> str:
    require(safe_identifier(name) and len(content.encode("utf-8")) <= MAX_YAML)
    # Portable strategies are declarative. Reject aliases before construction,
    # and do not load any workspace plugin to satisfy an unknown factor.
    try:
        require(
            not any(isinstance(token, yaml.AliasToken) for token in yaml.scan(content))
        )
        parsed = parse_strategy(content, registry)
    except yaml.YAMLError as error:
        raise ValueError("Invalid strategy") from error
    require(parsed.id == name)
    return parsed.version


def _verify_business(
    db: sqlite3.Connection,
    stage: Path,
    file_strategies: set[str],
    *,
    verify_artifact_schemas: bool = True,
) -> tuple[int, int, int]:
    registry = FactorRegistry()
    ids: set[str] = set()
    for path in file_strategies:
        name = Path(path).stem
        _strategy(name, (stage / path).read_text(encoding="utf-8-sig"), registry)
        require(name not in ids)
        ids.add(name)
    for name, content, digest, version, builtin in db.execute(
        "SELECT id,yaml_content,content_hash,version,is_builtin FROM strategies"
    ):
        require(_strategy(name, content, registry) == version)
        require(sha256(content.encode()).hexdigest() == digest)
        if builtin:
            require((BUILTIN_STRATEGIES / f"{name}.yaml").is_file())
        ids.add(name)
    expected: set[str] = set()
    for run, digest, summary in db.execute(
        "SELECT id,strategy_hash,summary_metrics_json FROM backtest_runs"
    ):
        root = stage / "backtest_artifacts" / run
        audit = json.loads((root / "audit_summary.json").read_text(encoding="utf-8"))
        require(isinstance(audit, dict) and audit == json.loads(summary))
        require(
            audit.get("run_id", run) == run and audit.get("strategy_hash") == digest
        )
        if verify_artifact_schemas:
            for filename, schema in _ARTIFACT_SCHEMAS.items():
                require(pl.read_parquet_schema(root / filename) == pl.Schema(schema))
        expected.add(run)
    require(db.execute("SELECT count(*) FROM sync_provenance").fetchone() == (1,))
    require(db.execute("PRAGMA foreign_key_check").fetchone() is None)
    require(db.execute("PRAGMA integrity_check").fetchone() == ("ok",))
    return (
        len(ids),
        len(expected),
        int(db.execute("SELECT count(*) FROM trade_journal").fetchone()[0]),
    )


def _valid_cell(value: object, kind: str) -> bool:
    if value is None:
        return True
    if kind == "TEXT":
        return isinstance(value, str)
    if kind == "INTEGER":
        return type(value) is int and -(2**63) <= value < 2**63
    return kind == "REAL" and isinstance(value, float) and math.isfinite(value)


def rebuild(
    stage: Path,
    root: Path,
    paths: set[str],
    *,
    verify_artifact_schemas: bool = True,
) -> tuple[int, int, int]:
    """Build a new local database and bind every path to the eventual workspace."""
    database = stage / "workspace.db"
    initialize_database(database)
    expected_artifacts: set[str] = set()
    with transaction(database, immediate=True) as db:
        require(db.execute("PRAGMA user_version").fetchone() == (DB_SCHEMA_VERSION,))
        db.execute("DELETE FROM sync_provenance")
        for table in TABLES:
            columns = _columns(db, table)
            insert = f"INSERT INTO {table} VALUES ({','.join('?' for _ in columns)})"
            path = stage / table_file(table)
            with path.open("rb") as file:
                while line := file.readline(MAX_ROW + 1):
                    require(len(line) <= MAX_ROW)
                    row = json.loads(line)
                    require(isinstance(row, dict) and row.keys() == columns.keys())
                    require(
                        all(
                            _valid_cell(row[key], kind) for key, kind in columns.items()
                        )
                    )
                    # JSON subdocuments are consumed later by detail endpoints;
                    # reject malformed rows even if the outer manifest is intact.
                    require(
                        (
                            json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n"
                        ).encode()
                        == line
                    )
                    for key, value in row.items():
                        if key.endswith("_json") and value is not None:
                            shape = list if key == "risk_tags_json" else dict
                            parsed = json.loads(value)
                            require(isinstance(parsed, shape))
                            json.dumps(parsed, allow_nan=False)
                    if table == "backtest_runs":
                        run = row["id"]
                        require(isinstance(run, str) and safe_identifier(run))
                        relative = f"backtest_artifacts/{run}"
                        require(row["artifact_dir"] == relative)
                        row["artifact_dir"] = str(root / relative)
                        expected_artifacts.update(
                            f"{relative}/{name}" for name in ARTIFACTS
                        )
                    db.execute(insert, [row[key] for key in columns])
            path.unlink()
        require(
            expected_artifacts
            == {p for p in paths if p.startswith("backtest_artifacts/")}
        )
        (stage / "records").rmdir()
        return _verify_business(
            db,
            stage,
            {p for p in paths if p.startswith("strategies/")},
            verify_artifact_schemas=verify_artifact_schemas,
        )
