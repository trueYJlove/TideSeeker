"""Trading account ledger, cash-flow, and net-asset calibration endpoints."""

import sqlite3
from asyncio import to_thread
from datetime import UTC, datetime

from fastapi import APIRouter, Path, Request, status

from quant_engine.api.errors import ApiError, StrictJSONResponse
from quant_engine.api.journal_performance import compute_account_summary
from quant_engine.api.response_schemas import (
    API_ERROR_RESPONSES,
    AccountCashFlowDeleteResponse,
    AccountCashFlowMutationResponse,
    AccountCashFlowsResponse,
    TradingAccountClaimTradesResponse,
    TradingAccountDeleteResponse,
    TradingAccountResponse,
    TradingAccountsResponse,
)
from quant_engine.api.schemas import (
    AccountCashFlowCreateRequest,
    TradingAccountCalibrateRequest,
    TradingAccountClaimTradesRequest,
    TradingAccountCreateRequest,
    TradingAccountUpdateRequest,
)
from quant_engine.api.strategy_service import validate_strategy_id
from quant_engine.db.sqlite import transaction

router = APIRouter(prefix="/api/v1/accounts", tags=["accounts"])


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _get_account_or_404(
    repository_db: object, account_id: int
) -> dict[str, object]:
    from quant_engine.db.repositories import WorkspaceRepository

    assert isinstance(repository_db, WorkspaceRepository)
    account = repository_db.get_trading_account(account_id)
    if account is None:
        raise ApiError(
            404, "RESOURCE_NOT_FOUND", f"Trading account not found: {account_id}"
        )
    return account


