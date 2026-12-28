"""Manual trade journal and after-close review endpoints."""

import math
import re
import sqlite3
from asyncio import to_thread
from datetime import UTC, date, datetime
from typing import Literal

import polars as pl
from fastapi import APIRouter, Path, Query, Request, status

from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.journal_performance import compute_journal_performance
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    JournalPerformanceResponse,
    JournalTradeBatchCreateResponse,
    JournalTradeDeleteResponse,
    JournalTradePartialCloseResponse,
    JournalTradeResponse,
    JournalTradesResponse,
)
from quant_engine.api.schemas import (
    JournalTradeBatchCreateRequest,
    JournalTradeCreateRequest,
    JournalTradePartialCloseRequest,
    JournalTradePatchRequest,
)
from quant_engine.api.strategy_service import validate_strategy_id
from quant_engine.data.base import CROSS_ASSET_ETFS
from quant_engine.data.store import ParquetStore
from quant_engine.db.repositories import ManualTrade, WorkspaceRepository
from quant_engine.db.sqlite import transaction

router = APIRouter(prefix="/api/v1/journal", tags=["journal"])
_TS_CODE = re.compile(r"^[0-9]{6}\.(SH|SZ|BJ)$")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _trade_fields(row: dict[str, object]) -> dict[str, object]:
    return {**row, "is_adj_corrected": row["realized_return_source"] == "ADJUSTED"}


def _realized_return(
    store: ParquetStore,
    ts_code: str,
    entry_date: date,
    entry_price: float,
    exit_date: date | None,
    exit_price: float | None,
) -> tuple[float | None, Literal["PENDING", "RAW", "ADJUSTED"]]:
    if exit_date is None or exit_price is None:
        return None, "PENDING"
    with store.read_snapshot() as read:
        bars = (
            read.scan("daily_bars", start=entry_date, end=exit_date)
            .filter(
                pl.col("ts_code") == ts_code,
                pl.col("trade_date").is_in([entry_date, exit_date]),
            )
            .select("trade_date", "adj_factor")
            .collect()
        )
        factors = {
            bar["trade_date"]: bar["adj_factor"]
            for bar in bars.iter_rows(named=True)
            if bar["trade_date"] in (entry_date, exit_date)
            and isinstance(bar["adj_factor"], (int, float))
            and math.isfinite(float(bar["adj_factor"]))
            and float(bar["adj_factor"]) > 0
        }
        if entry_date not in factors or exit_date not in factors:
            etf_bars = (
                read.scan("etf_bars", start=entry_date, end=exit_date)
                .filter(
                    pl.col("ts_code") == ts_code,
                    pl.col("trade_date").is_in([entry_date, exit_date]),
                )
                .select("trade_date", "adj_factor")
                .collect()
            )
            for bar in etf_bars.iter_rows(named=True):
                td = bar["trade_date"]
                af = bar["adj_factor"]
                if (
                    td in (entry_date, exit_date)
                    and td not in factors
                    and isinstance(af, (int, float))
                    and math.isfinite(float(af))
                    and float(af) > 0
                ):
                    factors[td] = af
    if entry_date in factors and exit_date in factors:
        result = (exit_price * float(factors[exit_date])) / (
            entry_price * float(factors[entry_date])
        ) - 1.0
        return result, "ADJUSTED"
    return exit_price / entry_price - 1.0, "RAW"


def _benchmark_return(
    repository: WorkspaceRepository,
    store: ParquetStore,
    snapshot_id: int,
    entry_date: date,
    exit_date: date,
) -> float | None:
    candidates = repository.snapshot_candidate_codes(snapshot_id)
    returns: list[float] = []
    with store.read_snapshot() as read:
        bars = (
            read.scan("daily_bars", start=entry_date, end=exit_date)
            .filter(
                pl.col("ts_code").is_in(candidates),
                pl.col("trade_date").is_in([entry_date, exit_date]),
            )
            .select(
                "ts_code", "trade_date", "open", "close", "adj_factor", "is_suspended"
            )
            .collect()
        )
    quotes = {
        (row["ts_code"], row["trade_date"]): row for row in bars.iter_rows(named=True)
    }
    for code in candidates:
        entry, exit_row = quotes.get((code, entry_date)), quotes.get((code, exit_date))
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


