"""Authenticated loopback ASGI service and parent-process lifecycle."""

import asyncio
import json
import logging
import os
import secrets
import socket
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from threading import Thread
from typing import AsyncIterator, TextIO

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import Response

from quant_engine.api.context import AppContext
from quant_engine.api.errors import (
    StrictJSONResponse,
    error_body,
    install_error_handlers,
)
from quant_engine.api.routes import (
    accounts,
    backtest,
    data,
    jobs,
    journal,
    regime,
    screening,
    stocks,
    strategies,
    system,
    workspace,
)
from quant_engine.api.sync_history import retry_sync_cleanup
from quant_engine.config import WorkspaceConfig, initialize_workspace
from quant_engine.data.sync_state import recover_sync
from quant_engine.db.sqlite import initialize_database

LOOPBACK = "127.0.0.1"
_ROUTERS = (
    system.router,
    workspace.router,
    jobs.router,
    data.router,
    regime.router,
    strategies.router,
    screening.router,
    accounts.router,
    journal.router,
    stocks.router,
    backtest.router,
)


def create_openapi_app() -> FastAPI:
    """Build the route schema without initializing a workspace or executors."""
    app = FastAPI(
        title="TideSeeker Local API",
        version="0.3.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        default_response_class=StrictJSONResponse,
    )
    app.openapi_version = "3.1.0"
    for router in _ROUTERS:
        app.include_router(router)
    return app


def create_app(
    port: int,
    session_token: str,
    config: WorkspaceConfig | None = None,
) -> FastAPI:
    if not 1 <= port <= 65535 or not session_token:
        raise ValueError("The local service needs a bound port and a session token")
    workspace = config or initialize_workspace()
    initialize_database(workspace.database_path)
    context = AppContext.create(workspace)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await asyncio.to_thread(
            context.repository.fail_orphaned_jobs, "ENGINE_RESTARTED"
        )
        await asyncio.to_thread(recover_sync, workspace)
        await asyncio.to_thread(retry_sync_cleanup, workspace)
        try:
            yield
        finally:
            await asyncio.to_thread(context.jobs.shutdown)

    app = FastAPI(
        title="TideSeeker Local API",
        version="0.3.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        default_response_class=StrictJSONResponse,
        lifespan=lifespan,
    )
    app.openapi_version = "3.1.0"
    app.state.context = context
    install_error_handlers(app)
    allowed_hosts = {LOOPBACK, "localhost", f"{LOOPBACK}:{port}", f"localhost:{port}"}
    expected = session_token.encode("ascii")

    @app.middleware("http")
    async def authorize(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        hosts = request.headers.getlist("host")
        if len(hosts) != 1 or hosts[0].lower() not in allowed_hosts:
            return StrictJSONResponse(
                error_body("FORBIDDEN_HOST", "Invalid Host"), status_code=403
            )
        tokens = request.headers.getlist("x-session-token")
        if len(tokens) != 1 or not secrets.compare_digest(
            tokens[0].encode("latin-1"), expected
        ):
            return StrictJSONResponse(
                error_body("UNAUTHORIZED", "Invalid session token"), status_code=401
            )
        return await call_next(request)

    for router in _ROUTERS:
        app.include_router(router)

    return app


class _EngineServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, announce: Callable[[], None]) -> None:
        super().__init__(config)
        self._announce = announce

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started and not self.should_exit:
            self._announce()


def _watch_parent(
    descriptor: int | None,
    loop: asyncio.AbstractEventLoop,
    stop: Callable[[], None],
) -> None:
    if descriptor is not None:
        try:
            while os.read(descriptor, 4096):
                pass
        except OSError:
            pass
    try:
        loop.call_soon_threadsafe(stop)
    except RuntimeError:
        # A platform signal may have already stopped the event loop.
        pass


async def serve(handshake: TextIO, stdin_fd: int | None) -> None:
    """Reserve the loopback socket once and announce only after ASGI startup."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        # HTTP headers and small bodies may be written separately. Don't wait
        # for a delayed ACK between writes on a persistent loopback connection.
        listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        listener.bind((LOOPBACK, 0))
        port = int(listener.getsockname()[1])
        token = secrets.token_urlsafe(32)

        def announce() -> None:
            json.dump(
                {
                    "event": "ENGINE_READY",
                    "host": LOOPBACK,
                    "port": port,
                    "session_token": token,
                    "pid": os.getpid(),
                },
                handshake,
            )
            handshake.write("\n")
            handshake.flush()
            handshake.close()

        config = uvicorn.Config(
            create_app(port, token),
            host=LOOPBACK,
            port=0,
            workers=1,
            loop="asyncio",
            http="h11",
            ws="none",
            log_config=None,
            access_log=False,
            proxy_headers=False,
            server_header=False,
            timeout_graceful_shutdown=1,
        )
        server = _EngineServer(config, announce)

        def parent_closed() -> None:
            logging.getLogger(__name__).info("Parent stdin closed; shutting down")
            server.should_exit = True

        Thread(
            target=_watch_parent,
            args=(stdin_fd, asyncio.get_running_loop(), parent_closed),
            daemon=True,
            name="parent-stdin",
        ).start()
        await server.serve(sockets=[listener])
