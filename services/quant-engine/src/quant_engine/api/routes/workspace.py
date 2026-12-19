"""Workspace operations are authenticated; paths come from main-process pickers."""

import logging
import sqlite3
from asyncio import to_thread
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import polars as pl
from fastapi import APIRouter, Request

from quant_engine.api.errors import ApiError
from quant_engine.api.response_schemas import API_ERROR_RESPONSES
from quant_engine.data.generations import GenerationBusyError
from quant_engine.data.market_versions import (
    MarketCleanup,
    MarketVersions,
    cleanup_market_versions,
    list_market_versions,
)
from quant_engine.workspace.models import (
    BackupPath,
    PreviewConfirmation,
    RestoreRequest,
    WorkspaceBackupPreview,
    WorkspaceRestored,
)

router = APIRouter(
    prefix="/api/v1/workspace", tags=["workspace"], responses=API_ERROR_RESPONSES
)
_T = TypeVar("_T")


async def _perform(action: Callable[[], _T]) -> _T:
    # Neither filesystem paths nor parser/DB errors belong in the public envelope.
    logger = logging.getLogger("quant_engine.workspace")
    try:
        return await to_thread(action)
    except GenerationBusyError as exc:
        logger.warning("Workspace operation busy (%s)", type(exc).__name__)
        raise ApiError(
            409, "CONFLICT", "工作区正在使用，请等待任务结束后重试。"
        ) from exc
    except FileExistsError as exc:
        logger.warning("Workspace operation target exists (%s)", type(exc).__name__)
        raise ApiError(409, "CONFLICT", "目标已存在，请另选名称。") from exc
    except (OSError, sqlite3.OperationalError) as exc:
        logger.warning(
            "Workspace operation I/O or lock failure (%s)", type(exc).__name__
        )
        raise ApiError(
            409, "CONFLICT", "无法读写，请检查目录、权限和剩余空间。"
        ) from exc
    except (
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
        sqlite3.DatabaseError,
        pl.exceptions.PolarsError,
    ) as exc:
        logger.warning("Workspace operation rejected (%s)", type(exc).__name__)
        raise ApiError(
            409, "CONFLICT", "数据不完整、版本不兼容或预览已变化，请检查后重试。"
        ) from exc


@router.get("/versions", operation_id="listMarketVersions")
async def versions(request: Request) -> MarketVersions:
    config = request.app.state.context.config
    return await _perform(lambda: list_market_versions(config))


@router.post("/versions/cleanup", operation_id="cleanupMarketVersions")
async def cleanup(request: Request, body: PreviewConfirmation) -> MarketCleanup:
    config = request.app.state.context.config
    return await _perform(
        lambda: cleanup_market_versions(config, preview_token=body.preview_token)
    )


@router.post("/backup/export", operation_id="exportWorkspaceBackup")
async def export(request: Request, body: BackupPath) -> WorkspaceBackupPreview:
    from quant_engine.workspace.bundle import export_backup

    config = request.app.state.context.config
    return await _perform(lambda: export_backup(config, Path(body.file)))


@router.post("/backup/preview", operation_id="previewWorkspaceBackup")
async def preview(body: BackupPath) -> WorkspaceBackupPreview:
    from quant_engine.workspace.bundle import preview_backup

    return await _perform(lambda: preview_backup(Path(body.file)))


@router.post("/backup/restore", operation_id="restoreWorkspaceBackup")
async def restore(request: Request, body: RestoreRequest) -> WorkspaceRestored:
    from quant_engine.workspace.bundle import restore_backup

    config = request.app.state.context.config
    return await _perform(
        lambda: restore_backup(
            config, Path(body.file), Path(body.parent), body.preview_token
        )
    )