def _lookup_names(store: ParquetStore, codes: list[str]) -> dict[str, str]:
    unique = sorted({c for c in codes if c})
    if not unique:
        return {}
    names: dict[str, str] = {}
    with store.read_snapshot() as read:
        stock_basic = (
            read.scan("stock_basic")
            .filter(pl.col("ts_code").is_in(unique))
            .select("ts_code", "name")
            .collect()
        )
        for r in stock_basic.iter_rows(named=True):
            name_val = r.get("name")
            if isinstance(name_val, str) and name_val:
                names[str(r["ts_code"])] = name_val
    for code in unique:
        if code not in names and code in CROSS_ASSET_ETFS:
            names[code] = CROSS_ASSET_ETFS[code][0]
    return names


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
    strategy_id: str | None = None,
    status_filter: str = Query(
        default="ALL", alias="status", pattern="^(ALL|OPEN|CLOSED)$"
    ),
    account_id: int | None = Query(default=None, ge=1),
    regime: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, object]:
    if ts_code is not None and not _TS_CODE.fullmatch(ts_code):
        raise ApiError(400, "INVALID_ARGUMENT", "Invalid ts_code")
    if strategy_id is not None:
        validate_strategy_id(strategy_id)
    context = request.app.state.context
    clauses: list[str] = []
    params: list[object] = []
    if ts_code is not None:
        clauses.append("t.ts_code=?")
        params.append(ts_code)
    if strategy_id is not None:
        clauses.append("s.strategy_id=?")
        params.append(strategy_id)
    if account_id is not None:
        clauses.append("t.account_id=?")
        params.append(account_id)
    if status_filter == "OPEN":
        clauses.append("t.exit_date IS NULL")
    elif status_filter == "CLOSED":
        clauses.append("t.exit_date IS NOT NULL")
    if regime is not None:
        clauses.append("t.regime_at_entry=?")
        params.append(regime)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    join_sql = (
        " FROM trade_journal t"
        " LEFT JOIN daily_screening_snapshots s ON s.id = t.snapshot_id"
        " LEFT JOIN trading_accounts a ON a.id = t.account_id"
    )

    def query() -> dict[str, object]:
        with transaction(context.config.database_path) as db:
            db.row_factory = sqlite3.Row
            summary = dict(
                db.execute(
                    f"""SELECT COUNT(*) AS total_trades,
                        COUNT(*) - COUNT(t.exit_date) AS open_trades,
                        COUNT(t.exit_date) AS closed_trades,
                        AVG(t.realized_return_pct > 0)
                            FILTER (WHERE t.exit_date IS NOT NULL) AS win_rate,
                        AVG(t.realized_return_pct)
                            FILTER (WHERE t.exit_date IS NOT NULL)
                            AS avg_realized_return_pct,
                        AVG(t.realized_return_pct - t.benchmark_topk_return_pct)
                            FILTER (WHERE t.exit_date IS NOT NULL)
                            AS avg_excess_return_pct
                    {join_sql}{where}""",
                    params,
                ).fetchone()
            )
            rows = [
                dict(row)
                for row in db.execute(
                    f"""SELECT t.*, s.strategy_id AS strategy_id,
                        a.name AS account_name
                    {join_sql}{where}
                    ORDER BY t.entry_date DESC, t.id DESC LIMIT ? OFFSET ?""",
                    [*params, limit, offset],
                )
            ]
        names = _lookup_names(context.store, [str(row["ts_code"]) for row in rows])
        items = [
            {**_trade_fields(row), "name": names.get(str(row["ts_code"]))}
            for row in rows
        ]
        return {
            "items": items,
            "total": summary["total_trades"],
            "limit": limit,
            "offset": offset,
            "summary": summary,
        }

    return await to_thread(query)


