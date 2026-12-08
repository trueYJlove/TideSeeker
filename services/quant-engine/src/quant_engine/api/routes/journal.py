"""Manual trade journal and after-close review endpoints."""

import math
import re
import sqlite3
from asyncio import to_thread
from datetime import UTC, date, datetime

from fastapi import APIRouter, Path, Query, Request, status

from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    JournalTradeDeleteResponse,
    JournalTradeResponse,
    JournalTradesResponse,
)
from quant_engine.api.schemas import JournalTradeCreateRequest, JournalTradePatchRequest
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import ManualTrade, WorkspaceRepository
from quant_engine.db.sqlite import transaction

router = APIRouter(prefix="/api/v1/journal", tags=["journal"])
_TS_CODE = re.compile(r"^[0-9]{6}\.(SH|SZ|BJ)$")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _trade_fields(row: dict[str, object], store: ParquetStore) -> dict[str, object]:
    corrected = False
    if row.get("exit_date") is not None:
        entry_date = date.fromisoformat(str(row["entry_date"]))
        exit_date = date.fromisoformat(str(row["exit_date"]))
        bars = store.read_stock_bars(
            str(row["ts_code"]), start=entry_date, end=exit_date
        )
        factors = {
            bar["trade_date"]: bar["adj_factor"]
            for bar in bars.iter_rows(named=True)
            if bar["trade_date"] in (entry_date, exit_date)
            and isinstance(bar["adj_factor"], (int, float))
            and math.isfinite(float(bar["adj_factor"]))
            and float(bar["adj_factor"]) > 0
        }
        corrected = len(factors) == 2
    return {**row, "is_adj_corrected": corrected}


def _realized_return(
    store: ParquetStore,
    ts_code: str,
    entry_date: date,
    entry_price: float,
    exit_date: date | None,
    exit_price: float | None,
) -> tuple[float | None, bool]:
    if exit_date is None or exit_price is None:
        return None, False
    bars = store.read_stock_bars(ts_code, start=entry_date, end=exit_date)
    factors = {
        bar["trade_date"]: bar["adj_factor"]
        for bar in bars.iter_rows(named=True)
        if bar["trade_date"] in (entry_date, exit_date)
        and isinstance(bar["adj_factor"], (int, float))
        and math.isfinite(float(bar["adj_factor"]))
        and float(bar["adj_factor"]) > 0
    }
    if len(factors) == 2:
        result = (exit_price * float(factors[exit_date])) / (
            entry_price * float(factors[entry_date])
        ) - 1.0
        return result, True
    return exit_price / entry_price - 1.0, False


def _benchmark_return(
    repository: WorkspaceRepository,
    store: ParquetStore,
    snapshot_id: int,
    entry_date: date,
    exit_date: date,
) -> float | None:
    candidates = repository.snapshot_candidate_codes(snapshot_id)
    returns: list[float] = []
    for code in candidates:
        bars = store.read_stock_bars(code, start=entry_date, end=exit_date)
        by_day = {row["trade_date"]: row for row in bars.iter_rows(named=True)}
        entry, exit_row = by_day.get(entry_date), by_day.get(exit_date)
        if entry is None or exit_row is None:
            continue
        if entry["is_suspended"] or exit_row["is_suspended"]:
            continue
        open_price, entry_factor = entry["open"], entry["adj_factor"]
        close_price, exit_factor = exit_row["close"], exit_row["adj_factor"]
        if not all(
            isinstance(value, (int, float))
            and math.isfinite(float(value))
            and value > 0
            for value in (open_price, entry_factor, close_price, exit_factor)
        ):
            continue
        returns.append(
            (float(close_price) * float(exit_factor))
            / (float(open_price) * float(entry_factor))
            - 1.0
        )
    return sum(returns) / len(returns) if returns else None


def _item(row: dict[str, object], store: ParquetStore) -> dict[str, object]:
    return _trade_fields(row, store)


