"""Quitting the desktop ends the embedded service even while a client holds a streaming request open
(2026-12-02: twice the service waited for open requests, gave up after 45 s, failed its shutdown and the process
stayed behind)."""
import socket
import threading
import time

import anyio
import httpx
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from game_hub import desktop
from game_hub.launcher import SERVICE_ID
from game_hub.paths import data_identity


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def test_stop_ends_the_service_while_a_stream_is_open(tmp_path, monkeypatch):
    shut_down = threading.Event()

    async def health(_):
        return JSONResponse({'service_id': SERVICE_ID, 'data_id': data_identity(tmp_path), 'worker_running': True})

    async def stream(_):
        async def forever():
            while True:
                yield b'.'
                await anyio.sleep(.2)
        return StreamingResponse(forever())

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_):
        yield
        shut_down.set()

    app = Starlette(routes=[Route('/api/health', health), Route('/stream', stream)], lifespan=lifespan)
    monkeypatch.setattr('game_hub.app.create_app', lambda directory: app)
    server = desktop.EmbeddedServer(tmp_path, free_port())
    assert server.start()

    opened = threading.Event()

    def hold():
        try:
            with httpx.stream('GET', server.url + '/stream', timeout=None, trust_env=False) as response:
                for _ in response.iter_bytes():
                    opened.set()
        except httpx.HTTPError:
            pass
    threading.Thread(target=hold, daemon=True).start()
    assert opened.wait(10)

    began = time.monotonic()
    server.stop()
    assert not server.thread.is_alive()
    assert shut_down.is_set()                      # the app's own shutdown (worker stop) still ran
    assert time.monotonic() - began < desktop.GRACEFUL_SHUTDOWN_SECONDS + 10