@router.get(
    "/performance",
    operation_id="getJournalPerformance",
    response_model=JournalPerformanceResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def get_journal_performance(
    request: Request,
    strategy_id: str | None = None,
    account_id: int | None = Query(default=None, ge=1),
    initial_capital: float | None = Query(default=None, gt=0, le=1e12),
    benchmark: Literal["000300.SH", "000985.CSI"] = Query(default="000300.SH"),
    include_fees: bool = Query(default=True),
) -> dict[str, object]:
    if strategy_id is not None:
        validate_strategy_id(strategy_id)
    context = request.app.state.context

    def run_perf() -> dict[str, object]:
        try:
            return compute_journal_performance(
                context.config.database_path,
                context.store,
                strategy_id=strategy_id,
                account_id=account_id,
                initial_capital=initial_capital,
                benchmark=benchmark,
                include_fees=include_fees,
            )
        except LookupError as error:
            raise ApiError(
                404, "RESOURCE_NOT_FOUND", f"Trading account not found: {account_id}"
            ) from error

    return await to_thread(run_perf)


@router.post(
    "/trades/batch",
    operation_id="batchCreateJournalTrades",
    status_code=status.HTTP_201_CREATED,
    response_model=JournalTradeBatchCreateResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def batch_create_journal_trades(
    payload: JournalTradeBatchCreateRequest, request: Request
) -> dict[str, object]:
    context = request.app.state.context

    def create_batch() -> dict[str, object]:
        now = _now()
        snapshot_meta: dict[int, tuple[date, str]] = {}
        candidate_ranks: dict[tuple[int, str], int] = {}
        snap_ids = sorted(
            {item.snapshot_id for item in payload.items if item.snapshot_id is not None}
        )
        # Phase 1: short read transaction to validate snapshots/accounts and metadata.
        acc_ids = sorted(
            {item.account_id for item in payload.items if item.account_id is not None}
        )
        if snap_ids or acc_ids:
            with transaction(context.config.database_path) as db:
                db.row_factory = sqlite3.Row
                for aid in acc_ids:
                    acc_row = db.execute(
                        "SELECT id FROM trading_accounts WHERE id=?", (aid,)
                    ).fetchone()
                    if acc_row is None:
                        raise ApiError(
                            404,
                            "RESOURCE_NOT_FOUND",
                            f"Trading account not found: {aid}",
                        )
                for sid in snap_ids:
                    snapshot = db.execute(
                        """SELECT trade_date, effective_regime
                        FROM daily_screening_snapshots WHERE id=?""",
                        (sid,),
                    ).fetchone()
                    if snapshot is None:
                        raise ApiError(
                            404, "RESOURCE_NOT_FOUND", "Screening snapshot not found"
                        )
                    snapshot_meta[sid] = (
                        date.fromisoformat(str(snapshot["trade_date"])),
                        str(snapshot["effective_regime"]),
                    )
                for item in payload.items:
                    if item.snapshot_id is None:
                        continue
                    key = (item.snapshot_id, item.ts_code)
                    if key in candidate_ranks:
                        continue
                    candidate = db.execute(
                        """SELECT rank_no FROM screening_candidates
                        WHERE snapshot_id=? AND ts_code=?""",
                        key,
                    ).fetchone()
                    if candidate is not None:
                        candidate_ranks[key] = int(candidate[0])

        # Phase 2: compute Parquet-based returns outside any SQLite transaction.
        prepared: list[tuple[object, ...]] = []
        annotations: list[tuple[int, str]] = []
        for item in payload.items:
            rank: int | None = None
            regime: str | None = None
            benchmark = item.benchmark_topk_return_pct
            benchmark_source: Literal["AUTO", "MANUAL"] = (
                "AUTO" if benchmark is None else "MANUAL"
            )
            if item.snapshot_id is not None:
                snapshot_date, regime = snapshot_meta[item.snapshot_id]
                if item.entry_date < snapshot_date:
                    raise ApiError(
                        400,
                        "INVALID_ARGUMENT",
                        "entry_date precedes snapshot trade_date",
                    )
                rank = candidate_ranks.get((item.snapshot_id, item.ts_code))
                if rank is not None and payload.mark_candidates_bought:
                    annotations.append((item.snapshot_id, item.ts_code))
            if (
                benchmark is None
                and item.exit_date is not None
                and item.snapshot_id is not None
            ):
                benchmark = _benchmark_return(
                    context.repository,
                    context.store,
                    item.snapshot_id,
                    item.entry_date,
                    item.exit_date,
                )
            realized, realized_source = _realized_return(
                context.store,
                item.ts_code,
                item.entry_date,
                item.entry_price,
                item.exit_date,
                item.exit_price,
            )
            prepared.append(
                (
                    item.ts_code,
                    item.entry_date.isoformat(),
                    float(item.entry_price),
                    item.entry_shares,
                    item.exit_date.isoformat() if item.exit_date else None,
                    float(item.exit_price) if item.exit_price is not None else None,
                    item.exit_shares,
                    rank,
                    regime,
                    float(realized) if realized is not None else None,
                    float(benchmark) if benchmark is not None else None,
                    item.snapshot_id,
                    item.note,
                    now,
                    now,
                    realized_source,
                    benchmark_source,
                    item.account_id,
                )
            )

        # Phase 3: atomic IMMEDIATE write transaction with FK-race handling.
        created_ids: list[int] = []
        try:
            with transaction(context.config.database_path, immediate=True) as db:
                for row_values in prepared:
                    cursor = db.execute(
                        """INSERT INTO trade_journal (
                            ts_code, entry_date, entry_price, entry_shares,
                            exit_date, exit_price, exit_shares,
                            model_rank_at_entry, regime_at_entry,
                            realized_return_pct, benchmark_topk_return_pct,
                            snapshot_id, note, created_at, updated_at,
                            realized_return_source, benchmark_source, account_id
                        ) VALUES (
                            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                        )""",
                        row_values,
                    )
                    if cursor.lastrowid is not None:
                        created_ids.append(int(cursor.lastrowid))
                for snap_id, code in annotations:
                    db.execute(
                        """INSERT INTO screening_annotations
                        (snapshot_id, ts_code, user_action, user_note)
                        VALUES (?, ?, 'BOUGHT', NULL)
                        ON CONFLICT(snapshot_id, ts_code)
                        DO UPDATE SET user_action='BOUGHT'""",
                        (snap_id, code),
                    )
        except sqlite3.IntegrityError as error:
            raise ApiError(
                404,
                "RESOURCE_NOT_FOUND",
                "Screening snapshot not found",
            ) from error

        trades: list[dict[str, object]] = []
        for tid in created_ids:
            row = context.repository.journal_trade(tid)
            if row is not None:
                trades.append(_trade_fields(row))
        names = _lookup_names(context.store, [str(t["ts_code"]) for t in trades])
        enriched = [
            {**t, "name": names.get(str(t["ts_code"]))} for t in trades
        ]
        return {"trades": enriched, "created_count": len(enriched)}

    return await to_thread(create_batch)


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
        benchmark_source: Literal["AUTO", "MANUAL"] = (
            "AUTO" if benchmark is None else "MANUAL"
        )
        if payload.account_id is not None:
            if context.repository.get_trading_account(payload.account_id) is None:
                raise ApiError(
                    404,
                    "RESOURCE_NOT_FOUND",
                    f"Trading account not found: {payload.account_id}",
                )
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
        realized, realized_source = _realized_return(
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
                benchmark_source=benchmark_source,
                realized_return_source=realized_source,
                snapshot_id=payload.snapshot_id,
                account_id=payload.account_id,
                note=payload.note,
                created_at=now,
                updated_at=now,
            )
        )
        row = context.repository.journal_trade(trade_id)
        assert row is not None
        return {"trade": _trade_fields(row)}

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
        if "account_id" in values and values["account_id"] is not None:
            acc_id = int(values["account_id"])
            if context.repository.get_trading_account(acc_id) is None:
                raise ApiError(
                    404,
                    "RESOURCE_NOT_FOUND",
                    f"Trading account not found: {values['account_id']}",
                )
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
        exit_text = exit_date.isoformat() if isinstance(exit_date, date) else None
        exit_changed = exit_text != old["exit_date"]
        if exit_changed or exit_price != old["exit_price"]:
            realized, realized_source = _realized_return(
                context.store,
                str(old["ts_code"]),
                entry_date,
                float(old["entry_price"]),
                exit_date,
                float(exit_price) if exit_price is not None else None,
            )
            values["realized_return_pct"] = realized
            values["realized_return_source"] = realized_source
        values["exit_date"] = exit_text
        if "benchmark_topk_return_pct" in payload.model_fields_set:
            values["benchmark_source"] = (
                "MANUAL" if payload.benchmark_topk_return_pct is not None else "AUTO"
            )
        source = values.get("benchmark_source", old["benchmark_source"])
        if source == "AUTO" and (exit_changed or "benchmark_source" in values):
            snapshot_id = old.get("snapshot_id")
            values["benchmark_topk_return_pct"] = (
                _benchmark_return(
                    context.repository,
                    context.store,
                    int(snapshot_id),
                    entry_date,
                    exit_date,
                )
                if snapshot_id is not None and isinstance(exit_date, date)
                else None
            )
        values["updated_at"] = _now()
        assignments = ", ".join(f"{key}=?" for key in values)
        with transaction(context.config.database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            current = db.execute(
                "SELECT * FROM trade_journal WHERE id=?", (trade_id,)
            ).fetchone()
            if current is None:
                raise ApiError(404, "RESOURCE_NOT_FOUND", "Journal trade not found")
            current_dict = dict(current)
            old_raw = {k: v for k, v in old.items() if k != "account_name"}
            if current_dict != old_raw:
                raise ApiError(409, "CONFLICT", "Journal trade changed during update")
            db.execute(
                f"UPDATE trade_journal SET {assignments} WHERE id=?",
                [*values.values(), trade_id],
            )
        result = context.repository.journal_trade(trade_id)
        assert result is not None
        return {"trade": _trade_fields(result)}

    return await to_thread(update)


@router.post(
    "/trades/{trade_id}/partial-close",
    operation_id="partialCloseJournalTrade",
    response_model=JournalTradePartialCloseResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def partial_close_journal_trade(
    request: Request,
    payload: JournalTradePartialCloseRequest,
    trade_id: int = Path(ge=1),
) -> dict[str, object]:
    context = request.app.state.context

    def partial_close() -> dict[str, object]:
        old = context.repository.journal_trade(trade_id)
        if old is None:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "Journal trade not found")
        if old.get("exit_date") is not None:
            raise ApiError(409, "CONFLICT", "Journal trade is already closed")
        entry_date = date.fromisoformat(str(old["entry_date"]))
        if payload.exit_date < entry_date:
            raise ApiError(400, "INVALID_ARGUMENT", "exit_date precedes entry_date")
        old_entry_shares = int(old["entry_shares"])
        if payload.exit_shares > old_entry_shares:
            raise ApiError(
                400,
                "INVALID_ARGUMENT",
                "exit_shares exceeds current open entry_shares",
            )
        realized, realized_source = _realized_return(
            context.store,
            str(old["ts_code"]),
            entry_date,
            float(old["entry_price"]),
            payload.exit_date,
            payload.exit_price,
        )
        snapshot_id = old.get("snapshot_id")
        if old.get("benchmark_source") == "MANUAL":
            benchmark = old.get("benchmark_topk_return_pct")
            benchmark_source: Literal["AUTO", "MANUAL", "UNKNOWN"] = "MANUAL"
        else:
            benchmark = (
                _benchmark_return(
                    context.repository,
                    context.store,
                    int(snapshot_id),
                    entry_date,
                    payload.exit_date,
                )
                if snapshot_id is not None
                else None
            )
            benchmark_source = "AUTO"
        now = _now()
        exit_text = payload.exit_date.isoformat()
        close_note = payload.note if payload.note is not None else old.get("note")

        with transaction(context.config.database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            current = db.execute(
                "SELECT * FROM trade_journal WHERE id=?", (trade_id,)
            ).fetchone()
            if current is None:
                raise ApiError(404, "RESOURCE_NOT_FOUND", "Journal trade not found")
            old_raw = {k: v for k, v in old.items() if k != "account_name"}
            if dict(current) != old_raw:
                raise ApiError(409, "CONFLICT", "Journal trade changed during update")
            if payload.exit_shares == old_entry_shares:
                db.execute(
                    """UPDATE trade_journal SET exit_date=?, exit_price=?,
                    exit_shares=?, realized_return_pct=?,
                    realized_return_source=?, benchmark_topk_return_pct=?,
                    benchmark_source=?, note=?, updated_at=? WHERE id=?""",
                    (
                        exit_text,
                        float(payload.exit_price),
                        payload.exit_shares,
                        float(realized) if realized is not None else None,
                        realized_source,
                        float(benchmark) if benchmark is not None else None,
                        benchmark_source,
                        close_note,
                        now,
                        trade_id,
                    ),
                )
                closed_id = trade_id
                remaining_id: int | None = None
            else:
                remaining_shares = old_entry_shares - payload.exit_shares
                db.execute(
                    """UPDATE trade_journal SET entry_shares=?, updated_at=?
                    WHERE id=?""",
                    (remaining_shares, now, trade_id),
                )
                cursor = db.execute(
                    """INSERT INTO trade_journal (
                        ts_code, entry_date, entry_price, entry_shares,
                        exit_date, exit_price, exit_shares,
                        model_rank_at_entry, regime_at_entry,
                        realized_return_pct, benchmark_topk_return_pct,
                        snapshot_id, note, created_at, updated_at,
                        realized_return_source, benchmark_source, account_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        old["ts_code"],
                        old["entry_date"],
                        float(old["entry_price"]),
                        payload.exit_shares,
                        exit_text,
                        float(payload.exit_price),
                        payload.exit_shares,
                        old.get("model_rank_at_entry"),
                        old.get("regime_at_entry"),
                        float(realized) if realized is not None else None,
                        float(benchmark) if benchmark is not None else None,
                        snapshot_id,
                        close_note,
                        now,
                        now,
                        realized_source,
                        benchmark_source,
                        old.get("account_id"),
                    ),
                )
                closed_id = int(cursor.lastrowid) if cursor.lastrowid is not None else 0
                remaining_id = trade_id

        closed_row = context.repository.journal_trade(closed_id)
        assert closed_row is not None
        remaining_row = (
            context.repository.journal_trade(remaining_id)
            if remaining_id is not None
            else None
        )
        return {
            "closed_trade": _trade_fields(closed_row),
            "remaining_trade": (
                _trade_fields(remaining_row) if remaining_row is not None else None
            ),
        }

    return await to_thread(partial_close)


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
