"""Consistent, path-safe API errors and strict JSON responses."""

import json
import logging
import sqlite3
from datetime import date, datetime
from enum import Enum
from math import isfinite
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from quant_engine.data.generations import GenerationBusyError
from quant_engine.data.sync_errors import DisclosureTimelineError


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: object | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return value if isfinite(value) else None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Enum):
        return json_safe(value.value)
    if isinstance(value, Path):
        return "<path>"
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    if hasattr(value, "model_dump"):
        return json_safe(value.model_dump(mode="python"))
    return str(value)


class StrictJSONResponse(JSONResponse):
    def render(self, content: Any) -> bytes:
        return json.dumps(
            json_safe(content),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")


def error_body(
    code: str, message: str, details: object | None = None
) -> dict[str, object]:
    return {"error": {"code": code, "message": message, "details": details}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error_handler(_: Request, error: ApiError) -> StrictJSONResponse:
        return StrictJSONResponse(
            error_body(error.code, error.message, error.details),
            status_code=error.status_code,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _: Request, error: RequestValidationError
    ) -> StrictJSONResponse:
        details = [
            {"loc": list(item.get("loc", ())), "type": item.get("type", "invalid")}
            for item in error.errors()
        ]
        return StrictJSONResponse(
            error_body("VALIDATION_ERROR", "Request validation failed", details),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(
        _: Request, error: StarletteHTTPException
    ) -> StrictJSONResponse:
        status_code = error.status_code
        code = {
            404: "RESOURCE_NOT_FOUND",
            405: "INVALID_ARGUMENT",
        }.get(status_code, "INVALID_ARGUMENT")
        message = "Resource not found" if status_code == 404 else "Request not allowed"
        return StrictJSONResponse(error_body(code, message), status_code=status_code)

    @app.exception_handler(DisclosureTimelineError)
    async def disclosure_error_handler(
        _: Request, error: DisclosureTimelineError
    ) -> StrictJSONResponse:
        return StrictJSONResponse(
            error_body("CONFLICT", error.public_message, {"reason": error.code.value}),
            status_code=409,
        )

    @app.exception_handler(GenerationBusyError)
    async def generation_busy_handler(
        _: Request, error: GenerationBusyError
    ) -> StrictJSONResponse:
        return StrictJSONResponse(
            error_body(
                "CONFLICT",
                "Workspace market data is temporarily busy; retry shortly",
                {"reason": "STORAGE_BUSY"},
            ),
            status_code=409,
        )

    @app.exception_handler(sqlite3.OperationalError)
    async def sqlite_operational_handler(
        _: Request, error: sqlite3.OperationalError
    ) -> StrictJSONResponse:
        text = str(error).lower()
        code = getattr(error, "sqlite_errorcode", None)
        if (
            code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
            or "locked" in text
            or "busy" in text
        ):
            return StrictJSONResponse(
                error_body(
                    "CONFLICT",
                    "Workspace database is temporarily busy; retry shortly",
                    {"reason": "DATABASE_BUSY"},
                ),
                status_code=409,
            )
        return await internal_error_handler(_, error)

    @app.exception_handler(Exception)
    async def internal_error_handler(
        _: Request, error: Exception
    ) -> StrictJSONResponse:
        logging.getLogger("quant_engine.api").exception(
            "Unhandled local API exception", exc_info=error
        )
        return StrictJSONResponse(
            error_body("INTERNAL_ERROR", "The engine could not complete the request"),
            status_code=500,
        )
