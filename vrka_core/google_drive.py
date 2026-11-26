"""Public Google Drive source-file fallback for yt-dlp's video extractor."""

import re
from contextlib import contextmanager
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

from yt_dlp.extractor import get_info_extractor
from yt_dlp.extractor.googledrive import GoogleDriveIE as UpstreamGoogleDriveIE
from yt_dlp.globals import extractors
from yt_dlp.utils import ExtractorError, determine_ext, disposition_filename, mimetype2ext

_VIDEO_EXTENSIONS = frozenset({"mp4", "m4v", "mov", "mkv", "webm", "avi", "mpeg", "mpg", "3gp"})
_MAX_CONFIRMATION_BYTES = 1024 * 1024


def is_google_drive_file_url(value):
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("https", "http") or parsed.username or parsed.password:
            return False
        if host not in ("drive.google.com", "docs.google.com", "drive.usercontent.google.com"):
            return False
        return bool(re.match(r"^/file/d/[A-Za-z0-9_-]{28,}(?:/|$)", parsed.path)
                    or parsed.path in ("/open", "/uc", "/download") and re.fullmatch(
                        r"[A-Za-z0-9_-]{28,}", parse_qs(parsed.query).get("id", [""])[0]))
    except (ValueError, TypeError):
        return False


def _google_download_url(value):
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower()
        return parsed.scheme == "https" and not parsed.username and not parsed.password and (
            host == "drive.google.com" or host == "drive.usercontent.google.com"
            or host == "googleusercontent.com" or host.endswith(".googleusercontent.com"))
    except ValueError:
        return False


class _ConfirmationForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = ""
        self.inputs = []
        self._in_form = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and attrs.get("id") == "download-form" and not self.action:
            self.action = attrs.get("action", "")
            self._in_form = True
        elif tag == "input" and self._in_form and attrs.get("name"):
            self.inputs.append((attrs["name"], attrs.get("value", "")))

    def handle_endtag(self, tag):
        if tag == "form":
            self._in_form = False


def confirmation_url(page, base_url, video_id):
    form = _ConfirmationForm()
    form.feed(page)
    if not form.action:
        return None
    action = urljoin(base_url, form.action)
    if not _google_download_url(action):
        return None
    parsed = urlsplit(action)
    params = parse_qs(parsed.query)
    for name, value in form.inputs:
        params[name] = [value]
    if params.get("id", [video_id])[0] != video_id:
        return None
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(params, doseq=True), ""))


class GoogleDriveIE(UpstreamGoogleDriveIE):
    def _real_extract(self, url):
        try:
            return super()._real_extract(url)
        except ExtractorError as original:
            if not is_google_drive_file_url(url):
                raise
            self.to_screen("Checking whether the original Google Drive video is available")
            info = self._extract_source_file(url)
            if info is not None:
                return info
            if "403" in str(original) or "401" in str(original):
                raise ExtractorError(
                    "Google Drive video could not be accessed. Check that the file is shared with this account or anyone with the link, and that downloading is allowed.",
                    expected=True) from original
            raise

    def _extract_source_file(self, url):
        video_id = self._match_id(url)
        query = {"id": video_id, "export": "download", "confirm": "t"}
        resource_key = parse_qs(urlsplit(url).query).get("resourcekey", [""])[0]
        if resource_key and re.fullmatch(r"[A-Za-z0-9_-]+", resource_key):
            query["resourcekey"] = resource_key
        source = "https://drive.usercontent.google.com/download?" + urlencode(query)
        for attempt in range(2):
            response = self._request_webpage(source, video_id, note="Checking original file", fatal=False)
            if not response:
                return None
            try:
                if not _google_download_url(response.url):
                    return None
                content_type = (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                filename = disposition_filename(response.headers) or ""
                extension = (determine_ext(filename, "") or mimetype2ext(content_type) or "").lower()
                if response.headers.get("Content-Disposition") and (
                    content_type.startswith("video/") or content_type == "application/octet-stream" and extension in _VIDEO_EXTENSIONS
                ):
                    return {"id": video_id, "title": filename or video_id,
                            "formats": [{"url": response.url, "format_id": "source", "ext": extension if extension in _VIDEO_EXTENSIONS else "mp4"}]}
                if attempt or content_type not in ("text/html", "application/xhtml+xml"):
                    return None
                body = response.read(_MAX_CONFIRMATION_BYTES + 1)
                if len(body) > _MAX_CONFIRMATION_BYTES:
                    return None
                source = confirmation_url(body.decode("utf-8", errors="replace"), response.url, video_id)
                if not source:
                    return None
            finally:
                response.close()
        return None


@contextmanager
def google_drive_source_fallback():
    previous = get_info_extractor("GoogleDrive")
    extractors.value["GoogleDriveIE"] = GoogleDriveIE
    try:
        yield
    finally:
        extractors.value["GoogleDriveIE"] = previous
