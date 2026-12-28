"""Persist and read V0.1 workspace business records using SQLite transactions."""

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal

import yaml

from quant_engine.backtest.portfolio import rebalance_interval
from quant_engine.data.sync_errors import public_sync_diagnostic, public_sync_error
from quant_engine.db.sqlite import transaction
from quant_engine.db.sync_history import check_sync_run_id
from quant_engine.strategy.router import DailyScreen
from quant_engine.strategy.schema import BUILTIN_STRATEGIES, StrategyConfig

JobType = Literal["SYNC", "BACKTEST"]
JobStatus = Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"]


class ArchivedStrategyError(ValueError):
    """A concurrent archive superseded a strategy accepted before submission."""


def strategy_revision_floor(db: sqlite3.Connection, strategy_id: str) -> int:
    """Recreating the same ID and YAML must not revive old delete requests."""
    row = db.execute(
        "SELECT last_revision FROM purged_strategies WHERE id=?", (strategy_id,)
    ).fetchone()
    return int(row[0]) + 1 if row else 0


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class ManualTrade:
    ts_code: str
    entry_date: date
    entry_price: float
    entry_shares: int
    exit_date: date | None = None
    exit_price: float | None = None
    exit_shares: int | None = None
    model_rank_at_entry: int | None = None
    regime_at_entry: str | None = None
    realized_return_pct: float | None = None
    benchmark_topk_return_pct: float | None = None
    snapshot_id: int | None = None
    note: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    realized_return_source: Literal["UNKNOWN", "PENDING", "RAW", "ADJUSTED"] = "UNKNOWN"
    benchmark_source: Literal["UNKNOWN", "AUTO", "MANUAL"] = "UNKNOWN"
    account_id: int | None = None


def _public_sync_run(row: sqlite3.Row) -> dict[str, object]:
    result = dict(row)
    review_raw = result.pop("review_issues_json")
    result["publication_held"] = review_raw is not None and row["status"] not in {
        "DONE",
        "SUCCEEDED",
    }
    if row["provider"] == "local_parquet":
        # Older run scopes contain the absolute source path used for resume.
        result["sync_scope"] = str(row["sync_scope"]).split(":local_parquet:", 1)[0]
    return result


