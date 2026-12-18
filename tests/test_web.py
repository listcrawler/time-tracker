from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from textual_serve.server import Server

from time_tracker import _main
from time_tracker.backends.sqlite_backend import SqliteBackend
from time_tracker.web import TimeTrackerServer


class WebLaunchTests(TestCase):
    def test_only_the_browser_session_opens_storage(self) -> None:
        with (
            TemporaryDirectory() as directory,
            patch("time_tracker.web.serve") as serve,
            patch("time_tracker.TimeTrackerApp") as app,
            patch("time_tracker.resolve_token", return_value=None),
        ):
            config = Path(directory) / "custom config.json"
            config.write_text('{"color_scheme": "light"}')
            db = Path(directory) / "user's entries.db"
            _main(["--web", "--config", str(config), "--backend", "sqlite", "--db", str(db)])
            app.assert_not_called()
            self.assertFalse(db.exists())

            _main(serve.call_args.args[0])
            serve.assert_called_once()
            app.return_value.run.assert_called_once_with()
            self.assertIsInstance(app.call_args.args[0], SqliteBackend)
            self.assertTrue(db.exists())
            self.assertEqual(app.call_args.kwargs["config"].color_scheme, "light")


class WebSessionTests(IsolatedAsyncioTestCase):
    async def test_rejects_other_origins(self) -> None:
        server = TimeTrackerServer("time-tracker", host="127.0.0.1")
        request = make_mocked_request("GET", "/ws", headers={"Origin": "https://example.org"})
        with self.assertRaises(web.HTTPForbidden):
            await server.handle_websocket(request)

    async def test_exclusive_session_released_on_disconnect(self) -> None:
        server = TimeTrackerServer("time-tracker", host="127.0.0.1")
        request = make_mocked_request("GET", "/ws", headers={"Origin": server.public_url})

        async def connected(_: web.Request) -> web.WebSocketResponse:
            with self.assertRaises(web.HTTPConflict):
                await server.handle_websocket(request)
            return web.WebSocketResponse()

        with patch.object(Server, "handle_websocket", side_effect=connected):
            await server.handle_websocket(request)
            await server.handle_websocket(request)
