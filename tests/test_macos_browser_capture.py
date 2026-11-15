import asyncio
import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vrka_core.macos_browser import ResponseCapture


class Session:
    def __init__(self):
        self.events = {}
        self.reply = asyncio.Event()

    def on(self, event, callback):
        self.events[event] = callback

    async def send(self, operation, arguments):
        await self.reply.wait()
        return {"bufferedData": base64.b64encode(b"first ").decode()}

    def response(self):
        self.events["Network.responseReceived"]({
            "requestId": "1",
            "response": {"url": "https://example.invalid/video.mp4",
                         "mimeType": "video/mp4", "status": 200, "headers": {}},
        })


class MacOSBrowserCaptureTests(unittest.IsolatedAsyncioTestCase):
    async def test_response_finishes_before_stream_command_returns(self):
        with tempfile.TemporaryDirectory() as temporary:
            capture = ResponseCapture(Path(temporary) / "media")
            session = Session()
            capture.attach(session)
            session.response()
            session.events["Network.dataReceived"]({
                "requestId": "1", "data": base64.b64encode(b"second").decode(),
            })
            session.events["Network.loadingFinished"]({"requestId": "1"})
            self.assertEqual(capture.snapshot()["objects"], [])
            session.reply.set()
            await asyncio.gather(*capture.tasks)

            snapshot = capture.snapshot()
            self.assertEqual(snapshot["total_bytes"], 12)
            self.assertEqual(len(snapshot["objects"]), 1)
            object_path = capture.directory / snapshot["objects"][0]["object"]
            self.assertEqual(object_path.read_bytes(), b"first second")

    async def test_disk_limit_discards_partial_response(self):
        with tempfile.TemporaryDirectory() as temporary:
            capture = ResponseCapture(Path(temporary) / "media")
            session = Session()
            capture.attach(session)
            session.response()
            session.reply.set()
            with patch("vrka_core.macos_browser.MAX_TOTAL_BYTES", 3):
                await asyncio.gather(*capture.tasks)

            snapshot = capture.snapshot()
            self.assertEqual(snapshot["stopped"], "Media capture disk limit reached")
            self.assertEqual(snapshot["total_bytes"], 0)
            self.assertEqual(list(capture.directory.iterdir()), [])
