"""Chromium browser helper for the existing protected-browser file protocol."""

from __future__ import annotations

import asyncio
import base64
import os
import queue
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from .browser_capture import MAX_OBJECTS, MAX_TOTAL_BYTES
from .media_assembly import classify
from .candidates import CandidateKind, media_kind
from .sharepoint import retry_after_seconds, sharepoint_recording

MAX_STREAMS = 32
MAX_BUFFERED_BYTES = 32 * 1024 * 1024
MEDIA_HEADERS = {"accept", "accept-language", "origin", "referer", "user-agent"}
PLAYER_OBSERVER = """
(() => {
    window.vrkaPlayback = { encrypted: false, interacted: false };
    for (const name of ['pointerdown', 'keydown'])
        addEventListener(name, e => { if (e.isTrusted) window.vrkaPlayback.interacted = true; }, true);
    addEventListener('encrypted', () => window.vrkaPlayback.encrypted = true, true);
})();
"""


class ResponseCapture:
    """Spool Chromium response bytes without reissuing the browser's requests."""

    def __init__(self, directory):
        self.directory = directory
        self.directory.mkdir(mode=0o700)
        self.objects = []
        self.redirects = {}
        self.pending = {}
        self.tasks = set()
        self.total_bytes = 0
        self.stopped = None
        self.errors = []
        self.sequence = 0
        self.buffered_bytes = 0
        self.metadata_bytes = 0
        self.drm_detected = False

    def attach(self, session):
        session.on("Network.responseReceived", lambda event: self.start(session, event))
        session.on("Network.dataReceived", lambda event: self.data(session, event))
        session.on("Network.loadingFinished", lambda event: self.finish(session, event))
        session.on("Network.loadingFailed", lambda event: self.finish(session, event, failed=True))
        session.on("Network.requestWillBeSent", self.redirect)

    def redirect(self, event):
        source = (event.get("redirectResponse") or {}).get("url", "")
        target = event["request"]["url"]
        if source and len(self.redirects) < MAX_OBJECTS and classify(source) != "other":
            self.redirects[source.split("?")[0]] = target.split("?")[0]

    def start(self, session, event):
        response = event["response"]
        url, mime, status = response["url"], response["mimeType"], response["status"]
        if self.stopped or status not in (200, 206) or len(url) > 8192 or not url.startswith(("http://", "https://")):
            return
        if classify(url, mime) == "other" and "dash+xml" not in mime and not urlsplit(url).path.endswith(".mpd"):
            return
        if self.metadata_bytes + len(url.encode("utf-8")) > 2 * 1024 * 1024:
            self.stopped = "Media capture metadata limit reached"
            return
        if len(self.objects) + len(self.pending) >= MAX_OBJECTS:
            self.stopped = "Media object limit reached"
            return
        if len(self.pending) >= MAX_STREAMS:
            self.stopped = "Concurrent media response limit reached"
            return
        request_id = event["requestId"]
        key = (session, request_id)
        if key in self.pending:
            return
        self.sequence += 1
        self.metadata_bytes += len(url.encode("utf-8"))
        name = f"obj-{self.sequence}"
        headers = {name.lower(): value for name, value in response["headers"].items()}
        length = str(headers.get("content-length", ""))
        self.pending[key] = {
            "length": int(length) if length.isdecimal() and len(length) < 12 else 0,
            "path": self.directory / name, "bytes": 0, "chunks": [],
            "queued": 0, "ready": False, "finished": False,
            "record": {"url": url, "content_type": mime, "status": status,
                       "object": name, "seq": self.sequence, "ts": time.time(),
                       "content_range": headers.get("content-range", "")},
        }
        self.schedule(self.enable_stream(key))

    def schedule(self, operation):
        task = asyncio.create_task(operation)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def enable_stream(self, key):
        try:
            session, request_id = key
            result = await session.send("Network.streamResourceContent", {"requestId": request_id})
            item = self.pending.get(key)
            if item is None:
                return
            buffered = result.get("bufferedData", "")
            if len(buffered) > MAX_BUFFERED_BYTES * 4 // 3:
                self.stopped = "Initial response buffer limit reached"
                self.discard(key)
                return
            self.write(key, buffered)
            chunks, item["chunks"] = item["chunks"], []
            self.buffered_bytes -= item["queued"]
            item["queued"] = 0
            for chunk in chunks:
                self.write(key, chunk)
            item["ready"] = True
            if item["finished"]:
                self.finish_stream(key)
        except Exception as exc:
            if len(self.errors) < 20:
                self.errors.append(f"Capture stream: {type(exc).__name__}")
            item = self.pending.get(key)
            if item:
                item["ready"] = True
                if item["finished"]:
                    self.finish_stream(key)

    def finish_stream(self, key):
        item = self.pending.get(key)
        if item is None:
            return
        if not item["bytes"] and 0 < item["length"] <= MAX_BUFFERED_BYTES:
            self.schedule(self.recover_body(key))
        else:
            self.complete(key)

    async def recover_body(self, key):
        session, request_id = key
        try:
            result = await session.send("Network.getResponseBody", {"requestId": request_id})
            body = result["body"]
            if not result["base64Encoded"]:
                body = base64.b64encode(body.encode("utf-8")).decode("ascii")
            self.write(key, body)
            self.complete(key)
        except Exception as exc:
            if len(self.errors) < 20:
                self.errors.append(f"Capture body: {type(exc).__name__}")
            self.discard(key)

    def data(self, session, event):
        key = (session, event["requestId"])
        item = self.pending.get(key)
        chunk = event.get("data")
        if item is None or not chunk:
            return
        if item["ready"]:
            self.write(key, chunk)
        else:
            if self.buffered_bytes + len(chunk) > MAX_BUFFERED_BYTES * 4 // 3:
                self.stopped = "Pending response buffer limit reached"
                self.discard(key)
                return
            item["queued"] += len(chunk)
            self.buffered_bytes += len(chunk)
            item["chunks"].append(chunk)

    def write(self, key, encoded):
        item = self.pending.get(key)
        if item is None or not encoded:
            return
        if len(encoded) > MAX_BUFFERED_BYTES * 4 // 3:
            self.stopped = "Response chunk limit reached"
            self.discard(key)
            return
        try:
            data = base64.b64decode(encoded)
            if self.total_bytes + len(data) > MAX_TOTAL_BYTES:
                self.stopped = "Media capture disk limit reached"
                self.discard(key)
                return
            with item["path"].open("ab") as stream:
                stream.write(data)
            item["bytes"] += len(data)
            self.total_bytes += len(data)
        except (OSError, ValueError) as exc:
            self.stopped = f"Could not store media: {type(exc).__name__}"
            self.discard(key)

    def finish(self, session, event, failed=False):
        key = (session, event["requestId"])
        item = self.pending.get(key)
        if item is None:
            return
        if failed:
            self.discard(key)
        elif item["ready"]:
            self.finish_stream(key)
        else:
            item["finished"] = True

    def complete(self, key):
        item = self.pending.pop(key, None)
        if item and item["bytes"]:
            record = dict(item["record"], bytes=item["bytes"])
            kind = media_kind(record["url"], record["content_type"])
            if kind in {CandidateKind.HLS, CandidateKind.DASH}:
                with item["path"].open("rb") as manifest:
                    sample = manifest.read(512 * 1024)
                self.drm_detected |= (
                    b"<ContentProtection" in sample
                    or b"METHOD=SAMPLE-AES" in sample
                )
            self.objects.append(record)

    def discard(self, key):
        item = self.pending.pop(key, None)
        if item:
            self.total_bytes -= item["bytes"]
            self.buffered_bytes -= item["queued"]
            item["path"].unlink(missing_ok=True)

    def snapshot(self):
        return {"active": self.stopped is None, "stopped": self.stopped,
                "errors": self.errors, "objects_dir": str(self.directory),
                "objects": self.objects, "redirects": self.redirects,
                "total_bytes": sum(item["bytes"] for item in self.objects)}


