from __future__ import annotations

import asyncio
import json
import os
import shlex
import sys

from aiohttp import web
from textual_serve.server import Server

from . import main

_WEB_ARGS = "_TIME_TRACKER_WEB_ARGS"


class TimeTrackerServer(Server):
    _active = False

    def _check_available(self) -> None:
        # Each connection starts a new process with its own snapshot of the data.
        if self._active:
            raise web.HTTPConflict(text="Quit Time Tracker in the other tab, then reload.")

    async def handle_index(self, request: web.Request) -> web.StreamResponse:
        self._check_available()
        return await super().handle_index(request)

    async def handle_websocket(self, request: web.Request) -> web.WebSocketResponse:
        if request.headers.get("Origin") not in (self.public_url, f"http://localhost:{self.port}"):
            raise web.HTTPForbidden()

        self._check_available()
        self._active = True
        try:
            return await super().handle_websocket(request)
        finally:
            self._active = False


def serve(options: list[str]) -> None:
    # Textual Serve prints its shell command. Keep paths and database URLs out of it.
    python = f'"{sys.executable}"' if os.name == "nt" else shlex.quote(sys.executable)
    server = TimeTrackerServer(
        f"{python} -m time_tracker.web", host="127.0.0.1", port=8000, title="Time Tracker"
    )
    # Textual Serve expects a current loop, which Python 3.14+ no longer creates.
    asyncio.set_event_loop(asyncio.new_event_loop())
    os.environ[_WEB_ARGS] = json.dumps(options)
    try:
        server.serve()
    finally:
        asyncio.set_event_loop(None)
        del os.environ[_WEB_ARGS]


if __name__ == "__main__":
    main(json.loads(os.environ.pop(_WEB_ARGS)))
