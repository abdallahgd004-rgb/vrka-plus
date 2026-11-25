"""Resolve video renditions exposed by Reddit's public embed for a post."""

import json
import re
from contextlib import contextmanager
from html.parser import HTMLParser
from urllib.parse import urlsplit

from yt_dlp.cookies import YoutubeDLCookieJar
from yt_dlp.extractor import get_info_extractor
from yt_dlp.extractor.reddit import RedditIE as UpstreamRedditIE
from yt_dlp.globals import extractors
from yt_dlp.networking import Request
from yt_dlp.networking.exceptions import HTTPError, RequestError
from yt_dlp.utils import ExtractorError, float_or_none, int_or_none


_REDDIT_URL = re.compile(r"https?://(?:(?:[\w-]+\.)?reddit(?:media)?\.com|(?:v\.)?redd\.it)/", re.I)
_POST_PATH = re.compile(r"/(?:r|user|u)/[\w.-]+/comments/(?P<id>[a-z0-9]+)(?=/|$)", re.I)
_MAX_EMBED_BYTES = 2 * 1024 * 1024
_EMBED_HOST = "embed.reddit.com"
_MEDIA_HOST = "packaged-media.redd.it"


def is_reddit_url(value):
    return bool(_REDDIT_URL.match(value))


def _public_url(value, host):
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    return parsed.scheme == "https" and parsed.netloc == host


class _PostEmbed(HTMLParser):
    def __init__(self, post_id):
        super().__init__()
        self.post_id = f"t3_{post_id.lower()}"
        self._in_heading = False
        self.title_text = []
        self.media = {}

    def handle_starttag(self, tag, attrs):
        if tag == "h1" and not self.title_text:
            self._in_heading = True
        if tag != "shreddit-player" or self.media:
            return
        attrs = dict(attrs)
        if attrs.get("post-id") != self.post_id or not attrs.get("packaged-media-json"):
            return
        try:
            data = json.loads(attrs["packaged-media-json"])
        except ValueError:
            return
        mp4s = data.get("playbackMp4s") if isinstance(data, dict) else None
        if isinstance(mp4s, dict):
            self.media = mp4s

    def handle_data(self, data):
        if self._in_heading:
            self.title_text.append(data)

    def handle_endtag(self, tag):
        if tag == "h1":
            self._in_heading = False


def parse_public_embed(html, post_id):
    embed = _PostEmbed(post_id)
    embed.feed(html)
    formats = []
    renditions = embed.media.get("permutations")
    if not isinstance(renditions, list):
        return None
    for item in renditions:
        source = item.get("source") if isinstance(item, dict) else None
        if not isinstance(source, dict):
            continue
        url = source.get("url")
        if not _public_url(url, _MEDIA_HOST) or not urlsplit(url).path.lower().endswith(".mp4"):
            continue
        dimensions = source.get("dimensions")
        if not isinstance(dimensions, dict):
            dimensions = {}
        height = int_or_none(dimensions.get("height"))
        formats.append({
            "url": url,
            "format_id": f"embed-{height or 'mp4'}-{len(formats) + 1}",
            "ext": "mp4",
            "width": int_or_none(dimensions.get("width")),
            "height": height,
            "vcodec": {"H264": "avc1", "AV1": "av01", "VP9": "vp9"}.get(str(source.get("videoCodec"))),
            "tbr": float_or_none(source.get("bitrateBps"), scale=1000),
        })
    if not formats:
        return None
    return {
        "id": post_id,
        "title": " ".join("".join(embed.title_text).split()) or f"Reddit video {post_id}",
        "duration": float_or_none(embed.media.get("duration")),
        "formats": formats,
    }


class RedditIE(UpstreamRedditIE):
    """Keep the regular extractor and fall back to public embeds for guests."""

    def _real_extract(self, url):
        try:
            return super()._real_extract(url)
        except ExtractorError as exc:
            if (
                not exc.expected or not exc.msg.startswith("Account authentication is required")
                or self._is_logged_in or not is_reddit_url(url)
            ):
                raise
            info = self._extract_public_embed(url)
            if info is None:
                raise
            return info

    def _extract_public_embed(self, url):
        match = _POST_PATH.match(urlsplit(url).path)
        if not match:
            return None
        post_id = match["id"]
        embed_url = f"https://{_EMBED_HOST}{match[0]}/"
        request = Request(embed_url, headers={"Accept": "text/html,application/xhtml+xml"},
                          extensions={"cookiejar": YoutubeDLCookieJar()})
        self.to_screen(f"{post_id}: Checking Reddit's public video embed")
        try:
            with self._downloader.urlopen(request) as response:
                if not _public_url(response.url, _EMBED_HOST):
                    return None
                raw = response.read(_MAX_EMBED_BYTES + 1)
        except HTTPError as exc:
            exc.close()
            return None
        except RequestError:
            return None
        if len(raw) <= _MAX_EMBED_BYTES:
            return parse_public_embed(raw.decode("utf-8", errors="replace"), post_id)
        return None


@contextmanager
def public_reddit_embeds():
    previous = get_info_extractor("Reddit")
    extractors.value["RedditIE"] = RedditIE
    try:
        yield
    finally:
        extractors.value["RedditIE"] = previous
