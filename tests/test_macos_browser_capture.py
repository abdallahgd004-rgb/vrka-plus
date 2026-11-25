import asyncio
import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from vrka_core.browser_fallback import BrowserFallbackError, ProtectedBrowserFallback
from vrka_core.candidates import DownloadState
from vrka_core.macos_browser import ResponseCapture
from vrka_core.scheduler import RetryDownloadLater
from vrka_core.sharepoint import retry_after_seconds, sharepoint_rate_limit, sharepoint_recording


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


class SharePointRecordingTests(unittest.TestCase):
    def test_recording_detection_is_limited_to_https_stream_mp4(self):
        path = "/personal/owner/_layouts/15/stream.aspx?id=%2FRecordings%2FLesson.MP4"
        self.assertEqual(sharepoint_recording("https://tenant-my.sharepoint.com" + path),
                         "tenant-my.sharepoint.com")
        self.assertIsNone(sharepoint_recording("https://tenant.sharepoint.com.example.org" + path))
        self.assertIsNone(sharepoint_recording("http://tenant-my.sharepoint.com" + path))
        self.assertIsNone(sharepoint_recording("https://tenant-my.sharepoint.com" + path[:-3] + "vtt"))

    def test_native_download_outlives_interaction_window(self):
        episode, context, finish = Mock(), Mock(), Mock()
        attachment = {"status": "complete", "filename": "Lesson.mp4"}
        episode.capture.side_effect = [
            {"capture_seq": 1, "stream_attachment": {"status": "running"}},
            {"capture_seq": 2, "stream_attachment": attachment},
        ]
        resume = Mock()
        fallback = ProtectedBrowserFallback(Mock(return_value=episode), resume,
                                            browser_attachment_transfer=finish,
                                            clock=Mock(side_effect=[0, 0, 0, 125, 125]),
                                            interaction_wait_seconds=120)
        with patch("vrka_core.browser_fallback.time.sleep"):
            fallback(Mock(), context)

        finish.assert_called_once_with(episode, attachment, context)
        resume.assert_not_called()
        episode.commit.assert_called_once()
        context.transition.assert_called_with(
            DownloadState.DOWNLOADER_RESUMED, message="SharePoint download completed")

    def test_failed_attachment_does_not_complete_task(self):
        episode, finish = Mock(), Mock()
        episode.capture.return_value = {"stream_attachment": {"status": "failed"}}
        fallback = ProtectedBrowserFallback(Mock(return_value=episode), Mock(),
                                            browser_attachment_transfer=finish)
        with self.assertRaisesRegex(BrowserFallbackError, "did not finish"):
            fallback(Mock(), Mock())
        finish.assert_not_called()
        episode.commit.assert_not_called()

    def test_throttled_browser_reports_429_without_waiting_for_media(self):
        episode, finish = Mock(), Mock()
        episode.capture.return_value = {"stream_navigation_status": 429, "stream_retry_after": 123}
        fallback = ProtectedBrowserFallback(Mock(return_value=episode), Mock(),
                                            browser_attachment_transfer=finish)
        with self.assertRaises(RetryDownloadLater) as error:
            fallback(Mock(retry_count=0), Mock())
        self.assertEqual(error.exception.seconds, 123)
        episode.request_capture.assert_called_once()
        finish.assert_not_called()

    def test_retry_after_accepts_seconds_or_http_date(self):
        self.assertEqual(retry_after_seconds("360"), 360)
        self.assertIsNone(retry_after_seconds("unspecified"))
        with patch("vrka_core.sharepoint.time.time", return_value=0):
            self.assertEqual(retry_after_seconds("Thu, 01 Jan 1970 00:01:05 GMT"), 65)

    def test_rate_limit_keeps_retrying_after_the_old_attempt_cap(self):
        self.assertEqual([sharepoint_rate_limit(n, None).seconds for n in range(6)],
                         [300, 600, 1200, 1200, 1200, 1200])
        self.assertEqual(sharepoint_rate_limit(25, 1800).seconds, 1800)