class WorkspaceRepository:
    def __init__(self, database_path: Path) -> None:
        self._path = database_path

    def sync_run(self, run_id: str) -> dict[str, object] | None:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM data_sync_runs WHERE id=?", (run_id,)
            ).fetchone()
            if row is None:
                return None
            counts = db.execute(
                """SELECT status, COUNT(*) FROM sync_checkpoints
                WHERE run_id=? GROUP BY status""",
                (run_id,),
            )
            return {
                **_public_sync_run(row),
                "checkpoints": {status: count for status, count in counts},
            }

    def list_sync_runs(
        self, limit: int, offset: int, status: str | None = None
    ) -> dict[str, object]:
        where = " WHERE status=?" if status is not None else ""
        parameters: list[object] = [status] if status is not None else []
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            total = int(
                db.execute(
                    f"SELECT COUNT(*) FROM data_sync_runs{where}", parameters
                ).fetchone()[0]
            )
            rows = list(
                db.execute(
                    f"""SELECT * FROM data_sync_runs{where}
                    ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?""",
                    [*parameters, limit, offset],
                )
            )
            counts_by_run: dict[str, dict[str, int]] = {}
            if rows:
                run_ids = [str(row["id"]) for row in rows]
                placeholders = ",".join("?" for _ in run_ids)
                for run_id, state, count in db.execute(
                    f"""SELECT run_id, status, COUNT(*) FROM sync_checkpoints
                    WHERE run_id IN ({placeholders}) GROUP BY run_id, status""",
                    run_ids,
                ):
                    counts_by_run.setdefault(str(run_id), {})[str(state)] = int(count)
            items: list[dict[str, object]] = []
            for row in rows:
                item = _public_sync_run(row)
                counts = counts_by_run.get(str(item["id"]), {})
                total_checkpoints = sum(counts.values())
                items.append(
                    {
                        **item,
                        "has_delisted": bool(item["has_delisted"])
                        if item["has_delisted"] is not None
                        else None,
                        "checkpoints": {
                            "total": total_checkpoints,
                            "done": counts.get("DONE", 0),
                            "failed": counts.get("FAILED", 0),
                            "pending": counts.get("PENDING", 0),
                        },
                    }
                )
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    def sync_run_detail(
        self, run_id: str, limit: int = 50, offset: int = 0
    ) -> dict[str, object] | None:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM data_sync_runs WHERE id=?", (run_id,)
            ).fetchone()
            if row is None:
                return None
            total = db.execute(
                "SELECT COUNT(*) FROM sync_checkpoints WHERE run_id=?", (run_id,)
            ).fetchone()[0]
            checkpoints = [
                {
                    **dict(checkpoint),
                    "error_message": public_sync_error(checkpoint["error_message"]),
                    **public_sync_diagnostic(checkpoint["error_message"]),
                }
                for checkpoint in db.execute(
                    """SELECT sync_scope, partition_key, status, rows_fetched,
                    retry_count, error_message FROM sync_checkpoints WHERE run_id=?
                    ORDER BY CASE WHEN status = 'FAILED' THEN 0 ELSE 1 END,
                    sync_scope, partition_key LIMIT ? OFFSET ?""",
                    (run_id, limit, offset),
                )
            ]
            return {
                **_public_sync_run(row),
                "review_issues": json.loads(row["review_issues_json"] or "[]"),
                "total": total,
                "limit": limit,
                "offset": offset,
                "has_delisted": bool(row["has_delisted"])
                if row["has_delisted"] is not None
                else None,
                "checkpoints": checkpoints,
            }

    def strategy(self, strategy_id: str) -> dict[str, object] | None:
        return self._record("SELECT * FROM strategies WHERE id=?", strategy_id)

    def file_strategy_revision(self, strategy_id: str) -> int:
        with transaction(self._path) as db:
            return strategy_revision_floor(db, strategy_id)

    def list_strategies(self, archived: bool = False) -> list[dict[str, object]]:
        """Merge database records with builtin and workspace YAML metadata."""
        strategies: dict[str, dict[str, object]] = {}
        builtin_dir = BUILTIN_STRATEGIES
        for directory, is_builtin in (
            (builtin_dir, True),
            (self._path.parent / "strategies", False),
        ):
            # Archiving a file-only strategy pins it in SQLite, so the archive
            # need only check bundled names for precedence, not local YAML.
            if (archived and not is_builtin) or not directory.is_dir():
                continue
            for path in sorted((*directory.glob("*.yaml"), *directory.glob("*.yml"))):
                try:
                    content = path.read_text(encoding="utf-8-sig")
                    document = yaml.safe_load(content)
                except (OSError, yaml.YAMLError):
                    continue
                if not isinstance(document, dict):
                    continue
                strategy_id, version = document.get("id"), document.get("version")
                if not isinstance(strategy_id, str) or not isinstance(version, str):
                    continue
                if not is_builtin and strategies.get(strategy_id, {}).get("is_builtin"):
                    continue
                strategies[strategy_id] = {
                    "id": strategy_id,
                    "version": version,
                    "is_builtin": is_builtin,
                    "is_active": True,
                    "content_hash": sha256(content.encode("utf-8")).hexdigest(),
                    "updated_at": None,
                    "archived_at": None,
                    "record_revision": 0,
                }
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            custom_ids = [
                strategy_id
                for strategy_id, item in strategies.items()
                if not item["is_builtin"]
            ]
            if custom_ids:
                placeholders = ",".join("?" for _ in custom_ids)
                floors = {
                    str(strategy_id): int(last_revision) + 1
                    for strategy_id, last_revision in db.execute(
                        f"""SELECT id, last_revision
                        FROM purged_strategies WHERE id IN ({placeholders})""",
                        custom_ids,
                    )
                }
                for strategy_id in custom_ids:
                    strategies[strategy_id]["record_revision"] = floors.get(
                        strategy_id, 0
                    )
            for row in db.execute(
                """SELECT id, version, content_hash, is_builtin, is_active, updated_at,
                       archived_at, record_revision
                FROM strategies"""
            ):
                stored = dict(row)
                current = strategies.get(str(stored["id"]))
                if current is not None and current.get("is_builtin"):
                    continue
                if bool(stored["is_builtin"]):
                    continue
                strategies[str(stored["id"])] = {
                    **stored,
                    "is_builtin": bool(stored["is_builtin"]),
                    "is_active": bool(stored["is_active"])
                    and stored["archived_at"] is None,
                }
        # Filter after merging: an archived local override must also mask its YAML.
        return sorted(
            (
                item
                for item in strategies.values()
                if (item["archived_at"] is not None) == archived
            ),
            key=lambda item: str(item["id"]),
        )

    def list_screening_snapshots(
        self,
        strategy_id: str | None,
        start: date | None,
        end: date | None,
        limit: int,
        offset: int,
    ) -> dict[str, object]:
        clauses: list[str] = []
        parameters: list[object] = []
        if strategy_id is not None:
            clauses.append("strategy_id=?")
            parameters.append(strategy_id)
        if start is not None:
            clauses.append("trade_date>=?")
            parameters.append(start.isoformat())
        if end is not None:
            clauses.append("trade_date<=?")
            parameters.append(end.isoformat())
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            total = int(
                db.execute(
                    f"SELECT COUNT(*) FROM daily_screening_snapshots{where}",
                    parameters,
                ).fetchone()[0]
            )
            rows = db.execute(
                f"""SELECT id, trade_date, strategy_id, auto_regime,
                effective_regime, is_manual_override, active_sub_strategy,
                universe_size FROM daily_screening_snapshots{where}
                ORDER BY trade_date DESC, id DESC LIMIT ? OFFSET ?""",
                [*parameters, limit, offset],
            )
            items = [
                {**dict(row), "is_manual_override": bool(row["is_manual_override"])}
                for row in rows
            ]
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    def get_screening_snapshot(self, snapshot_id: int) -> dict[str, object] | None:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            snapshot = db.execute(
                "SELECT * FROM daily_screening_snapshots WHERE id=?", (snapshot_id,)
            ).fetchone()
            if snapshot is None:
                return None
            candidates = db.execute(
                """SELECT ts_code, rank_no, total_score, factor_breakdown_json,
                risk_tags_json, user_action, user_note FROM screening_candidates
                LEFT JOIN screening_annotations USING (snapshot_id, ts_code)
                WHERE snapshot_id=? ORDER BY rank_no, ts_code""",
                (snapshot_id,),
            )
            raw_guidance = (
                snapshot["guidance_json"]
                if "guidance_json" in snapshot.keys()
                else None
            )
            guidance: dict[str, object] = {}
            if isinstance(raw_guidance, str) and raw_guidance:
                try:
                    parsed = json.loads(raw_guidance)
                    if isinstance(parsed, dict):
                        guidance = parsed
                except json.JSONDecodeError:
                    guidance = {}
            payload = dict(snapshot)
            payload.pop("guidance_json", None)
            return {
                **payload,
                "is_manual_override": bool(snapshot["is_manual_override"]),
                "target_exposure": guidance.get("target_exposure"),
                "target_positions": guidance.get("target_positions"),
                "max_position_weight": guidance.get("max_position_weight"),
                "market_vol_20d": guidance.get("market_vol_20d"),
                "sell_rank_buffer": guidance.get("sell_rank_buffer"),
                "rebalance_period_days": guidance.get("rebalance_period_days"),
                "exposure_mode": guidance.get("exposure_mode"),
                "candidates": [
                    {
                        "ts_code": row["ts_code"],
                        "rank_no": row["rank_no"],
                        "total_score": row["total_score"],
                        "factor_breakdown": json.loads(row["factor_breakdown_json"]),
                        "risk_tags": json.loads(row["risk_tags_json"]),
                        "user_action": row["user_action"],
                        "user_note": row["user_note"],
                    }
                    for row in candidates
                ],
            }

    def update_screening_candidate(
        self, snapshot_id: int, ts_code: str, values: Mapping[str, object]
    ) -> dict[str, object] | None:
        columns = {"user_action", "user_note"}
        if not values or set(values) - columns:
            raise ValueError("Only candidate review fields can be updated")
        assignments = ", ".join(f"{column}=excluded.{column}" for column in values)
        with transaction(self._path, immediate=True) as db:
            cursor = db.execute(
                f"""INSERT INTO screening_annotations
                (snapshot_id, ts_code, user_action, user_note)
                SELECT snapshot_id, ts_code, ?, ? FROM screening_candidates
                WHERE snapshot_id=? AND ts_code=?
                ON CONFLICT(snapshot_id, ts_code) DO UPDATE SET {assignments}""",
                (
                    values.get("user_action"),
                    values.get("user_note"),
                    snapshot_id,
                    ts_code,
                ),
            )
            if cursor.rowcount == 0:
                return None
            db.row_factory = sqlite3.Row
            row = db.execute(
                """SELECT snapshot_id, ts_code, rank_no, total_score,
                factor_breakdown_json, risk_tags_json, user_action, user_note
                FROM screening_candidates
                LEFT JOIN screening_annotations USING (snapshot_id, ts_code)
                WHERE snapshot_id=? AND ts_code=?""",
                (snapshot_id, ts_code),
            ).fetchone()
            assert row is not None
            return {
                "snapshot_id": row["snapshot_id"],
                "ts_code": row["ts_code"],
                "rank_no": row["rank_no"],
                "total_score": row["total_score"],
                "factor_breakdown": json.loads(row["factor_breakdown_json"]),
                "risk_tags": json.loads(row["risk_tags_json"]),
                "user_action": row["user_action"],
                "user_note": row["user_note"],
            }

    def snapshot_candidate_codes(self, snapshot_id: int) -> list[str]:
        with transaction(self._path) as db:
            return [
                str(row[0])
                for row in db.execute(
                    """SELECT ts_code FROM screening_candidates WHERE snapshot_id=?
                    ORDER BY rank_no, ts_code""",
                    (snapshot_id,),
                )
            ]

    def stock_snapshot_attribution(
        self,
        ts_code: str,
        *,
        snapshot_id: int | None = None,
        strategy_id: str | None = None,
        trade_date: date | None = None,
    ) -> dict[str, object] | None:
        clauses = ["c.ts_code=?"]
        parameters: list[object] = [ts_code]
        if snapshot_id is not None:
            clauses.append("s.id=?")
            parameters.append(snapshot_id)
        else:
            if strategy_id is not None:
                clauses.append("s.strategy_id=?")
                parameters.append(strategy_id)
            if trade_date is not None:
                clauses.append("s.trade_date=?")
                parameters.append(trade_date.isoformat())
        if snapshot_id is not None or (
            strategy_id is not None and trade_date is not None
        ):
            order = "s.is_manual_override ASC, s.id DESC"
        else:
            order = "s.trade_date DESC, s.is_manual_override ASC, s.id DESC"
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                f"""SELECT s.id AS snapshot_id, s.trade_date, s.strategy_id,
                s.effective_regime, s.is_manual_override, c.rank_no, c.total_score,
                s.strategy_version, s.strategy_hash, s.factor_weights_json,
                c.factor_breakdown_json, c.risk_tags_json, a.user_action, a.user_note
                FROM daily_screening_snapshots s
                JOIN screening_candidates c ON c.snapshot_id=s.id
                LEFT JOIN screening_annotations a
                ON a.snapshot_id=s.id AND a.ts_code=c.ts_code
                WHERE {" AND ".join(clauses)} ORDER BY {order} LIMIT 1""",
                parameters,
            ).fetchone()
            return dict(row) if row is not None else None

    def recent_stock_appearances(
        self, ts_code: str, limit: int = 10
    ) -> list[dict[str, object]]:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    """SELECT s.id AS snapshot_id, s.trade_date, s.strategy_id,
                    s.effective_regime AS regime, c.rank_no, c.total_score
                    FROM daily_screening_snapshots s
                    JOIN screening_candidates c ON c.snapshot_id=s.id
                    WHERE c.ts_code=?
                    ORDER BY s.trade_date DESC, s.id DESC LIMIT ?""",
                    (ts_code, limit),
                )
            ]

    def related_stock_trades(self, ts_code: str) -> list[dict[str, object]]:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    """SELECT * FROM trade_journal WHERE ts_code=?
                    ORDER BY entry_date DESC, id DESC""",
                    (ts_code,),
                )
            ]

    def list_open_trades_for_strategy(
        self, strategy_id: str, as_of: date
    ) -> list[dict[str, object]]:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    """SELECT t.*, s.strategy_id AS linked_strategy_id
                    FROM trade_journal t
                    LEFT JOIN daily_screening_snapshots s ON s.id = t.snapshot_id
                    WHERE t.exit_date IS NULL
                      AND t.entry_date <= ?
                      AND (s.strategy_id = ? OR t.snapshot_id IS NULL)
                    ORDER BY t.entry_date ASC, t.id ASC""",
                    (as_of.isoformat(), strategy_id),
                )
            ]

    def list_open_trades_for_account(
        self, account_id: int, as_of: date
    ) -> list[dict[str, object]]:
        day = as_of.isoformat()
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    """SELECT t.*, s.strategy_id AS linked_strategy_id
                    FROM trade_journal t
                    LEFT JOIN daily_screening_snapshots s ON s.id = t.snapshot_id
                    WHERE t.account_id = ?
                      AND t.entry_date <= ?
                      AND (t.exit_date IS NULL OR t.exit_date > ?)
                    ORDER BY t.entry_date ASC, t.id ASC""",
                    (account_id, day, day),
                )
            ]

    def get_trading_account(self, account_id: int) -> dict[str, object] | None:
        return self._record(
            "SELECT * FROM trading_accounts WHERE id=?", account_id
        )

    def list_trading_accounts(self) -> list[dict[str, object]]:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    """SELECT * FROM trading_accounts
                    ORDER BY is_default DESC, id ASC"""
                )
            ]

    def list_account_cash_flows(
        self, account_id: int, *, as_of: date | None = None
    ) -> list[dict[str, object]]:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            if as_of is not None:
                return [
                    dict(row)
                    for row in db.execute(
                        """SELECT * FROM account_cash_flows
                        WHERE account_id = ? AND flow_date <= ?
                        ORDER BY flow_date ASC, id ASC""",
                        (account_id, as_of.isoformat()),
                    )
                ]
            return [
                dict(row)
                for row in db.execute(
                    """SELECT * FROM account_cash_flows
                    WHERE account_id = ?
                    ORDER BY flow_date ASC, id ASC""",
                    (account_id,),
                )
            ]

    def unassigned_trade_counts(self) -> tuple[int, int]:
        with transaction(self._path) as db:
            row = db.execute(
                """SELECT COUNT(*),
                    COALESCE(SUM(CASE WHEN exit_date IS NULL THEN 1 ELSE 0 END), 0)
                FROM trade_journal WHERE account_id IS NULL"""
            ).fetchone()
            assert row is not None
            return int(row[0]), int(row[1])

    def list_backtest_runs(
        self,
        strategy_id: str | None,
        limit: int,
        offset: int,
        archived: bool = False,
    ) -> dict[str, object]:
        where = " WHERE (archived_at IS NOT NULL)=?"
        parameters: list[object] = [archived]
        if strategy_id is not None:
            where += " AND strategy_id=?"
            parameters.append(strategy_id)
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            total = int(
                db.execute(
                    f"SELECT COUNT(*) FROM backtest_runs{where}", parameters
                ).fetchone()[0]
            )
            rows = db.execute(
                f"""SELECT id AS run_id, strategy_id, start_date, end_date,
                summary_metrics_json, pit_mode, has_delisted_data, created_at,
                archived_at, record_revision
                FROM backtest_runs{where}
                ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?""",
                [*parameters, limit, offset],
            )
            items = []
            for row in rows:
                try:
                    metrics = json.loads(row["summary_metrics_json"] or "{}")
                except json.JSONDecodeError:
                    metrics = {}
                if not isinstance(metrics, dict):
                    metrics = {}
                items.append(
                    {
                        "run_id": row["run_id"],
                        "archived_at": row["archived_at"],
                        "record_revision": row["record_revision"],
                        "strategy_id": row["strategy_id"],
                        # Never infer a historical version from the live strategy.
                        "strategy_version": metrics.get("strategy_version"),
                        "start_date": row["start_date"],
                        "end_date": row["end_date"],
                        "total_return": metrics.get("total_return"),
                        "total_turnover": metrics.get("total_turnover"),
                        "trade_count": metrics.get("trade_count"),
                        "pit_mode": row["pit_mode"],
                        "has_delisted_data": (
                            bool(row["has_delisted_data"])
                            if row["has_delisted_data"] is not None
                            else None
                        ),
                        "created_at": row["created_at"],
                    }
                )
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    def create_job(
        self, job_id: str, job_type: JobType, params: Mapping[str, object]
    ) -> dict[str, object]:
        if job_type not in ("SYNC", "BACKTEST"):
            raise ValueError(f"Unsupported background job type: {job_type}")
        created_at = _utc_now()
        encoded = json.dumps(dict(params), allow_nan=False, separators=(",", ":"))
        with transaction(self._path, immediate=True) as db:
            if job_type == "SYNC":
                check_sync_run_id(db, params.get("run_id"))
            # Serialize queue entry against archive, including another HTTP worker.
            if (
                job_type == "BACKTEST"
                and db.execute(
                    "SELECT 1 FROM strategies WHERE id=? AND archived_at IS NOT NULL",
                    (params.get("strategy_id"),),
                ).fetchone()
            ):
                raise ArchivedStrategyError
            if job_type == "BACKTEST":
                strategy_id = str(params.get("strategy_id"))
                revision = params.get("strategy_revision", 0)
                if not isinstance(revision, int) or revision < strategy_revision_floor(
                    db, strategy_id
                ):
                    raise ArchivedStrategyError
            db.execute(
                """INSERT INTO background_jobs
                (id, job_type, status, params_json, created_at)
                VALUES (?, ?, 'QUEUED', ?, ?)""",
                (job_id, job_type, encoded, created_at),
            )
        job = self.get_job(job_id)
        assert job is not None
        return job

    def update_job(
        self,
        job_id: str,
        *,
        status: JobStatus | None = None,
        progress_pct: float | None = None,
        stage: str | None = None,
        message: str | None = None,
        result: Mapping[str, object] | None = None,
        error_message: str | None = None,
        started_at: str | None = None,
        finished_at: str | None = None,
        only_active: bool = False,
    ) -> None:
        values: dict[str, object] = {
            key: value
            for key, value in (
                ("status", status),
                ("progress_pct", progress_pct),
                ("stage", stage),
                ("message", message),
                ("error_message", error_message),
                ("started_at", started_at),
                ("finished_at", finished_at),
            )
            if value is not None
        }
        if result is not None:
            values["result_json"] = json.dumps(
                dict(result), allow_nan=False, separators=(",", ":")
            )
        if not values:
            return
        assignments = ", ".join(f"{key}=?" for key in values)
        where = (
            "WHERE id=? AND status IN ('QUEUED', 'RUNNING')"
            if only_active
            else "WHERE id=?"
        )
        with transaction(self._path, immediate=True) as db:
            db.execute(
                f"UPDATE background_jobs SET {assignments} {where}",
                [*values.values(), job_id],
            )

    def get_job(self, job_id: str) -> dict[str, object] | None:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM background_jobs WHERE id=?", (job_id,)
            ).fetchone()
            if row is None:
                return None
            job = dict(row)
        job["params"] = json.loads(str(job.pop("params_json")))
        encoded_result = job.pop("result_json")
        job["result"] = json.loads(encoded_result) if encoded_result else None
        if job["job_type"] == "SYNC":
            result = job["result"]
            if isinstance(result, dict) and isinstance(result.get("failures"), list):
                for failure in result["failures"]:
                    if isinstance(failure, dict):
                        failure["message"] = public_sync_error(failure.get("message"))
            if job["error_message"] not in (
                None,
                "ENGINE_RESTARTED",
                "Job failed; see engine.log",
            ):
                job["error_message"] = "SYNC_FAILED"
        return job

    def fail_orphaned_jobs(self, reason: str) -> int:
        with transaction(self._path, immediate=True) as db:
            cursor = db.execute(
                """UPDATE background_jobs SET status='FAILED', stage='FAILED',
                message=?, error_message=?, finished_at=?
                WHERE status IN ('QUEUED', 'RUNNING')""",
                (reason, reason, _utc_now()),
            )
            return cursor.rowcount

    def has_active_job(self, job_type: JobType) -> bool:
        with transaction(self._path) as db:
            return (
                db.execute(
                    """SELECT 1 FROM background_jobs WHERE job_type=?
                    AND status IN ('QUEUED', 'RUNNING') LIMIT 1""",
                    (job_type,),
                ).fetchone()
                is not None
            )

    def active_jobs_count(self) -> int:
        with transaction(self._path) as db:
            result = db.execute(
                """SELECT COUNT(*) FROM background_jobs
                WHERE status IN ('QUEUED','RUNNING')"""
            ).fetchone()
            assert result is not None
            return int(result[0])

    def _record(self, query: str, key: int | str) -> dict[str, object] | None:
        with transaction(self._path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(query, (key,)).fetchone()
            return dict(row) if row is not None else None

    def save_screen(
        self,
        day: date,
        strategy: StrategyConfig,
        yaml_content: str,
        screen: DailyScreen,
        *,
        is_builtin: bool,
        strategy_revision: int = 0,
    ) -> int | None:
        decision = screen.route
        if decision is None:
            return None
        canonical = BUILTIN_STRATEGIES / f"{strategy.id}.yaml"
        if canonical.is_file() and (
            not is_builtin or yaml_content != canonical.read_text(encoding="utf-8-sig")
        ):
            raise ValueError("Bundled strategy must use its canonical configuration")
        digest = sha256(yaml_content.encode("utf-8")).hexdigest()
        updated_at = _utc_now()
        candidates = []
        for row in screen.candidates.iter_rows(named=True):
            attribution = {
                spec.id: {
                    "raw": row[f"raw_{spec.id}"],
                    "percentile": row[f"pct_{spec.id}"],
                    "contribution": row[f"contrib_{spec.id}"],
                }
                for spec in decision.sub_strategy.factors
            }
            candidates.append(
                (
                    row["ts_code"],
                    row["rank_no"],
                    row["total_score"],
                    json.dumps(attribution, allow_nan=False),
                )
            )
        with transaction(self._path, immediate=True) as db:
            # Register newly used YAML, but a historical run must not save its
            # input over a more recent strategy configuration.
            registered = db.execute(
                "SELECT is_builtin, archived_at FROM strategies WHERE id=?",
                (strategy.id,),
            ).fetchone()
            floor = strategy_revision_floor(db, strategy.id)
            if strategy_revision < floor or (registered and registered[1] is not None):
                raise ArchivedStrategyError("Strategy archived during screening")
            if registered and registered[0] and not is_builtin:
                raise ValueError("Cannot overwrite a built-in strategy")
            db.execute(
                """INSERT INTO strategies
                (id, version, yaml_content, content_hash, is_builtin, is_active,
                 updated_at, record_revision)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?) ON CONFLICT(id) DO NOTHING""",
                (
                    strategy.id,
                    strategy.version,
                    yaml_content,
                    digest,
                    is_builtin,
                    updated_at,
                    floor,
                ),
            )
            guidance = {
                "target_exposure": decision.target_exposure,
                "target_positions": decision.sub_strategy.top_k,
                "max_position_weight": decision.sub_strategy.max_position_weight,
                "market_vol_20d": decision.market_vol_20d,
                "sell_rank_buffer": decision.sub_strategy.sell_rank_buffer,
                "rebalance_period_days": rebalance_interval(strategy.id),
                "exposure_mode": (
                    strategy.exposure_overlay.mode
                    if strategy.exposure_overlay is not None
                    else None
                ),
            }
            row = db.execute(
                """INSERT INTO daily_screening_snapshots
                (trade_date, strategy_id, auto_regime, effective_regime,
                 is_manual_override, active_sub_strategy, universe_size,
                 strategy_version, strategy_hash, factor_weights_json, guidance_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, strategy_id, effective_regime) DO UPDATE SET
                auto_regime=excluded.auto_regime,
                is_manual_override=excluded.is_manual_override,
                active_sub_strategy=excluded.active_sub_strategy,
                universe_size=excluded.universe_size,
                strategy_version=excluded.strategy_version,
                strategy_hash=excluded.strategy_hash,
                factor_weights_json=excluded.factor_weights_json,
                guidance_json=excluded.guidance_json
                RETURNING id""",
                (
                    day.isoformat(),
                    strategy.id,
                    decision.auto_regime or "UNCLASSIFIED",
                    decision.effective_regime,
                    decision.is_manual_override,
                    decision.active_sub_strategy,
                    screen.ranking.height,
                    strategy.version,
                    digest,
                    json.dumps(
                        {spec.id: spec.weight for spec in decision.sub_strategy.factors}
                    ),
                    json.dumps(guidance, allow_nan=False),
                ),
            ).fetchone()
            assert row is not None
            snapshot_id = int(row[0])
            db.executemany(
                """INSERT INTO screening_candidates
                (snapshot_id, ts_code, rank_no, total_score,
                 factor_breakdown_json, risk_tags_json) VALUES (?, ?, ?, ?, ?, '[]')
                ON CONFLICT(snapshot_id, ts_code) DO UPDATE SET
                rank_no=excluded.rank_no, total_score=excluded.total_score,
                factor_breakdown_json=excluded.factor_breakdown_json""",
                [(snapshot_id, *candidate) for candidate in candidates],
            )
            selected = {candidate[0] for candidate in candidates}
            members = db.execute(
                "SELECT ts_code FROM screening_candidates WHERE snapshot_id=?",
                (snapshot_id,),
            ).fetchall()
            db.executemany(
                "DELETE FROM screening_candidates WHERE snapshot_id=? AND ts_code=?",
                [(snapshot_id, code) for (code,) in members if code not in selected],
            )
            return snapshot_id

    def record_trade(self, trade: ManualTrade) -> int:
        timestamp = _utc_now()
        with transaction(self._path, immediate=True) as db:
            result = db.execute(
                """INSERT INTO trade_journal
                (ts_code, entry_date, entry_price, entry_shares, exit_date, exit_price,
                 exit_shares, model_rank_at_entry, regime_at_entry, realized_return_pct,
                 benchmark_topk_return_pct, snapshot_id, note, created_at, updated_at,
                 realized_return_source, benchmark_source, account_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    trade.ts_code,
                    trade.entry_date.isoformat(),
                    float(trade.entry_price),
                    trade.entry_shares,
                    trade.exit_date.isoformat()
                    if trade.exit_date is not None
                    else None,
                    float(trade.exit_price)
                    if trade.exit_price is not None
                    else None,
                    trade.exit_shares,
                    trade.model_rank_at_entry,
                    trade.regime_at_entry,
                    float(trade.realized_return_pct)
                    if trade.realized_return_pct is not None
                    else None,
                    float(trade.benchmark_topk_return_pct)
                    if trade.benchmark_topk_return_pct is not None
                    else None,
                    trade.snapshot_id,
                    trade.note,
                    trade.created_at or timestamp,
                    trade.updated_at or timestamp,
                    trade.realized_return_source,
                    trade.benchmark_source,
                    trade.account_id,
                ),
            )
            assert result.lastrowid is not None
            return result.lastrowid

    def journal_trade(self, trade_id: int) -> dict[str, object] | None:
        return self._record(
            """SELECT t.*, a.name AS account_name
            FROM trade_journal t
            LEFT JOIN trading_accounts a ON a.id = t.account_id
            WHERE t.id=?""",
            trade_id,
        )

    def save_backtest(
        self,
        run_id: str,
        directory: Path,
        audit: Mapping[str, object],
        *,
        strategy_revision: int = 0,
    ) -> None:
        created_at = audit.get("created_at") or _utc_now()
        strategy_id = audit.get("strategy") or audit.get("strategy_id")
        with transaction(self._path, immediate=True) as db:
            if isinstance(
                strategy_id, str
            ) and strategy_revision < strategy_revision_floor(db, strategy_id):
                raise ArchivedStrategyError("Strategy deleted during backtest")
            if db.execute(
                "SELECT 1 FROM pending_backtest_purges WHERE run_id=?", (run_id,)
            ).fetchone():
                raise ValueError("Backtest deletion is pending")
            db.execute(
                """INSERT INTO backtest_runs
                (id, strategy_hash, pit_mode, has_delisted_data,
                 summary_metrics_json, artifact_dir, strategy_id, start_date,
                 end_date, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET
                strategy_hash=excluded.strategy_hash, pit_mode=excluded.pit_mode,
                has_delisted_data=excluded.has_delisted_data,
                summary_metrics_json=excluded.summary_metrics_json,
                artifact_dir=excluded.artifact_dir,
                strategy_id=excluded.strategy_id, start_date=excluded.start_date,
                end_date=excluded.end_date, created_at=excluded.created_at,
                record_revision=backtest_runs.record_revision+1""",
                (
                    run_id,
                    audit["strategy_hash"],
                    audit.get("pit_mode"),
                    audit.get("has_delisted_data"),
                    json.dumps(dict(audit), allow_nan=False),
                    str(directory),
                    strategy_id,
                    audit.get("start_date"),
                    audit.get("end_date"),
                    created_at,
                ),
            )

    def backtest_run(self, run_id: str) -> dict[str, object] | None:
        return self._record("SELECT * FROM backtest_runs WHERE id=?", run_id)
