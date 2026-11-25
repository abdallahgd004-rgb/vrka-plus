"""Recognize Stream recordings and propagate SharePoint rate limits."""

from datetime import timezone
from email.utils import parsedate_to_datetime
import math
import sys
import time
from urllib.parse import parse_qs, urlsplit

from .scheduler import RetryDownloadLater

RETRY_MARKER = "__VRKA_SHAREPOINT_RETRY__"
_RETRY_DELAYS = (300, 600, 1200)


def sharepoint_recording(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
    except ValueError:
        return None
    recording = parse_qs(parsed.query).get("id", [""])[0]
    if (parsed.scheme == "https" and host.endswith(".sharepoint.com")
            and parsed.path.lower().endswith("/_layouts/15/stream.aspx")
            and recording.startswith("/") and recording.lower().endswith(".mp4")):
        return host
    return None


def retry_after_seconds(header):
    """Read either HTTP Retry-After form without trusting arbitrary text."""
    value = str(header or "").strip()
    try:
        if len(value) <= 10 and value.isascii() and value.isdecimal():
            return int(value)
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return max(0, math.ceil(date.timestamp() - time.time()))
    except (ValueError, TypeError, OverflowError):
        return None


def sharepoint_rate_limit(retry_count, delay):
    if delay is None:
        delay = _RETRY_DELAYS[min(retry_count, len(_RETRY_DELAYS) - 1)]
    return RetryDownloadLater(max(1, delay))


def run_ytdlp_reporting_throttling(yt_dlp, arguments):
    """Preserve the status and Retry-After that the bundled CLI omits from errors."""
    hosts = {sharepoint_recording(arg) for arg in arguments if arg.startswith("https://")}
    hosts.discard(None)
    if not hosts:
        return yt_dlp.main(arguments)

    from yt_dlp.networking.exceptions import HTTPError

    open_url = yt_dlp.YoutubeDL.urlopen

    def report_rate_limit(downloader, request):
        try:
            return open_url(downloader, request)
        except HTTPError as exc:
            response = exc.response
            if exc.status == 429 and urlsplit(response.url).hostname in hosts:
                delay = retry_after_seconds(response.headers.get("Retry-After"))
                print(f"{RETRY_MARKER}{delay if delay is not None else 'unspecified'}",
                      file=sys.stderr, flush=True)
            raise

    yt_dlp.YoutubeDL.urlopen = report_rate_limit
    try:
        return yt_dlp.main(arguments)
    finally:
        yt_dlp.YoutubeDL.urlopen = open_url
