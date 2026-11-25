"""Download a validated HTTP representation using parallel byte ranges."""

import os
import re
import time
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from yt_dlp.downloader import PROTOCOL_MAP
from yt_dlp.downloader.http import HttpFD
from yt_dlp.networking import Request
from yt_dlp.networking.exceptions import HTTPError, RequestError
from yt_dlp.utils.networking import HTTPHeaderDict


CONNECTIONS = 4
MIN_FILE_SIZE = 8 * 1024 * 1024
BLOCK_SIZE = 256 * 1024


class RangeUnavailable(Exception):
    """The server could not deliver consistent ranges of one representation."""


def _validator(headers):
    etag = headers.get("ETag", "")
    if re.fullmatch(r'"[^"\r\n]*"', etag):
        return "ETag", etag

    modified = headers.get("Last-Modified", "")
    try:
        # A timestamp close to the response date can hide multiple updates
        # within one second, so use an older Last-Modified date only.
        age = parsedate_to_datetime(headers.get("Date", "")) - parsedate_to_datetime(modified)
        if age >= timedelta(minutes=1):
            return "Last-Modified", modified
    except (ValueError, TypeError, OverflowError):
        pass
    return None


class ParallelHttpFD(HttpFD):
    def real_download(self, filename, info_dict):
        headers = HTTPHeaderDict(info_dict.get("http_headers"))
        if (
            not isinstance(filename, str) or filename == "-"
            or info_dict.get("protocol") not in ("http", "https")
            or info_dict.get("request_data") is not None
            or "Range" in headers or "If-Range" in headers
            or self.params.get("test") or self.params.get("ratelimit")
            or self.params.get("throttledratelimit") or self.params.get("http_chunk_size")
            or info_dict.get("downloader_options", {}).get("http_chunk_size")
            or os.path.exists(self.temp_name(filename))
        ):
            return super().real_download(filename, info_dict)

        headers["Accept-Encoding"] = "identity"
        target = self._get_impersonate_target(info_dict)
        extensions = {"impersonate": target} if target is not None else {}

        def open_range(start, end, validator=None):
            request = Request(info_dict["url"], headers=headers, extensions=extensions.copy())
            request.headers["Range"] = f"bytes={start}-{end}"
            if validator:
                request.headers["If-Range"] = validator[1]
            try:
                return self.ydl.urlopen(request)
            except HTTPError as exc:
                exc.close()
                raise

        try:
            with open_range(0, 0) as response:
                total = self._probe(response)
                validator = _validator(response.headers)
                last_modified = response.headers.get("Last-Modified")
        except RequestError:
            total, validator = 0, None

        minimum = max(MIN_FILE_SIZE, self.params.get("min_filesize") or 0)
        maximum = self.params.get("max_filesize")
        if not validator or total < minimum or (maximum is not None and total > maximum):
            return super().real_download(filename, info_dict)

        self.report_destination(filename)
        self.ydl.to_screen(f"[download] Downloading with {CONNECTIONS} parallel HTTP connections", quiet=False)
        started = time.monotonic()
        try:
            self._download_ranges(filename, info_dict, open_range, total, validator, started)
        except (RangeUnavailable, RequestError, OSError):
            self.ydl.to_screen("[download] Parallel transfer unavailable. Retrying with one connection.", quiet=False)
            return super().real_download(filename, info_dict)

        if self.params.get("updatetime"):
            info_dict["filetime"] = self.try_utime(filename, last_modified)
        self._hook_progress({
            "status": "finished",
            "downloaded_bytes": total,
            "total_bytes": total,
            "filename": filename,
            "elapsed": time.monotonic() - started,
            "ctx_id": info_dict.get("ctx_id"),
        }, info_dict)
        return True

    @staticmethod
    def _probe(response):
        content_range = response.headers.get("Content-Range", "")
        match = re.fullmatch(r"bytes 0-0/([0-9]{1,19})", content_range, re.IGNORECASE)
        if (
            not match or response.status != 206
            or response.headers.get("Content-Encoding", "identity").lower() != "identity"
        ):
            return 0
        return int(match[1])

    def _download_ranges(self, filename, info_dict, open_range, total, validator, started):
        downloaded = [0] * CONNECTIONS
        stop = Event()
        with TemporaryDirectory(prefix=".vrka-ranges-", dir=Path(filename).parent) as staging:
            partial = Path(staging) / "media"
            with partial.open("wb") as output:
                output.truncate(total)

            def write_range(index, start, end):
                with open_range(start, end, validator) as response, partial.open("r+b") as output:
                    expected_range = f"bytes {start}-{end}/{total}"
                    if (
                        response.status != 206
                        or response.headers.get("Content-Range", "").lower() != expected_range
                        or response.headers.get("Content-Encoding", "identity").lower() != "identity"
                        or response.headers.get(validator[0]) != validator[1]
                    ):
                        raise RangeUnavailable
                    output.seek(start)
                    remaining = end - start + 1
                    while remaining and not stop.is_set():
                        block = response.read(min(remaining, BLOCK_SIZE))
                        if not block:
                            raise RangeUnavailable
                        output.write(block)
                        remaining -= len(block)
                        downloaded[index] += len(block)
                    if not stop.is_set() and response.read(1):
                        raise RangeUnavailable

            with ThreadPoolExecutor(max_workers=CONNECTIONS) as pool:
                pending = {
                    pool.submit(write_range, index, total * index // CONNECTIONS,
                                total * (index + 1) // CONNECTIONS - 1)
                    for index in range(CONNECTIONS)
                }
                try:
                    while pending:
                        finished, pending = wait(pending, timeout=0.25, return_when=FIRST_EXCEPTION)
                        for future in finished:
                            future.result()
                        elapsed = time.monotonic() - started
                        received = sum(downloaded)
                        speed = received / elapsed
                        self._hook_progress({
                            "status": "downloading",
                            "downloaded_bytes": received,
                            "total_bytes": total,
                            "tmpfilename": str(partial),
                            "filename": filename,
                            "speed": speed,
                            "eta": (total - received) / speed if speed else None,
                            "elapsed": elapsed,
                            "ctx_id": info_dict.get("ctx_id"),
                        }, info_dict)
                finally:
                    stop.set()

            if sum(downloaded) != total:
                raise RangeUnavailable
            os.replace(partial, filename)


@contextmanager
def parallel_http_downloads():
    """Enable this downloader only within the bundled standard-download helper."""
    protocols = {"http": ParallelHttpFD, "https": ParallelHttpFD}
    previous = {scheme: PROTOCOL_MAP.get(scheme) for scheme in protocols}
    PROTOCOL_MAP.update(protocols)
    try:
        yield
    finally:
        for scheme, original in previous.items():
            if original is None:
                del PROTOCOL_MAP[scheme]
            else:
                PROTOCOL_MAP[scheme] = original