@router.get(
    "/trades",
    operation_id="listJournalTrades",
    response_model=JournalTradesResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_journal_trades(
    request: Request,
    ts_code: str | None = None,
    status_filter: str = Query(
        default="ALL", alias="status", pattern="^(ALL|OPEN|CLOSED)$"
    ),
    regime: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    if ts_code is not None and not _TS_CODE.fullmatch(ts_code):
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid ts_code")
    context = request.app.state.context
    clauses: list[str] = []
    params: list[object] = []
    if ts_code is not None:
        clauses.append("ts_code=?")
        params.append(ts_code)
    if status_filter == "OPEN":
        clauses.append("exit_date IS NULL")
    elif status_filter == "CLOSED":
        clauses.append("exit_date IS NOT NULL")
    if regime is not None:
        clauses.append("regime_at_entry=?")
        params.append(regime)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""

    def query() -> dict[str, object]:
        with transaction(context.config.database_path) as db:
            db.row_factory = sqlite3.Row
            total = int(
                db.execute(
                    f"SELECT COUNT(*) FROM trade_journal{where}", params
                ).fetchone()[0]
            )
            rows = [
                dict(row)
                for row in db.execute(
                    f"""SELECT * FROM trade_journal{where}
                    ORDER BY entry_date DESC, id DESC LIMIT ? OFFSET ?""",
                    [*params, limit, offset],
                )
            ]
            all_rows = [
                dict(row)
                for row in db.execute(f"SELECT * FROM trade_journal{where}", params)
            ]
        items = [_item(row, context.store) for row in rows]
        closed = [row for row in all_rows if row["exit_date"] is not None]
        returns = [
            float(row["realized_return_pct"])
            for row in closed
            if row["realized_return_pct"] is not None
        ]
        excess = [
            float(row["realized_return_pct"]) - float(row["benchmark_topk_return_pct"])
            for row in closed
            if row["realized_return_pct"] is not None
            and row["benchmark_topk_return_pct"] is not None
        ]
        return {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "summary": {
                "total_trades": len(all_rows),
                "open_trades": len(all_rows) - len(closed),
                "closed_trades": len(closed),
                "win_rate": sum(value > 0 for value in returns) / len(returns)
                if returns
                else None,
                "avg_realized_return_pct": sum(returns) / len(returns)
                if returns
                else None,
                "avg_excess_return_pct": sum(excess) / len(excess) if excess else None,
            },
        }

    return await to_thread(query)


@router.post(
    "/trades",
    operation_id="createJournalTrade",
    status_code=status.HTTP_201_CREATED,
    response_model=JournalTradeResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def create_journal_trade(
    payload: JournalTradeCreateRequest, request: Request
) -> dict[str, object]:
    context = request.app.state.context

    def create() -> dict[str, object]:
        rank: int | None = None
        regime: str | None = None
        benchmark = payload.benchmark_topk_return_pct
        if payload.snapshot_id is not None:
            with transaction(context.config.database_path) as db:
                db.row_factory = sqlite3.Row
                snapshot = db.execute(
                    """SELECT trade_date, effective_regime
                    FROM daily_screening_snapshots WHERE id=?""",
                    (payload.snapshot_id,),
                ).fetchone()
                if snapshot is None:
                    raise ApiError(
                        404, "RESOURCE_NOT_FOUND", "Screening snapshot not found"
                    )
                snapshot_date = date.fromisoformat(str(snapshot["trade_date"]))
                if payload.entry_date < snapshot_date:
                    raise ApiError(
                        400,
                        "INVALID_ARGUMENT",
                        "entry_date precedes snapshot trade_date",
                    )
                candidate = db.execute(
                    """SELECT rank_no FROM screening_candidates
                    WHERE snapshot_id=? AND ts_code=?""",
                    (payload.snapshot_id, payload.ts_code),
                ).fetchone()
                rank = int(candidate[0]) if candidate is not None else None
                regime = str(snapshot["effective_regime"])
            if (
                benchmark is None
                and payload.exit_date is not None
                and payload.snapshot_id is not None
            ):
                benchmark = _benchmark_return(
                    context.repository,
                    context.store,
                    payload.snapshot_id,
                    payload.entry_date,
                    payload.exit_date,
                )
        realized, _ = _realized_return(
            context.store,
            payload.ts_code,
            payload.entry_date,
            payload.entry_price,
            payload.exit_date,
            payload.exit_price,
        )
        now = _now()
        trade_id = context.repository.record_trade(
            ManualTrade(
                ts_code=payload.ts_code,
                entry_date=payload.entry_date,
                entry_price=payload.entry_price,
                entry_shares=payload.entry_shares,
                exit_date=payload.exit_date,
                exit_price=payload.exit_price,
                exit_shares=payload.exit_shares,
                model_rank_at_entry=rank,
                regime_at_entry=regime,
                realized_return_pct=realized,
                benchmark_topk_return_pct=benchmark,
                snapshot_id=payload.snapshot_id,
                note=payload.note,
                created_at=now,
                updated_at=now,
            )
        )
        row = context.repository.journal_trade(trade_id)
        assert row is not None
        return {"trade": _item(row, context.store)}

    return await to_thread(create)


@router.patch(
    "/trades/{trade_id}",
    operation_id="updateJournalTrade",
    response_model=JournalTradeResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def update_journal_trade(
    request: Request,
    payload: JournalTradePatchRequest,
    trade_id: int = Path(ge=1),
) -> dict[str, object]:
    context = request.app.state.context

    def update() -> dict[str, object]:
        old = context.repository.journal_trade(trade_id)
        if old is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "Journal trade not found")
        values = payload.model_dump(exclude_unset=True)
        entry_date = date.fromisoformat(str(old["entry_date"]))
        exit_date = values.get("exit_date", old["exit_date"])
        exit_price = values.get("exit_price", old["exit_price"])
        exit_shares = values.get("exit_shares", old["exit_shares"])
        if isinstance(exit_date, str):
            exit_date = date.fromisoformat(exit_date)
        exit_values = (exit_date, exit_price, exit_shares)
        if any(value is not None for value in exit_values) and not all(
            value is not None for value in exit_values
        ):
            raise ApiError(
                400, "INVALID_ARGUMENT", "Exit fields must be set or cleared together"
            )
        if exit_date is not None and exit_date < entry_date:
            raise ApiError(400, "INVALID_ARGUMENT", "exit_date precedes entry_date")
        if exit_shares is not None and int(exit_shares) != int(old["entry_shares"]):
            raise ApiError(
                400, "INVALID_ARGUMENT", "Partial closes must be separate trades"
            )
        realized, _ = _realized_return(
            context.store,
            str(old["ts_code"]),
            entry_date,
            float(old["entry_price"]),
            exit_date,
            float(exit_price) if exit_price is not None else None,
        )
        values["exit_date"] = (
            exit_date.isoformat() if isinstance(exit_date, date) else None
        )
        values["exit_price"] = exit_price
        values["exit_shares"] = exit_shares
        values["realized_return_pct"] = realized
        if "benchmark_topk_return_pct" not in payload.model_fields_set:
            snapshot_id = old.get("snapshot_id")
            previous_benchmark = old.get("benchmark_topk_return_pct")
            previous_exit = old.get("exit_date")
            automatic_value = (
                _benchmark_return(
                    context.repository,
                    context.store,
                    int(snapshot_id),
                    entry_date,
                    date.fromisoformat(str(previous_exit)),
                )
                if snapshot_id is not None and previous_exit is not None
                else None
            )
            is_automatic = previous_benchmark is None or (
                automatic_value is not None
                and math.isclose(
                    float(previous_benchmark),
                    automatic_value,
                    rel_tol=0.0,
                    abs_tol=1e-12,
                )
            )
            values["benchmark_topk_return_pct"] = (
                _benchmark_return(
                    context.repository,
                    context.store,
                    int(snapshot_id),
                    entry_date,
                    exit_date,
                )
                if is_automatic
                and snapshot_id is not None
                and isinstance(exit_date, date)
                else None
                if is_automatic
                else previous_benchmark
            )
        values["updated_at"] = _now()
        assignments = ", ".join(f"{key}=?" for key in values)
        with transaction(context.config.database_path, immediate=True) as db:
            db.execute(
                f"UPDATE trade_journal SET {assignments} WHERE id=?",
                [*values.values(), trade_id],
            )
        result = context.repository.journal_trade(trade_id)
        assert result is not None
        return {"trade": _item(result, context.store)}

    return await to_thread(update)


@router.delete(
    "/trades/{trade_id}",
    operation_id="deleteJournalTrade",
    response_model=JournalTradeDeleteResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def delete_journal_trade(
    request: Request, trade_id: int = Path(ge=1)
) -> dict[str, object]:
    database_path = request.app.state.context.config.database_path

    def delete() -> bool:
        with transaction(database_path, immediate=True) as db:
            cursor = db.execute("DELETE FROM trade_journal WHERE id=?", (trade_id,))
            return cursor.rowcount > 0

    if not await to_thread(delete):
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Journal trade not found")
    return {"deleted": True, "id": trade_id}
