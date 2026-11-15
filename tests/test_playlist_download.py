import json
import os
import time
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication
import vrka_downloader as backend
from vrka_qml.download_controller import DownloadController, _playlist_entry_url, _normalized_cookie_mode


class PlaylistDownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        class Engine:
            output_folder = tempfile.gettempdir()
            ui_queue = queue.Queue()
            tasks = []
            def submit(self, task):
                self.tasks.append(task)
        self.engine = Engine()
        self.engine.tasks = []
        self.controller = DownloadController(self.engine)
        self.failures = []
        self.controller.submissionFailed.connect(lambda title, message: self.failures.append(message))

    def test_playlist_without_end_uses_all_items(self):
        self.assertTrue(self.controller.submitDownload("https://example.com/list", {
            "is_playlist": True, "playlist_start": "1", "playlist_end": "last"
        }))
        with patch.object(backend, "get_bundled_ffmpeg_dir", return_value=None), \
             patch.object(backend, "ensure_ffmpeg_runtime", side_effect=RuntimeError):
            args = backend._standard_ytdlp_arguments(self.engine.tasks[0], tempfile.gettempdir())
        self.assertIn("--yes-playlist", args)
        self.assertNotIn("--no-playlist", args)
        self.assertNotIn("--playlist-end", args)

    def test_playlist_range_is_validated(self):
        for start, end in [("0", "4"), ("3", "2"), ("abc", "5"), ("1", "xyz")]:
            self.assertFalse(self.controller.submitDownload("https://example.com/list", {
                "is_playlist": True, "playlist_start": start, "playlist_end": end
            }))
        self.assertFalse(self.engine.tasks)

    def test_selected_indices_are_validated_and_passed_to_ytdlp(self):
        self.controller._playlist_url = "https://example.com/list"
        self.controller._playlist_indices = {1, 2, 3}
        self.assertTrue(self.controller.submitDownload("https://example.com/list", {
            "is_playlist": True, "playlist_items": [3, 1]
        }))
        with patch.object(backend, "get_bundled_ffmpeg_dir", return_value=None), \
             patch.object(backend, "ensure_ffmpeg_runtime", side_effect=RuntimeError):
            args = backend._standard_ytdlp_arguments(self.engine.tasks[0], tempfile.gettempdir())
        self.assertEqual(args[args.index("--playlist-items") + 1], "1,3")
        self.assertNotIn("--playlist-start", args)
        self.assertNotIn("--playlist-end", args)

    def test_empty_invalid_and_stale_selection_are_rejected(self):
        self.controller._playlist_url = "https://example.com/list"
        self.controller._playlist_indices = {1, 2, 3}
        for url, selection in [
            ("https://example.com/list", []),
            ("https://example.com/list", [4]),
            ("https://example.com/other", [1]),
        ]:
            self.assertFalse(self.controller.submitDownload(url, {
                "is_playlist": True, "playlist_items": selection
            }))
        self.assertFalse(self.engine.tasks)

    def test_selected_playlist_is_queued_as_separate_tasks(self):
        self.controller._playlist_url = "https://example.com/list"
        self.controller._playlist_indices = {1, 2, 3}
        self.controller._playlist_titles = {1: "One", 3: "Three"}
        self.controller._playlist_urls = {1: "https://example.com/one", 3: "https://example.com/three"}
        self.controller._playlist_identities = {1: "id:one", 3: "id:three"}
        self.controller._playlist_name = "Course"
        self.assertTrue(self.controller.submitDownload("https://example.com/list", {
            "is_playlist": True, "playlist_items": [3, 1],
            "individual_playlist_tasks": True, "use_archive": True, "video_format": "mkv",
        }))
        self.assertEqual([t.url for t in self.engine.tasks], ["https://example.com/one", "https://example.com/three"])
        self.assertTrue(all(not t.options["is_playlist"] for t in self.engine.tasks))
        self.assertEqual([t.title for t in self.engine.tasks], ["One", "Three"])
        self.assertTrue(all(t.options["use_archive"] for t in self.engine.tasks))
        with patch.object(backend, "get_bundled_ffmpeg_dir", return_value=None), \
             patch.object(backend, "ensure_ffmpeg_runtime", side_effect=RuntimeError):
            args = backend._standard_ytdlp_arguments(self.engine.tasks[0], tempfile.gettempdir())
        self.assertIn("--no-ignore-errors", args)
        self.assertIn("--download-archive", args)
        self.assertEqual(args[args.index("--remux-video") + 1], "mkv")
        self.assertEqual(args[args.index("--merge-output-format") + 1], "mkv")
        self.assertIn("--no-playlist", args)
        self.assertNotIn("--playlist-items", args)
        self.assertIn("video_mkv", args[args.index("--download-archive") + 1])

    def test_playlist_entry_identity_and_cookie_setting(self):
        self.assertEqual(_playlist_entry_url({"id": "abcdefghijk", "ie_key": "Youtube"}), "https://www.youtube.com/watch?v=abcdefghijk")
        self.assertEqual(_playlist_entry_url({"url": "https://example.com/video"}), "https://example.com/video")
        self.assertEqual(_playlist_entry_url({"id": "unknown"}), "")
        self.assertEqual(_normalized_cookie_mode("Selected Browser"), "browser")
        self.assertEqual(_normalized_cookie_mode("cookies.txt File"), "file")

    def test_all_audio_formats_and_distinct_archives(self):
        for audio in ("best", "mp3", "m4a", "flac", "opus", "wav", "aac"):
            task = backend.DownloadTask(id="test", url="https://example.com/video", mode="audio", options={"audio_format": audio, "use_archive": True, "playlist_archive_scope": "audio_" + audio})
            with patch.object(backend, "get_bundled_ffmpeg_dir", return_value=None), patch.object(backend, "ensure_ffmpeg_runtime", side_effect=RuntimeError):
                args = backend._standard_ytdlp_arguments(task, tempfile.gettempdir())
            self.assertEqual(args[args.index("--audio-format") + 1], audio)
            self.assertIn("audio_" + audio, args[args.index("--download-archive") + 1])

    def test_preview_and_download_use_configured_browser_cookies(self):
        settings = MagicMock()
        settings.useCustomCommand = False
        settings.download_defaults.return_value = {"cookie_mode": "Selected Browser", "cookie_browser": "Chrome", "cookie_profile": "Profile 1"}
        controller = DownloadController(self.engine, settings)
        payload = {"_type": "playlist", "entries": [{"id": "abcdefghijk", "ie_key": "Youtube", "title": "One"}]}
        process = MagicMock()
        process.returncode = 0
        process.communicate.return_value = (json.dumps(payload), "")
        backend_info = MagicMock(command=["ytdlp"])
        with patch.object(backend, "resolve_ytdlp_backend", return_value=backend_info), patch("vrka_qml.download_controller.subprocess.Popen", return_value=process) as spawn:
            controller.loadPlaylist("https://example.com/list", {})
            deadline = time.monotonic() + 3
            while controller.playlistLoading and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(.01)
        args = spawn.call_args.args[0]
        self.assertEqual(args[args.index("--cookies-from-browser") + 1], "chrome:Profile 1")
        self.assertTrue(controller.submitDownload("https://example.com/list", {"is_playlist": True, "playlist_items": [1], "individual_playlist_tasks": True}))
        self.assertEqual(self.engine.tasks[0].options["cookie_mode"], "browser")
        self.assertEqual(self.engine.tasks[0].options["cookie_browser"], "Chrome")

    def test_playlist_filename_preserves_metadata_and_quality(self):
        base = {"playlist_individual": True, "playlist_index_snapshot": 3, "playlist_title_snapshot": "Course/Name", "output_template": "%(playlist_title)s/%(playlist_index)03d.%(ext)s", "video_format": "mp4", "use_archive": True}
        results = []
        for quality in ("720p (HD)", "1080p (Full HD)"):
            opts = dict(base, quality=quality, playlist_archive_scope="video_mp4_" + str(backend.QUALITY_MAP[quality]))
            task = backend.DownloadTask(id="test", url="https://example.com/video", mode="video", options=opts)
            with patch.object(backend, "get_bundled_ffmpeg_dir", return_value=None), patch.object(backend, "ensure_ffmpeg_runtime", side_effect=RuntimeError):
                args = backend._standard_ytdlp_arguments(task, tempfile.gettempdir())
            results.append((args[args.index("-o") + 1], args[args.index("--download-archive") + 1]))
        self.assertEqual(results[0][0], "Course_Name/003 [720p].%(ext)s")
        self.assertEqual(results[1][0], "Course_Name/003 [1080p].%(ext)s")
        self.assertNotEqual(results[0][1], results[1][1])
        self.assertEqual(backend.QUALITY_MAP["4K (2160p)"], 2160)
        self.assertEqual(backend.QUALITY_MAP["8K (4320p)"], 4320)

    def test_expired_url_is_refreshed_by_identity_after_reorder(self):
        task = backend.DownloadTask(id="test", url="https://example.com/video?token=old", mode="video", options={"playlist_source_url": "https://example.com/list", "playlist_entry_identity": "id:video"})
        context = MagicMock()
        context.own_process.return_value = lambda: None
        process = MagicMock(returncode=0)
        process.communicate.return_value = (json.dumps({"entries": [{"id": "other", "url": "https://example.com/other"}, {"id": "video", "url": "https://example.com/video?token=new"}]}), "")
        with patch.object(backend, "resolve_ytdlp_backend", return_value=MagicMock(command=["ytdlp"])), patch.object(backend.subprocess, "Popen", return_value=process):
            backend._refresh_playlist_entry_url(task, context)
        self.assertEqual(task.options["resolved_media_url"], "https://example.com/video?token=new")

    def test_individual_selection_without_stable_url_is_rejected(self):
        self.controller._playlist_url = "https://example.com/list"
        self.controller._playlist_indices = {1}
        self.assertFalse(self.controller.submitDownload("https://example.com/list", {"is_playlist": True, "playlist_items": [1], "individual_playlist_tasks": True}))
        self.assertFalse(self.engine.tasks)

    def test_single_item_does_not_request_playlist(self):
        self.assertTrue(self.controller.submitDownload("https://example.com/watch", {}))
        with patch.object(backend, "get_bundled_ffmpeg_dir", return_value=None), \
             patch.object(backend, "ensure_ffmpeg_runtime", side_effect=RuntimeError):
            args = backend._standard_ytdlp_arguments(self.engine.tasks[0], tempfile.gettempdir())
        self.assertIn("--no-playlist", args)