async def browser_session(start_url, result, profile, commands):
    import vrka_downloader as backend
    from playwright.async_api import Error, async_playwright

    protection = backend._prepare_ubol_extension_dir()
    observer = backend._prepare_media_observer()
    if not protection or not observer.get("dir"):
        raise RuntimeError("The bundled browser extensions could not be prepared")

    records = {}
    capture = ResponseCapture(profile / "media")
    sequence = 0
    popup_count = 0
    sharepoint_host = sharepoint_recording(start_url)
    attachment = None
    clicked_download = False

    async def save_attachment(download):
        nonlocal attachment
        url = urlsplit(download.url)
        if (attachment or url.scheme != "https" or url.hostname != sharepoint_host
                or urlsplit(page.url).hostname != sharepoint_host
                or not download.suggested_filename.lower().endswith(".mp4")):
            await download.cancel()
            return
        attachment = {"status": "running"}
        try:
            await download.save_as(str(profile / "stream-recording.mp4"))
        except Error:
            attachment = {"status": "failed"}
        else:
            attachment = {"status": "complete", "filename": download.suggested_filename}

    async def observe(response):
        url = response.url
        if response.status not in (200, 206) or len(url) > 8192 or not url.startswith(("http://", "https://")):
            return
        mime = response.headers.get("content-type", "")
        if media_kind(url, mime) not in {CandidateKind.DIRECT, CandidateKind.HLS, CandidateKind.DASH}:
            return
        request = response.request
        try:
            frame = request.frame
            nested = frame.parent_frame is not None
            popup = frame.page != page
        except Error:
            nested = popup = False
        headers = {key: value for key, value in request.headers.items() if key in MEDIA_HEADERS}
        previous = records.pop(url, {})
        records[url] = {
            "url": url, "content_type": mime, "status": response.status,
            "headers": headers, "nested_frame": nested, "popup_context": popup,
            "primary_player": not popup, "request_count": previous.get("request_count", 0) + 1,
            "content_length": response.headers.get("content-length"),
        }
        if len(records) > 256:
            del records[next(iter(records))]

    executable = None
    if getattr(sys, "frozen", False):
        executable = Path(sys.executable).parent.parent / (
            "Frameworks/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
        )
    else:
        local_chromium = backend.resource_path("build/macos/chromium")
        if local_chromium.is_dir():
            os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(local_chromium))
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            str(profile / "chromium"), channel="chromium", executable_path=executable, headless=False,
            chromium_sandbox=True, accept_downloads=bool(sharepoint_host),
            args=[f"--disable-extensions-except={protection},{observer['dir']}",
                  f"--load-extension={protection},{observer['dir']}"],
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            if sharepoint_host:
                page.on("download", save_attachment)
            await context.add_init_script(PLAYER_OBSERVER)
            context.on("response", observe)
            session = await context.new_cdp_session(page)
            capture.attach(session)
            await session.send("Network.enable")
            attached_frames = set()

            async def attach_iframe(frame):
                if frame.parent_frame is None or frame in attached_frames:
                    return
                try:
                    iframe_session = await context.new_cdp_session(frame)
                    capture.attach(iframe_session)
                    await iframe_session.send("Network.enable")
                except Error:
                    # In-process frames already appear on the page session.
                    return
                attached_frames.add(frame)

            page.on("framenavigated", attach_iframe)
            page.on("framedetached", lambda frame: attached_frames.discard(frame))

            async def contain_popup(popup):
                nonlocal popup_count
                if popup != page:
                    popup_count += 1
                    await popup.close()

            context.on("page", contain_popup)
            deadline = time.monotonic() + 12
            enabled_extensions = set()
            while time.monotonic() < deadline:
                for worker in context.service_workers:
                    try:
                        extension = await worker.evaluate("""async () => ({
                            name: chrome.runtime.getManifest().short_name || chrome.runtime.getManifest().name,
                            filter: !!(await chrome.declarativeNetRequest?.getEnabledRulesets())?.length
                        })""")
                    except Error:
                        continue
                    name = extension["name"].lower()
                    if name == "ubo lite" and extension["filter"]:
                        enabled_extensions.add("uBOL")
                    elif name == "hls downloader":
                        enabled_extensions.add("observer")
                if enabled_extensions == {"uBOL", "observer"}:
                    break
                await asyncio.sleep(0.2)
            if enabled_extensions != {"uBOL", "observer"}:
                raise RuntimeError("Chromium did not activate both browser extensions")

            navigation_status = None
            retry_after = None
            try:
                response = await page.goto(start_url, wait_until="commit", timeout=25_000)
                if response is not None:
                    navigation_status = response.status
                    if sharepoint_host and navigation_status == 429:
                        retry_after = retry_after_seconds(response.headers.get("retry-after"))
            except Error:
                if page.url == "about:blank":
                    raise
            while not page.is_closed():
                try:
                    command = commands.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.05)
                    continue
                if command in {"cancel", "commit"}:
                    return 0
                if command != "capture":
                    continue
                if (sharepoint_host and navigation_status != 429
                        and not clicked_download and not attachment
                        and urlsplit(page.url).hostname == sharepoint_host):
                    # The Transcript download is a menu; leave ambiguous pages
                    # to the user and accept their normal video Download action.
                    buttons = page.get_by_role("button", name="Download", exact=True)
                    buttons = buttons.or_(page.get_by_role("link", name="Download", exact=True))
                    buttons = buttons.and_(page.locator(":not([aria-haspopup])"))
                    try:
                        if await buttons.count() == 1 and await buttons.is_enabled(timeout=1500):
                            await buttons.click(timeout=1500)
                            clicked_download = True
                    except Error:
                        pass
                sequence += 1
                frames = await asyncio.gather(*(
                    frame.evaluate("""() => ({
                        drm: !!window.vrkaPlayback?.encrypted,
                        interacted: !!window.vrkaPlayback?.interacted,
                        videos: [...document.querySelectorAll('video')].slice(0, 16).map(v => ({
                            playing: !v.paused, width: v.videoWidth, height: v.videoHeight,
                            duration_seconds: Number.isFinite(v.duration) ? v.duration : 0
                        }))
                    })""") for frame in page.frames[:24]
                ), return_exceptions=True)
                states = [state for state in frames if isinstance(state, dict)]
                videos = [video for state in states for video in state["videos"]]
                playing = [video for video in videos if video["playing"]]
                best = max(playing, key=lambda video: video["width"] * video["height"], default={})
                candidates = [dict(record, **best, user_started=any(state["interacted"] for state in states))
                              for record in list(records.values())[-128:]]
                urls = [page.url] + [record["url"] for record in candidates]
                cookies = await context.cookies([url for url in urls if url.startswith(("http://", "https://"))])
                for cookie in cookies:
                    cookie["expires"] = max(0, cookie["expires"])
                backend._atomic_write_json(result, {
                    "ok": True, "capture_seq": sequence, "page_url": page.url,
                    "page_title": await page.title(), "referer": page.url,
                    "user_agent": await page.evaluate("navigator.userAgent"),
                    "cookies": cookies, "media_candidates": candidates,
                    "drm_detected": capture.drm_detected or any(state["drm"] for state in states),
                    "blocked_popup_count": popup_count, "media_capture": capture.snapshot(),
                    "stream_attachment": attachment,
                    "stream_navigation_status": navigation_status if sharepoint_host else None,
                    "stream_retry_after": retry_after,
                    "ubol_extension": {"enabled": True},
                    "observer_extension": {"enabled": True, "runtime_installed": True},
                })
            backend._atomic_write_json(result, {"ok": True, "manual_closed": True})
            return 1
        finally:
            await context.close()


def run_browser(start_url: str, result: Path) -> int:
    import vrka_downloader as backend

    profile = result.with_suffix(".profile")
    try:
        backend.validate_media_url(start_url)
        profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.umask(0o077)
        commands = queue.Queue(maxsize=16)

        def read_commands():
            for line in sys.stdin:
                commands.put(line.strip())
            commands.put("cancel")

        if sys.stdin:
            threading.Thread(target=read_commands, daemon=True).start()
        else:
            commands.put("capture")
        return asyncio.run(browser_session(start_url, result, profile, commands))
    except Exception as exc:
        message = str(exc) if type(exc) in (RuntimeError, ValueError) else type(exc).__name__
        backend._atomic_write_json(result, {"ok": False, "error": f"Protected browser: {message}"})
        return 1