@router.get(
    "",
    operation_id="listTradingAccounts",
    response_model=TradingAccountsResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_trading_accounts(request: Request) -> dict[str, object]:
    context = request.app.state.context

    def query() -> dict[str, object]:
        rows = context.repository.list_trading_accounts()
        items = [
            compute_account_summary(
                context.config.database_path, context.store, row
            )
            for row in rows
        ]
        total_unassigned, open_unassigned = (
            context.repository.unassigned_trade_counts()
        )
        return {
            "items": items,
            "unassigned_trades_count": total_unassigned,
            "unassigned_open_trades_count": open_unassigned,
        }

    return await to_thread(query)


@router.post(
    "",
    operation_id="createTradingAccount",
    status_code=status.HTTP_201_CREATED,
    response_model=TradingAccountResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def create_trading_account(
    payload: TradingAccountCreateRequest, request: Request
) -> dict[str, object]:
    if payload.strategy_id is not None:
        validate_strategy_id(payload.strategy_id)
    context = request.app.state.context

    def create() -> dict[str, object]:
        now = _now()
        try:
            with transaction(context.config.database_path, immediate=True) as db:
                count_row = db.execute(
                    "SELECT COUNT(*) FROM trading_accounts"
                ).fetchone()
                is_first = int(count_row[0]) == 0 if count_row is not None else True
                make_default = is_first or payload.is_default
                if make_default:
                    db.execute("UPDATE trading_accounts SET is_default = 0")
                cursor = db.execute(
                    """INSERT INTO trading_accounts
                    (name, initial_capital, strategy_id, include_fees, is_default,
                     note, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        payload.name,
                        float(payload.initial_capital),
                        payload.strategy_id,
                        1 if payload.include_fees else 0,
                        1 if make_default else 0,
                        payload.note.strip() if payload.note else None,
                        now,
                        now,
                    ),
                )
                assert cursor.lastrowid is not None
                account_id = int(cursor.lastrowid)
                if payload.claim_unassigned_trades:
                    db.execute(
                        """UPDATE trade_journal SET account_id = ?
                        WHERE account_id IS NULL""",
                        (account_id,),
                    )
        except sqlite3.IntegrityError as error:
            raise ApiError(
                409,
                "CONFLICT",
                f"Trading account name already exists: {payload.name}",
            ) from error
        row = context.repository.get_trading_account(account_id)
        assert row is not None
        return {
            "account": compute_account_summary(
                context.config.database_path, context.store, row
            )
        }

    return await to_thread(create)


@router.patch(
    "/{account_id}",
    operation_id="updateTradingAccount",
    response_model=TradingAccountResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def update_trading_account(
    request: Request,
    payload: TradingAccountUpdateRequest,
    account_id: int = Path(ge=1),
) -> dict[str, object]:
    if payload.strategy_id is not None:
        validate_strategy_id(payload.strategy_id)
    context = request.app.state.context

    def update() -> dict[str, object]:
        _get_account_or_404(context.repository, account_id)
        fields = payload.model_dump(exclude_unset=True)
        updates: dict[str, object] = {"updated_at": _now()}
        if "name" in fields and fields["name"] is not None:
            updates["name"] = str(fields["name"])
        if "initial_capital" in fields and fields["initial_capital"] is not None:
            updates["initial_capital"] = float(fields["initial_capital"])
        if "strategy_id" in fields:
            updates["strategy_id"] = fields["strategy_id"]
        if "include_fees" in fields and fields["include_fees"] is not None:
            updates["include_fees"] = 1 if fields["include_fees"] else 0
        if "note" in fields:
            note_val = fields["note"]
            updates["note"] = (
                note_val.strip()
                if isinstance(note_val, str) and note_val.strip()
                else None
            )
        if "is_default" in fields and fields["is_default"] is not None:
            updates["is_default"] = 1 if fields["is_default"] else 0

        try:
            with transaction(context.config.database_path, immediate=True) as db:
                if updates.get("is_default") == 1:
                    db.execute("UPDATE trading_accounts SET is_default = 0")
                assignments = ", ".join(f"{k}=?" for k in updates)
                cursor = db.execute(
                    f"UPDATE trading_accounts SET {assignments} WHERE id=?",
                    [*updates.values(), account_id],
                )
                if cursor.rowcount == 0:
                    raise ApiError(
                        404,
                        "RESOURCE_NOT_FOUND",
                        f"Trading account not found: {account_id}",
                    )
                if updates.get("is_default") == 0:
                    has_default = db.execute(
                        "SELECT 1 FROM trading_accounts WHERE is_default = 1 LIMIT 1"
                    ).fetchone()
                    if has_default is None:
                        fallback = db.execute(
                            "SELECT id FROM trading_accounts ORDER BY id ASC LIMIT 1"
                        ).fetchone()
                        if fallback is not None:
                            db.execute(
                                "UPDATE trading_accounts SET is_default = 1 WHERE id=?",
                                (int(fallback[0]),),
                            )
        except sqlite3.IntegrityError as error:
            raise ApiError(
                409,
                "CONFLICT",
                "Trading account name already exists",
            ) from error
        row = context.repository.get_trading_account(account_id)
        assert row is not None
        return {
            "account": compute_account_summary(
                context.config.database_path, context.store, row
            )
        }

    return await to_thread(update)


@router.delete(
    "/{account_id}",
    operation_id="deleteTradingAccount",
    response_model=TradingAccountDeleteResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def delete_trading_account(
    request: Request, account_id: int = Path(ge=1)
) -> dict[str, object]:
    context = request.app.state.context

    def delete() -> None:
        with transaction(context.config.database_path, immediate=True) as db:
            row = db.execute(
                "SELECT is_default FROM trading_accounts WHERE id=?", (account_id,)
            ).fetchone()
            if row is None:
                raise ApiError(
                    404,
                    "RESOURCE_NOT_FOUND",
                    f"Trading account not found: {account_id}",
                )
            was_default = bool(row[0])
            db.execute("DELETE FROM trading_accounts WHERE id=?", (account_id,))
            if was_default:
                next_row = db.execute(
                    "SELECT id FROM trading_accounts ORDER BY id ASC LIMIT 1"
                ).fetchone()
                if next_row is not None:
                    db.execute(
                        "UPDATE trading_accounts SET is_default = 1 WHERE id=?",
                        (int(next_row[0]),),
                    )

    await to_thread(delete)
    return {"deleted": True, "id": account_id}


@router.get(
    "/{account_id}/cash-flows",
    operation_id="listAccountCashFlows",
    response_model=AccountCashFlowsResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def list_account_cash_flows(
    request: Request, account_id: int = Path(ge=1)
) -> dict[str, object]:
    context = request.app.state.context

    def query() -> dict[str, object]:
        _get_account_or_404(context.repository, account_id)
        rows = context.repository.list_account_cash_flows(account_id)
        rows_desc = list(reversed(rows))
        return {"items": rows_desc, "total": len(rows_desc)}

    return await to_thread(query)


@router.post(
    "/{account_id}/cash-flows",
    operation_id="createAccountCashFlow",
    status_code=status.HTTP_201_CREATED,
    response_model=AccountCashFlowMutationResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def create_account_cash_flow(
    request: Request,
    payload: AccountCashFlowCreateRequest,
    account_id: int = Path(ge=1),
) -> dict[str, object]:
    context = request.app.state.context

    def create() -> dict[str, object]:
        now = _now()
        with transaction(context.config.database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            exists = db.execute(
                "SELECT id FROM trading_accounts WHERE id=?", (account_id,)
            ).fetchone()
            if exists is None:
                raise ApiError(
                    404,
                    "RESOURCE_NOT_FOUND",
                    f"Trading account not found: {account_id}",
                )
            cursor = db.execute(
                """INSERT INTO account_cash_flows
                (account_id, flow_date, flow_type, amount, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    account_id,
                    payload.flow_date.isoformat(),
                    payload.flow_type,
                    float(payload.amount),
                    payload.note.strip() if payload.note else None,
                    now,
                ),
            )
            assert cursor.lastrowid is not None
            flow_id = int(cursor.lastrowid)
            db.execute(
                "UPDATE trading_accounts SET updated_at=? WHERE id=?",
                (now, account_id),
            )
            cf_row = db.execute(
                "SELECT * FROM account_cash_flows WHERE id=?", (flow_id,)
            ).fetchone()
            assert cf_row is not None
            cash_flow = dict(cf_row)
        acc = context.repository.get_trading_account(account_id)
        assert acc is not None
        return {
            "cash_flow": cash_flow,
            "account": compute_account_summary(
                context.config.database_path, context.store, acc
            ),
        }

    return await to_thread(create)


@router.post(
    "/{account_id}/calibrate",
    operation_id="calibrateTradingAccount",
    status_code=status.HTTP_201_CREATED,
    response_model=AccountCashFlowMutationResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def calibrate_trading_account(
    request: Request,
    payload: TradingAccountCalibrateRequest,
    account_id: int = Path(ge=1),
) -> dict[str, object]:
    context = request.app.state.context

    def calibrate() -> dict[str, object]:
        acc = _get_account_or_404(context.repository, account_id)
        derived = compute_account_summary(
            context.config.database_path,
            context.store,
            acc,
            as_of=payload.as_of_date,
        )
        derived_equity = float(derived["current_equity"])  # type: ignore[arg-type]
        derived_cash = float(derived["current_cash"])  # type: ignore[arg-type]
        derived_mv = float(derived["current_market_value"])  # type: ignore[arg-type]

        if payload.mode == "equity":
            if payload.target_value < derived_mv - 0.01:
                raise ApiError(
                    400,
                    "INVALID_ARGUMENT",
                    f"实际账户净资产（¥{payload.target_value:,.2f}）不能低于当日未平仓持仓市值（¥{derived_mv:,.2f}）",
                )
            delta = round(payload.target_value - derived_equity, 2)
            default_note = (
                f"按实际净资产校准至 ¥{payload.target_value:,.2f}"
                f"（调整 {delta:+,.2f}）"
            )
        else:
            delta = round(payload.target_value - derived_cash, 2)
            default_note = (
                f"按实际可用现金校准至 ¥{payload.target_value:,.2f}"
                f"（调整 {delta:+,.2f}）"
            )

        note_text = (
            payload.note.strip()
            if payload.note and payload.note.strip()
            else default_note
        )
        now = _now()
        with transaction(context.config.database_path, immediate=True) as db:
            db.row_factory = sqlite3.Row
            cursor = db.execute(
                """INSERT INTO account_cash_flows
                (account_id, flow_date, flow_type, amount, note, created_at)
                VALUES (?, ?, 'CALIBRATION', ?, ?, ?)""",
                (
                    account_id,
                    payload.as_of_date.isoformat(),
                    float(delta),
                    note_text,
                    now,
                ),
            )
            assert cursor.lastrowid is not None
            flow_id = int(cursor.lastrowid)
            db.execute(
                "UPDATE trading_accounts SET updated_at=? WHERE id=?",
                (now, account_id),
            )
            cf_row = db.execute(
                "SELECT * FROM account_cash_flows WHERE id=?", (flow_id,)
            ).fetchone()
            assert cf_row is not None
            cash_flow = dict(cf_row)
        fresh = context.repository.get_trading_account(account_id)
        assert fresh is not None
        return {
            "cash_flow": cash_flow,
            "account": compute_account_summary(
                context.config.database_path, context.store, fresh
            ),
        }

    return await to_thread(calibrate)


@router.delete(
    "/{account_id}/cash-flows/{flow_id}",
    operation_id="deleteAccountCashFlow",
    response_model=AccountCashFlowDeleteResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def delete_account_cash_flow(
    request: Request,
    account_id: int = Path(ge=1),
    flow_id: int = Path(ge=1),
) -> dict[str, object]:
    context = request.app.state.context

    def delete() -> dict[str, object]:
        now = _now()
        with transaction(context.config.database_path, immediate=True) as db:
            cursor = db.execute(
                "DELETE FROM account_cash_flows WHERE id=? AND account_id=?",
                (flow_id, account_id),
            )
            if cursor.rowcount == 0:
                raise ApiError(
                    404,
                    "RESOURCE_NOT_FOUND",
                    f"Cash flow not found: {flow_id}",
                )
            db.execute(
                "UPDATE trading_accounts SET updated_at=? WHERE id=?",
                (now, account_id),
            )
        fresh = context.repository.get_trading_account(account_id)
        assert fresh is not None
        return {
            "deleted": True,
            "id": flow_id,
            "account": compute_account_summary(
                context.config.database_path, context.store, fresh
            ),
        }

    return await to_thread(delete)


@router.post(
    "/{account_id}/claim-trades",
    operation_id="claimUnassignedTrades",
    response_model=TradingAccountClaimTradesResponse,
    response_class=StrictJSONResponse,
    responses=API_ERROR_RESPONSES,
)
async def claim_unassigned_trades(
    request: Request,
    payload: TradingAccountClaimTradesRequest,
    account_id: int = Path(ge=1),
) -> dict[str, object]:
    if payload.strategy_id is not None:
        validate_strategy_id(payload.strategy_id)
    context = request.app.state.context

    def claim() -> dict[str, object]:
        acc = _get_account_or_404(context.repository, account_id)
        with transaction(context.config.database_path, immediate=True) as db:
            if payload.strategy_id is not None:
                cursor = db.execute(
                    """UPDATE trade_journal SET account_id = ?
                    WHERE account_id IS NULL
                      AND snapshot_id IN (
                          SELECT id FROM daily_screening_snapshots
                          WHERE strategy_id = ?
                      )""",
                    (account_id, payload.strategy_id),
                )
            else:
                cursor = db.execute(
                    """UPDATE trade_journal SET account_id = ?
                    WHERE account_id IS NULL""",
                    (account_id,),
                )
            claimed_count = int(cursor.rowcount)
        return {
            "claimed_count": claimed_count,
            "account": compute_account_summary(
                context.config.database_path, context.store, acc
            ),
        }

    return await to_thread(claim)
