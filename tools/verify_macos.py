"""Verify local video, audio and browser capture through an installed VRKA bundle."""

from __future__ import annotations

import base64
import functools
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


class FixtureServer(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/protected.mp4" and self.headers.get("Sec-Fetch-Dest") != "video":
            self.send_error(403, "Browser video requests only")
        else:
            super().do_GET()


def check_bundle(app: Path):
    contents = app / "Contents"
    executable = contents / "MacOS/VRKA"
    ffmpeg = contents / "Frameworks/ffmpeg_bin/ffmpeg"
    ffprobe = contents / "Frameworks/ffmpeg_bin/ffprobe"

    with tempfile.TemporaryDirectory(prefix="vrka-check-") as directory:
        root = Path(directory)
        env = {key: value for key, value in os.environ.items() if not key.lower().endswith("_proxy")}
        env.update(HOME=str(root), PATH="/usr/bin:/bin", NO_PROXY="127.0.0.1,localhost")
        sample = root / "fixture.mp4"
        subprocess.run(
            [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi",
             "-i", "testsrc2=s=320x180:r=24", "-f", "lavfi", "-i", "sine=frequency=440",
             "-t", "2", "-c:v", "libx264", "-c:a", "aac", "-movflags", "+faststart", str(sample)],
            check=True, env=env,
        )
        for kind, manifest in (("hls", "video.m3u8"), ("dash", "video.mpd")):
            folder = root / kind
            folder.mkdir()
            args = ["-hls_time", "1"] if kind == "hls" else ["-seg_duration", "1"]
            subprocess.run([str(ffmpeg), "-v", "error", "-i", str(sample), "-c", "copy",
                            "-f", kind, *args, str(folder / manifest)], check=True, env=env)
        sample_hash = hashlib.sha256(sample.read_bytes()).hexdigest()
        handler = functools.partial(FixtureServer, directory=root)
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                output = root / "video.mp4"
                subprocess.run([str(executable), "__ytdlp_cli__", "--ignore-config", "--proxy", "", "--no-playlist",
                                "-o", str(output), base + "/fixture.mp4"], env=env, check=True, timeout=60)
                assert hashlib.sha256(output.read_bytes()).hexdigest() == sample_hash
                for source in ("hls/video.m3u8", "dash/video.mpd"):
                    target = root / f"{source.split('/')[0]}.mp4"
                    subprocess.run([str(executable), "__ytdlp_cli__", "--ignore-config", "--proxy", "",
                                    "--merge-output-format", "mp4", "-o", str(target),
                                    f"{base}/{source}"], env=env, check=True, timeout=60)
                    info = subprocess.check_output([str(ffprobe), "-v", "error",
                                                    "-show_streams", "-of", "json",
                                                    str(target)], env=env)
                    assert {stream["codec_type"] for stream in json.loads(info)["streams"]} >= {"audio", "video"}
                for fmt in ("mp3", "opus", "wav"):
                    output = root / f"audio.{fmt}"
                    subprocess.run([str(executable), "__ytdlp_cli__", "--ignore-config", "--proxy", "", "-x",
                                    "--audio-format", fmt, "-o", str(root / "audio.%(ext)s"),
                                    base + "/fixture.mp4"], env=env, check=True, timeout=60)
                    subprocess.run([str(ffprobe), "-v", "error", "-select_streams", "a",
                                    "-show_entries", "stream=codec_name", str(output)],
                                   env=env, check=True)
                (root / "index.html").write_text(
                    '<video controls autoplay muted src="/fixture.mp4"></video>', encoding="utf-8"
                )
                result = root / "browser.json"
                with subprocess.Popen(
                    [str(executable), "__vrka_protected_browser__", base + "/index.html", str(result)],
                    stdin=subprocess.PIPE, text=True, env=env,
                ) as browser:
                    try:
                        deadline = time.monotonic() + 45
                        while time.monotonic() < deadline:
                            if result.exists():
                                payload = json.loads(result.read_text())
                                assert payload.get("ok"), payload.get("error")
                                if payload.get("media_capture", {}).get("objects"):
                                    break
                            if browser.poll() is not None:
                                raise RuntimeError("Browser helper exited before producing media")
                            browser.stdin.write("capture\n")
                            browser.stdin.flush()
                            time.sleep(0.5)
                        else:
                            raise RuntimeError("Timed out waiting for a browser media capture")
                        assert payload["ubol_extension"]["enabled"]
                        assert payload["observer_extension"]["enabled"]
                        capture = payload["media_capture"]
                        captured = [Path(capture["objects_dir"]) / item["object"]
                                    for item in capture["objects"] if item["url"].endswith("/fixture.mp4")]
                        assert any(hashlib.sha256(item.read_bytes()).hexdigest() == sample_hash
                                   for item in captured), "Captured browser response differs from fixture"
                        browser.stdin.write("commit\n")
                        browser.stdin.flush()
                        assert browser.wait(timeout=10) == 0
                    finally:
                        if browser.poll() is None:
                            browser.terminate()
                            browser.wait(timeout=10)
                (root / "Downloads").mkdir()
                shutil.copyfile(sample, root / "protected.mp4")
                encoded = base64.b64encode(b"/protected.mp4").decode("ascii")
                (root / "protected.html").write_text(
                    "<title>Browser fixture</title><body><script>"
                    "const video=document.createElement('video');"
                    f"video.autoplay=true;video.muted=true;video.src=atob('{encoded}');"
                    "document.body.append(video);</script>", encoding="utf-8"
                )
                subprocess.run([str(executable), "--qa-verify-download", base + "/protected.html"],
                               env=env, check=True, timeout=100)
                cache = root / "Library/Caches/VRKA"
                outputs = list((cache / "verification/test_downloads").glob("*browser-captured*.mp4"))
                assert len(outputs) == 1
                assert hashlib.sha256(outputs[0].read_bytes()).hexdigest() == sample_hash
                assert not list((cache / "browser-session").iterdir()), "Browser session was not cleaned up"
            finally:
                server.shutdown()
    print("Bundled MP4, HLS, DASH, audio conversion and full Chromium queue fallback passed.")


if __name__ == "__main__":
    check_bundle(Path(sys.argv[1]).resolve())
