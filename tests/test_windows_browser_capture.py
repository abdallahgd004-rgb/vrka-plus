import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from vrka_core.browser_capture import MediaBodyCapture
from vrka_core.media_assembly import assemble_direct_capture


class WindowsBrowserCaptureTests(unittest.TestCase):
    def test_webview2_queues_dash_manifest_and_preserves_direct_range(self):
        with tempfile.TemporaryDirectory() as temp:
            capture = MediaBodyCapture(None, Path(temp))
            operation = object()
            fixtures = [
                ("https://example.com/manifest.mpd", 200, "application/dash+xml", ""),
                ("https://example.com/media.mp4", 206, "video/mp4", "bytes 4-7/8"),
            ]

            request = SimpleNamespace(Headers=[])
            for url, status, content_type, content_range in fixtures:
                request.Uri = url
                response = SimpleNamespace(
                    StatusCode=status,
                    Headers=[
                        SimpleNamespace(Key="content-type", Value=content_type),
                        SimpleNamespace(Key="Content-Range", Value=content_range),
                    ],
                    GetContentAsync=lambda: operation,
                )
                capture._on_response(None, SimpleNamespace(Request=request, Response=response))
                record = capture._work.get_nowait()
                self.assertEqual(record[:5], (url, status, content_type, content_range, operation))

    def test_direct_capture_assembles_only_complete_ranges(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            url = "https://example.com/video.mp4"
            (directory / "tail").write_bytes(b"efgh")
            (directory / "head").write_bytes(b"abcd")
            records = [
                {"url": url, "object": "tail", "status": 206, "bytes": 4, "content_range": "bytes 4-7/8"},
                {"url": url, "object": "head", "status": 206, "bytes": 4, "content_range": "bytes 0-3/8"},
            ]
            output = directory / "video"
            self.assertFalse(assemble_direct_capture(records[:1], directory, output, url)["assembled"])
            self.assertFalse(output.exists())
            self.assertTrue(assemble_direct_capture(records, directory, output, url)["assembled"])
            self.assertEqual(output.read_bytes(), b"abcdefgh")
