"""Download submission presentation adapter for VRKA 4.5.

The single QML-facing entry point into the download workflow.
Validates input media URLs, custom HTTP headers, destination directory,
and video/audio quality options before submitting to the durable TaskScheduler.
"""

from __future__ import annotations

import json
import re
import os
import subprocess
import threading
import uuid
from urllib.parse import urlsplit

from PySide6.QtCore import Property, QObject, Qt, QUrl, Signal, Slot

import vrka_downloader as app
from vrka_core.header_security import parse_custom_headers, validate_header_value
from vrka_core.quality_ranker import build_ytdlp_format_spec
from vrka_core.ownership import terminate_process_tree
from vrka_core.playlist_identity import entry_url as _playlist_entry_url, entry_identity

def _playlist_thumbnail(entry):
    """Choose an HTTP(S) thumbnail without allowing local-file URLs into QML."""
    candidates = [entry.get("thumbnail")]
    thumbnails = entry.get("thumbnails")
    if isinstance(thumbnails, list):
        candidates.extend(item.get("url") for item in reversed(thumbnails) if isinstance(item, dict))
    for candidate in candidates:
        if isinstance(candidate, str) and len(candidate) <= 4096:
            try:
                parsed = urlsplit(candidate)
                if parsed.scheme.lower() in ("http", "https") and parsed.hostname:
                    return candidate
            except ValueError:
                pass
    return ""


def _normalized_cookie_mode(value):
    return app.COOKIE_MODE_MAP.get(value, value if value in ("none", "browser", "file", "session") else "none")


DOWNLOAD_OPTION_DEFAULTS = {
    "quality": "Best Available",
    "video_format": "",
    "quicktime_compatible": app.IS_MACOS,
    "fps60": True,
    "video_only": False,
    "audio_format": "MP3",
    "mp3_bitrate": "320 kbps",
    "impersonation": "Automatic",
    "download_subs": False,
    "sub_langs": app.DEFAULT_SUBTITLE_LANGUAGE_PATTERN,
    "embed_subs": False,
    "auto_captions": False,
    "is_playlist": False,
    "playlist_start": "",
    "playlist_end": "",
    "playlist_items": [],
    "trim_enabled": False,
    "start_time": "",
    "end_time": "",
    "referer": "",
    "origin": "",
    "custom_headers": {},
    "cookie_mode": "none",
    "cookie_browser": "Chrome",
    "cookie_profile": "",
    "cookie_file": "",
    "session_cookie_file": "",
    "session_media_candidates": [],
    "session_drm_detected": False,
    "session_user_agent": "",
    "session_referer": "",
    "session_origin": "",
    "session_page_title": "",
    "embed_thumbnail": False,
    "embed_metadata": False,
    "sponsorblock": False,
    "sponsorblock_categories": "",
    "proxy": "",
    "rate_limit": "",
    "force_ipv4": False,
    "restrict_filenames": False,
    "output_template": app.DEFAULT_OUTPUT_TEMPLATE,
    "use_archive": False,
    "format_sort": "",
    "allow_remote_components": False,
    "use_custom_command": False,
    "browser_fallback_enabled": True,
    "custom_command": "",
}

_DOWNLOAD_PAGE_MODES = ("video", "audio")


