"""Reversible history visibility; never delete files or rewrite research evidence."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from quant_engine.api.errors import ApiError
from quant_engine.api.response_schemas import ArchiveResponse
from quant_engine.api.schemas import ArchiveRequest, StrategyArchiveRequest
from quant_engine.api.strategy_service import load_strategy
from quant_engine.config import WorkspaceConfig
from quant_engine.db.repositories import WorkspaceRepository, strategy_revision_floor
from quant_engine.db.sqlite import transaction


def stale_record() -> ApiError:
    return ApiError(
        409,
        "CONFLICT",
        "The record changed; refresh before retrying",
        {"reason": "STALE_RECORD"},
    )


def check_idle(db: sqlite3.Connection, strategy_id: str | None) -> None:
    # A newly published run is visible just before its job leaves RUNNING.
    # Legacy runs need not have a job ID, so guard by matching strategy instead.
    jobs = db.execute(
        """SELECT params_json FROM background_jobs WHERE job_type='BACKTEST'
        AND status IN ('QUEUED', 'RUNNING')"""
    )
    for (raw,) in jobs:
        params = json.loads(raw)
        if strategy_id is None or params.get("strategy_id") == strategy_id:
            raise ApiError(
                409,
                "CONFLICT",
                "Wait for the backtest to finish",
                {"reason": "BACKTEST_IN_PROGRESS"},
            )


def _next_state(
    payload: ArchiveRequest, archived_at: str | None, revision: int
) -> ArchiveResponse:
    was_archived = archived_at is not None
    if was_archived == payload.archived or revision != payload.expected_revision:
        raise stale_record()
    now = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    return ArchiveResponse(
        archived_at=now if payload.archived else None, record_revision=revision + 1
    )


def set_backtest_archive(
    path: Path, run_id: str, payload: ArchiveRequest
) -> ArchiveResponse:
    with transaction(path, immediate=True) as db:
        row = db.execute(
            "SELECT archived_at, record_revision, strategy_id "
            "FROM backtest_runs WHERE id=?",
            (run_id,),
        ).fetchone()
        if row is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "Saved backtest not found")
        if db.execute(
            "SELECT 1 FROM pending_backtest_purges WHERE run_id=?", (run_id,)
        ).fetchone():
            raise ApiError(
                409,
                "CONFLICT",
                "Retry permanent deletion before leaving the recycle bin",
                {"reason": "ARTIFACT_CLEANUP_PENDING"},
            )
        state = _next_state(payload, row[0], row[1])
        if payload.archived:
            check_idle(db, row[2])
        db.execute(
            "UPDATE backtest_runs SET archived_at=?, record_revision=? WHERE id=?",
            (state.archived_at, state.record_revision, run_id),
        )
        return state


def set_strategy_archive(
    config: WorkspaceConfig,
    repository: WorkspaceRepository,
    strategy_id: str,
    payload: StrategyArchiveRequest,
) -> ArchiveResponse:
    loaded = load_strategy(strategy_id, config.root, repository, reject_inactive=False)
    if loaded.is_builtin:
        raise ApiError(
            403,
            "FORBIDDEN",
            "Built-in strategies are immutable",
            {"reason": "BUILTIN_STRATEGY_IMMUTABLE"},
        )
    if loaded.content_hash != payload.expected_content_hash:
        raise stale_record()
    with transaction(config.database_path, immediate=True) as db:
        floor = strategy_revision_floor(db, strategy_id)
        if payload.expected_revision < floor or loaded.record_revision < floor:
            raise stale_record()
        # Like editing a file-only strategy, pin the exact displayed YAML as the
        # authoritative workspace record. An archive must not expose the fallback file.
        db.execute(
            """INSERT INTO strategies
               (id, version, yaml_content, content_hash, is_builtin, is_active,
                record_revision) VALUES (?, ?, ?, ?, 0, ?, ?)
               ON CONFLICT(id) DO NOTHING""",
            (
                strategy_id,
                loaded.config.version,
                loaded.content,
                loaded.content_hash,
                loaded.is_active,
                floor,
            ),
        )
        row = db.execute(
            """SELECT archived_at, record_revision, is_builtin, content_hash
               FROM strategies WHERE id=?""",
            (strategy_id,),
        ).fetchone()
        if not row or row[2] or row[3] != payload.expected_content_hash:
            raise stale_record()
        state = _next_state(payload, row[0], row[1])
        if payload.archived:
            check_idle(db, strategy_id)
        # Preserve the original is_active preference on both transitions.
        db.execute(
            "UPDATE strategies SET archived_at=?, record_revision=? WHERE id=?",
            (state.archived_at, state.record_revision, strategy_id),
        )
        return state
