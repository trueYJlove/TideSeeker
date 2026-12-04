"""Authenticated loopback ASGI service and parent-process lifecycle."""

import asyncio
import json
import logging
import os
import secrets
import socket
from collections.abc import Awaitable, Callable
from threading import Thread
from typing import TextIO

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

LOOPBACK = "127.0.0.1"


def create_app(port: int, session_token: str) -> FastAPI:
    if not 1 <= port <= 65535 or not session_token:
        raise ValueError("The local service needs a bound port and a session token")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    allowed_hosts = {LOOPBACK, "localhost", f"{LOOPBACK}:{port}", f"localhost:{port}"}
    expected = session_token.encode("ascii")

    @app.middleware("http")
    async def authorize(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        hosts = request.headers.getlist("host")
        if len(hosts) != 1 or hosts[0].lower() not in allowed_hosts:
            return JSONResponse({"detail": "Invalid Host"}, status_code=403)
        tokens = request.headers.getlist("x-session-token")
        if len(tokens) != 1 or not secrets.compare_digest(
            tokens[0].encode("latin-1"), expected
        ):
            return JSONResponse({"detail": "Invalid session token"}, status_code=401)
        return await call_next(request)

    @app.get("/api/v1/system/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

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
