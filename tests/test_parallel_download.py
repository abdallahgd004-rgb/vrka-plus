import io
import re
import tempfile
import unittest
from pathlib import Path
from threading import Barrier, Lock
from unittest.mock import patch

from yt_dlp import YoutubeDL
from yt_dlp.networking import Response

from vrka_core import parallel_download
from vrka_core.parallel_download import CONNECTIONS, ParallelHttpFD


class RangeOrigin:
    """Serve an in-memory representation through yt-dlp's request interface."""

    def __init__(self, data, behavior):
        self.data = data
        self.behavior = behavior
        self.ranges = []
        self.full_requests = 0
        self.lock = Lock()
        self.barrier = Barrier(CONNECTIONS, timeout=3)

    def __call__(self, request):
        range_header = request.headers.get("Range")
        if range_header is None or self.behavior == "ignore":
            with self.lock:
                self.full_requests += 1
            return Response(io.BytesIO(self.data), request.url,
                            {"Content-Length": str(len(self.data))})

        start, end = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", range_header).groups())
        body = self.data[start:end + 1]
        headers = {"Content-Range": f"bytes {start}-{end}/{len(self.data)}",
                   "ETag": '"version-1"'}
        if end:
            with self.lock:
                self.ranges.append((start, end, request.headers.get("If-Range")))
            self.barrier.wait()
            if start and self.behavior == "changed":
                headers["ETag"] = '"version-2"'
            elif start and self.behavior == "short":
                body = body[:-1]

        return Response(io.BytesIO(body), request.url, headers, status=206)


class ParallelDownloadTests(unittest.TestCase):
    DATA = bytes(range(251)) * 401

    def download(self, behavior, **params):
        origin = RangeOrigin(self.DATA, behavior)
        with tempfile.TemporaryDirectory() as folder, YoutubeDL({"quiet": True, "noprogress": True, **params}) as ydl:
            filename = Path(folder) / "media.mp4"
            with patch.object(ydl, "urlopen", side_effect=origin), patch.object(
                parallel_download, "MIN_FILE_SIZE", len(self.DATA)
            ):
                downloader = ParallelHttpFD(ydl, ydl.params)
                self.assertTrue(downloader.real_download(str(filename), {
                    "url": "https://example.test/media.mp4",
                    "protocol": "https",
                }))
            self.assertEqual(filename.read_bytes(), self.DATA)
            self.assertEqual(list(Path(folder).iterdir()), [filename])
        return origin

    def test_downloads_non_overlapping_ranges_concurrently_and_reassembles_bytes(self):
        origin = self.download("supported")
        self.assertEqual(origin.full_requests, 0)
        self.assertEqual(sorted(origin.ranges), [
            (len(self.DATA) * index // CONNECTIONS,
             len(self.DATA) * (index + 1) // CONNECTIONS - 1,
             '"version-1"')
            for index in range(CONNECTIONS)
        ])

    def test_restarts_with_native_http_when_ranges_are_unusable(self):
        for behavior in ("ignore", "changed", "short"):
            with self.subTest(behavior=behavior):
                origin = self.download(behavior)
                self.assertEqual(origin.full_requests, 2 if behavior == "ignore" else 1)

    def test_rate_limit_keeps_the_native_http_path(self):
        origin = self.download("supported", ratelimit=len(self.DATA) * 100)
        self.assertEqual(origin.full_requests, 1)
        self.assertEqual(origin.ranges, [])
