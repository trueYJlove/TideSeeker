"""Persist and read V0.1 workspace business records using SQLite transactions."""

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path

from quant_engine.db.sqlite import transaction
from quant_engine.strategy.router import DailyScreen
from quant_engine.strategy.schema import StrategyConfig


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
                **dict(row),
                "checkpoints": {status: count for status, count in counts},
            }

    def strategy(self, strategy_id: str) -> dict[str, object] | None:
        return self._record("SELECT * FROM strategies WHERE id=?", strategy_id)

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
    ) -> int | None:
        decision = screen.route
        if decision is None:
            return None
        digest = sha256(yaml_content.encode("utf-8")).hexdigest()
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
            db.execute(
                """INSERT INTO strategies
                (id, version, yaml_content, content_hash, is_builtin, is_active)
                VALUES (?, ?, ?, ?, ?, 1) ON CONFLICT(id) DO UPDATE SET
                version=excluded.version, yaml_content=excluded.yaml_content,
                content_hash=excluded.content_hash, is_builtin=excluded.is_builtin""",
                (strategy.id, strategy.version, yaml_content, digest, is_builtin),
            )
            row = db.execute(
                """INSERT INTO daily_screening_snapshots
                (trade_date, strategy_id, auto_regime, effective_regime,
                 is_manual_override, active_sub_strategy, universe_size)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date, strategy_id, effective_regime) DO UPDATE SET
                auto_regime=excluded.auto_regime,
                is_manual_override=excluded.is_manual_override,
                active_sub_strategy=excluded.active_sub_strategy,
                universe_size=excluded.universe_size
                RETURNING id""",
                (
                    day.isoformat(),
                    strategy.id,
                    decision.auto_regime or "UNCLASSIFIED",
                    decision.effective_regime,
                    decision.is_manual_override,
                    decision.active_sub_strategy,
                    screen.ranking.height,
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
            unreviewed = db.execute(
                """SELECT ts_code FROM screening_candidates
                WHERE snapshot_id=? AND user_action IS NULL AND user_note IS NULL""",
                (snapshot_id,),
            ).fetchall()
            db.executemany(
                """DELETE FROM screening_candidates WHERE snapshot_id=? AND ts_code=?
                AND user_action IS NULL AND user_note IS NULL""",
                [(snapshot_id, code) for (code,) in unreviewed if code not in selected],
            )
            return snapshot_id

    def record_trade(self, trade: ManualTrade) -> int:
        with transaction(self._path, immediate=True) as db:
            result = db.execute(
                """INSERT INTO trade_journal
                (ts_code, entry_date, entry_price, entry_shares, exit_date, exit_price,
                 exit_shares, model_rank_at_entry, regime_at_entry, realized_return_pct,
                 benchmark_topk_return_pct)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    trade.ts_code,
                    trade.entry_date.isoformat(),
                    trade.entry_price,
                    trade.entry_shares,
                    trade.exit_date.isoformat()
                    if trade.exit_date is not None
                    else None,
                    trade.exit_price,
                    trade.exit_shares,
                    trade.model_rank_at_entry,
                    trade.regime_at_entry,
                    trade.realized_return_pct,
                    trade.benchmark_topk_return_pct,
                ),
            )
            assert result.lastrowid is not None
            return result.lastrowid

    def journal_trade(self, trade_id: int) -> dict[str, object] | None:
        return self._record("SELECT * FROM trade_journal WHERE id=?", trade_id)

    def save_backtest(
        self, run_id: str, directory: Path, audit: Mapping[str, object]
    ) -> None:
        with transaction(self._path, immediate=True) as db:
            db.execute(
                """INSERT INTO backtest_runs
                (id, strategy_hash, pit_mode, has_delisted_data,
                 summary_metrics_json, artifact_dir)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET
                strategy_hash=excluded.strategy_hash, pit_mode=excluded.pit_mode,
                has_delisted_data=excluded.has_delisted_data,
                summary_metrics_json=excluded.summary_metrics_json,
                artifact_dir=excluded.artifact_dir""",
                (
                    run_id,
                    audit["strategy_hash"],
                    audit.get("pit_mode"),
                    audit.get("has_delisted_data"),
                    json.dumps(dict(audit), allow_nan=False),
                    str(directory),
                ),
            )

    def backtest_run(self, run_id: str) -> dict[str, object] | None:
        return self._record("SELECT * FROM backtest_runs WHERE id=?", run_id)