class DownloadController(QObject):
    submissionAccepted = Signal(str, str)  # task_id, url
    submissionFailed = Signal(str, str)  # short title, user-facing message
    outputFolderChanged = Signal()
    prefillRequested = Signal(str)  # url from history "Again" action
    playlistLoaded = Signal(str, str, list)
    playlistLoadFailed = Signal(str)
    playlistLoadingChanged = Signal()
    _playlistFinished = Signal(object)

    def __init__(self, engine_host, settings_state=None, parent=None):
        super().__init__(parent)
        self._engine = engine_host
        self._settings = settings_state
        self._playlist_loading = False
        self._playlist_url = ""
        self._playlist_indices = set()
        self._playlist_titles = {}
        self._playlist_urls = {}
        self._playlist_identities = {}
        self._playlist_name = ""
        self._playlist_lock = threading.Lock()
        self._playlist_process = None
        self._playlist_shutting_down = False
        self._playlistFinished.connect(self._finish_playlist, Qt.ConnectionType.QueuedConnection)

    def shutdown(self):
        with self._playlist_lock:
            self._playlist_shutting_down = True
            process = self._playlist_process
        if process is not None:
            terminate_process_tree(process)

    @Property(bool, notify=playlistLoadingChanged)
    def playlistLoading(self):
        return self._playlist_loading

    @Slot(str, "QVariantMap")
    def loadPlaylist(self, url, options):
        if self._playlist_loading:
            return
        try:
            clean_url = app.validate_media_url(url)
            options = dict(options or {})
            headers, errors = parse_custom_headers(options.get("custom_headers", ""))
            if errors:
                raise ValueError(errors[0])
            for key in ("referer", "origin"):
                if options.get(key) and not validate_header_value(str(options[key])):
                    raise ValueError(f"Invalid {key} header.")
        except ValueError as exc:
            self.playlistLoadFailed.emit(str(exc))
            return

        if self._settings is not None and bool(getattr(self._settings, "useCustomCommand", False)):
            self.playlistLoadFailed.emit("Turn off the custom command before choosing playlist videos.")
            return
        defaults = dict(self._settings.download_defaults()) if self._settings is not None else {}
        defaults.update({key: options[key] for key in ("proxy", "referer", "origin", "force_ipv4") if options.get(key)})
        defaults["custom_headers"] = headers
        command = list(app.resolve_ytdlp_backend().command) + [
            "--ignore-config", "--flat-playlist", "--dump-single-json",
            "--skip-download", "--yes-playlist", "--playlist-end", "501",
        ]
        cookie_mode = _normalized_cookie_mode(defaults.get("cookie_mode", "none"))
        if cookie_mode == "browser" and defaults.get("cookie_browser"):
            browser = str(defaults["cookie_browser"]).lower()
            if defaults.get("cookie_profile"):
                browser += ":" + str(defaults["cookie_profile"])
            command += ["--cookies-from-browser", browser]
        elif cookie_mode in ("file", "session"):
            cookie_file = defaults.get("cookie_file" if cookie_mode == "file" else "session_cookie_file")
            if cookie_file:
                command += ["--cookies", str(cookie_file)]
        app._append_request_context_arguments(command, defaults)
        if defaults.get("proxy"):
            command += ["--proxy", str(defaults["proxy"])]
        if defaults.get("force_ipv4"):
            command.append("--force-ipv4")
        command += ["--", clean_url]

        self._playlist_loading = True
        self._playlist_url = ""
        self._playlist_indices = set()
        self.playlistLoadingChanged.emit()

        def worker():
            try:
                with self._playlist_lock:
                    if self._playlist_shutting_down:
                        return
                    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                               text=True, encoding="utf-8", errors="replace",
                                               start_new_session=(os.name != "nt"),
                                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    self._playlist_process = process
                try:
                    stdout, _ = process.communicate(timeout=90)
                except subprocess.TimeoutExpired:
                    terminate_process_tree(process)
                    process.communicate()
                    raise
                finally:
                    with self._playlist_lock:
                        self._playlist_process = None
                if process.returncode:
                    raise ValueError("Could not load the playlist. Check the link and your connection or sign-in settings.")
                if len(stdout) > 12_000_000:
                    raise ValueError("This playlist is too large to display.")
                data = json.loads(stdout)
                if not isinstance(data, dict):
                    raise ValueError("The playlist response was invalid.")
                if data.get("_type") not in ("playlist", "multi_video"):
                    raise ValueError("This link did not return a playlist.")
                entries = data.get("entries") or []
                if len(entries) > 500:
                    raise ValueError("This playlist has more than 500 items. Please use a smaller playlist.")
                rows = []
                for position, entry in enumerate(entries, 1):
                    if not isinstance(entry, dict):
                        continue
                    index = entry.get("playlist_index") or position
                    if isinstance(index, int) and 0 < index <= 1_000_000 and (entry.get("id") or entry.get("url")):
                        title = entry.get("title") or entry.get("id") or f"Video {index}"
                        rows.append({"index": index, "title": str(title)[:300],
                                     "thumbnail": _playlist_thumbnail(entry), "url": _playlist_entry_url(entry), "identity": entry_identity(entry)})
                if not rows:
                    raise ValueError("No available videos were found in this playlist.")
                if len({row["index"] for row in rows}) != len(rows):
                    raise ValueError("Could not identify unique playlist positions.")
                self._emit_playlist_result((clean_url, str(data.get("title") or "Playlist")[:300], rows, ""))
            except subprocess.TimeoutExpired:
                self._emit_playlist_result((clean_url, "", [], "Loading the playlist timed out."))
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                self._emit_playlist_result((clean_url, "", [], str(exc)))

        threading.Thread(target=worker, daemon=True, name="vrka-playlist-preview").start()

    def _emit_playlist_result(self, result):
        with self._playlist_lock:
            if not self._playlist_shutting_down:
                self._playlistFinished.emit(result)

    @Slot(object)
    def _finish_playlist(self, result):
        url, title, rows, error = result
        self._playlist_loading = False
        self.playlistLoadingChanged.emit()
        if error:
            self.playlistLoadFailed.emit(error)
            return
        self._playlist_url = url
        self._playlist_indices = {row["index"] for row in rows}
        self._playlist_name = title
        self._playlist_identities = {row["index"]: row.get("identity", "") for row in rows}
        self._playlist_titles = {row["index"]: row["title"] for row in rows}
        self._playlist_urls = {row["index"]: row.get("url", "") for row in rows}
        self.playlistLoaded.emit(url, title, rows)

    @Property(str, notify=outputFolderChanged)
    def outputFolder(self) -> str:
        return self._engine.output_folder

    @outputFolder.setter
    def outputFolder(self, value: str) -> None:
        cleaned = str(value or "").strip()
        if not cleaned or cleaned == self._engine.output_folder:
            return
        self._engine.output_folder = cleaned
        self.outputFolderChanged.emit()

    @Slot(str, "QVariantMap", result=bool)
    def submitDownload(self, url: str, options) -> bool:
        """Validate and submit one download through the existing backend path."""
        use_custom = False
        custom_cmd = ""
        if self._settings is not None and bool(getattr(self._settings, "useCustomCommand", False)):
            custom_cmd = str(getattr(self._settings, "customCommand", "") or "").strip()
            if custom_cmd:
                import shlex
                try:
                    app.validate_custom_ytdlp_arguments(shlex.split(custom_cmd))
                except ValueError as exc:
                    self.submissionFailed.emit("Custom Command Is Not Allowed", str(exc))
                    return False
                use_custom = True
                mode = "custom"
            else:
                self.submissionFailed.emit(
                    "Custom Command Is Empty",
                    "Either enter yt-dlp arguments in the custom command box or turn off the custom-command checkbox.",
                )
                return False

        try:
            clean_url = app.validate_media_url(url)
            options = dict(options or {})
            if use_custom and options.get("video_only") is True:
                raise ValueError("Turn off the custom command to use Video Only.")
            if not use_custom:
                mode = str(options.get("mode", "video"))
                if mode not in _DOWNLOAD_PAGE_MODES:
                    raise ValueError("Choose video or audio mode.")
        except ValueError as exc:
            self.submissionFailed.emit("Check Download Settings", str(exc))
            return False

        # Validate Custom Headers & Network Security
        referer = str(options.get("referer", "")).strip()
        origin = str(options.get("origin", "")).strip()
        raw_headers = options.get("custom_headers", "")

        if referer and not validate_header_value(referer):
            self.submissionFailed.emit("Invalid Referer", "Referer header contains CRLF injection or invalid characters.")
            return False

        if origin and not validate_header_value(origin):
            self.submissionFailed.emit("Invalid Origin", "Origin header contains CRLF injection or invalid characters.")
            return False

        parsed_headers, header_errors = parse_custom_headers(raw_headers)
        if header_errors:
            self.submissionFailed.emit("Invalid Custom Header", header_errors[0])
            return False

        # Effective defaults
        if self._settings is not None:
            base = dict(DOWNLOAD_OPTION_DEFAULTS)
            base.update(self._settings.download_defaults())
        else:
            base = dict(DOWNLOAD_OPTION_DEFAULTS)
        merged = dict(base)
        for key, value in dict(options).items():
            if key in merged or key == "mode":
                merged[str(key)] = value
        merged.pop("mode", None)
        merged["video_only"] = mode == "video" and merged.get("video_only") is True
        merged["cookie_mode"] = _normalized_cookie_mode(merged.get("cookie_mode", "none"))

        if options.get("playlist_items") is not None and use_custom:
            self.submissionFailed.emit("Check Playlist Settings", "Turn off the custom command before choosing playlist videos.")
            return False
        if merged.get("is_playlist") and not use_custom:
            try:
                selected = merged.get("playlist_items")
                if "playlist_items" in options and not selected:
                    raise ValueError("Choose at least one playlist video.")
                if selected:
                    if clean_url != self._playlist_url or not isinstance(selected, (list, tuple)):
                        raise ValueError("Load the playlist again before choosing videos.")
                    if any(isinstance(item, bool) or not isinstance(item, int) or item not in self._playlist_indices for item in selected):
                        raise ValueError("The playlist selection is invalid. Load it again.")
                    merged["playlist_items"] = sorted(set(selected))
                    merged["playlist_start"] = ""
                    merged["playlist_end"] = ""
                start_text = str(merged.get("playlist_start") or "").strip()
                end_text = str(merged.get("playlist_end") or "").strip()
                if start_text and (not start_text.isascii() or not start_text.isdecimal() or int(start_text) < 1):
                    raise ValueError("Playlist start must be a positive whole number.")
                if end_text.lower() not in ("", "last", "0"):
                    if not end_text.isascii() or not end_text.isdecimal() or int(end_text) < 1:
                        raise ValueError("Playlist end must be a positive whole number or last.")
                    if int(end_text) < int(start_text or "1"):
                        raise ValueError("Playlist end must be at or after the start.")
                if merged.get("trim_enabled"):
                    raise ValueError("Turn off trimming to download a playlist.")
                merged["playlist_start"] = int(start_text or "1")
                merged["playlist_end"] = "" if end_text.lower() in ("", "last", "0") else int(end_text)
            except ValueError as exc:
                self.submissionFailed.emit("Check Playlist Settings", str(exc))
                return False

        clips = []
        if "clip_ranges" in options:
            try:
                if use_custom or merged.get("is_playlist") or merged.get("playlist_items"):
                    raise ValueError("Use a single video link with the custom command turned off.")
                ranges = options["clip_ranges"]
                if not isinstance(ranges, (list, tuple)) or not ranges:
                    raise ValueError("Add at least one clip.")
                seen = set()
                for number, row in enumerate(ranges, 1):
                    try:
                        start = app.parse_clip_time(row["start"])
                        end = app.parse_clip_time(row["end"])
                        if end <= start:
                            raise ValueError("The end time must be after the start time.")
                        if (start, end) in seen:
                            raise ValueError("This time range is already in the list.")
                        seen.add((start, end))
                        clips.append((start, end))
                    except (TypeError, KeyError, ValueError) as exc:
                        raise ValueError(f"Clip {number}: {exc}") from exc
            except ValueError as exc:
                self.submissionFailed.emit("Check Clip Times", str(exc))
                return False

        # Output Folder handling
        dest_override = str(options.get("output_folder", "")).strip()
        if dest_override and os.path.exists(dest_override):
            merged["output_folder"] = dest_override
        else:
            merged["output_folder"] = self._engine.output_folder

        # Apply validated network headers
        if referer:
            merged["referer"] = referer
        if origin:
            merged["origin"] = origin
        if parsed_headers:
            merged["custom_headers"] = parsed_headers

        # Apply video/audio quality format specifications
        if not use_custom:
            if merged.get("video_format") not in ("", "mp4", "mkv"):
                self.submissionFailed.emit("Check Download Settings", "Choose MP4 or MKV video format.")
                return False
            q_label = str(merged.get("quality", "Best Available"))
            p_fps60 = bool(merged.get("fps60", True))
            f_spec, s_crit = build_ytdlp_format_spec(mode, q_label, p_fps60)
            merged["format_selector"] = f_spec
            if not merged.get("format_sort"):
                merged["format_sort"] = s_crit

        if use_custom:
            merged["use_custom_command"] = True
            merged["custom_command"] = custom_cmd
            merged["browser_fallback_enabled"] = False
        else:
            merged["use_custom_command"] = False
            merged["custom_command"] = ""

        try:
            app.validate_output_template(merged.get("output_template", ""))
        except ValueError as exc:
            self.submissionFailed.emit("Check Download Settings", str(exc))
            return False

        selections = merged.get("playlist_items") or []
        individual = bool(options.get("individual_playlist_tasks")) and bool(selections)
        groups = [[index] for index in selections] if individual else [None]
        if individual and any(not self._playlist_urls.get(index) or not self._playlist_identities.get(index) for index in selections):
            self.submissionFailed.emit("Playlist Video Unavailable", "A selected video has no stable link. Deselect it or try another playlist.")
            return False
        submitted = []
        jobs = [(None, clip) for clip in clips] if clips else [(group, None) for group in groups]
        for group, clip in jobs:
            task_options = dict(merged)
            title = ""
            if clip is not None:
                task_options["clip_range"] = list(clip)
                start_label, end_label = map(app.clip_time_label, clip)
                title = f"Clip {start_label} – {end_label}"
                task_options["clip_title"] = title
            if group:
                task_options["playlist_items"] = []
                task_options["is_playlist"] = False
                task_options["playlist_individual"] = True
                quality = app.QUALITY_MAP.get(task_options.get("quality"))
                task_options["playlist_archive_scope"] = ("video_" + str(task_options.get("video_format") or "mp4") + "_" + str(quality or "best") if mode == "video" else "audio_" + str(task_options.get("audio_format") or "mp3").lower())
                task_options["playlist_source_url"] = clean_url
                task_options["playlist_entry_identity"] = self._playlist_identities[group[0]]
                task_options["playlist_index_snapshot"] = group[0]
                task_options["playlist_title_snapshot"] = self._playlist_name
                title = self._playlist_titles.get(group[0], f"Video {group[0]}")
                task_options["playlist_item_title"] = title
            task = app.DownloadTask(
                id=str(uuid.uuid4()), url=self._playlist_urls[group[0]] if group else clean_url,
                mode=mode, options=task_options, title=title,
            )
            try:
                self._engine.submit(task)
            except (RuntimeError, ValueError) as exc:
                message = str(exc)
                if submitted:
                    item = "clips" if clips else "videos"
                    message = f"{len(submitted)} {item} were queued. {exc}"
                self.submissionFailed.emit("Queue Unavailable", message)
                return False
            submitted.append(task)
            self._engine.ui_queue.put(("log", f"Added to queue: {title or clean_url}"))
            if not clips:
                self.submissionAccepted.emit(str(task.id), clean_url)
        if clips:
            self.submissionAccepted.emit(str(submitted[0].id), clean_url)
        if use_custom and self._settings is not None:
            try:
                self._settings.useCustomCommand = False
            except Exception:
                pass
        return True

    @Slot(QUrl, result=str)
    def localPath(self, url):
        return url.toLocalFile()

    @Slot(str)
    def redownloadFromHistory(self, url: str) -> None:
        self.prefillRequested.emit(str(url))

    @Slot(result=str)
    def getClipboardText(self) -> str:
        from PySide6.QtGui import QGuiApplication
        cb = QGuiApplication.clipboard()
        if cb is not None:
            text = cb.text()
            return str(text or "").strip()
        return ""

    @Slot()
    def clearCompleted(self) -> None:
        if hasattr(self._engine, "_queue_controller") and self._engine._queue_controller:
            self._engine._queue_controller.clearCompleted()
