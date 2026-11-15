"""Identify playlist entries without relying on their mutable positions."""
from urllib.parse import urlsplit, urlunsplit
import re


def entry_url(entry):
    for key in ("webpage_url", "url"):
        value = entry.get(key)
        if isinstance(value, str) and len(value) <= 8192 and not any(ord(c) < 32 for c in value):
            try:
                parsed = urlsplit(value)
                if parsed.scheme in ("http", "https") and parsed.hostname:
                    return value
            except ValueError:
                pass
    extractor = str(entry.get("ie_key") or entry.get("extractor_key") or "").lower()
    video_id = str(entry.get("id") or entry.get("url") or "")
    if extractor in ("youtube", "youtubetab") and re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        return "https://www.youtube.com/watch?v=" + video_id
    return ""


def entry_identity(entry):
    video_id = entry.get("id")
    if video_id is not None and str(video_id):
        return "id:" + str(video_id)
    url = entry_url(entry)
    if url:
        parts = urlsplit(url)
        return "url:" + urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    return ""


def is_stable_youtube_url(url):
    parts = urlsplit(url)
    return (parts.hostname or "").lower() in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
