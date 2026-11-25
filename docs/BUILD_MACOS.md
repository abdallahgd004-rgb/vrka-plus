# VRKA for Apple Silicon

The personal macOS build targets ARM64 and macOS 14 or later. The disk image contains VRKA and its runtime. Copy VRKA Plus.app to Applications and open it from Finder. The app is signed locally. macOS may require approval in System Settings → Privacy & Security when opening a copy transferred from another Mac.

## Build

On an Apple Silicon Mac with Xcode Command Line Tools, run:

```sh
./tools/build_macos.sh
```

The build uses PySide6 6.8.3 and downloads the pinned ARM64 Python and media tools, checks their hashes, installs the macOS Python dependencies and pinned Chromium, packages the app, verifies its signature, and creates the disk image under `dist/macos/`. The media tools and Python run from the bundle on the destination Mac.

Runtime sources are the [Python standalone release](https://github.com/astral-sh/python-build-standalone/releases/tag/20251014), [FFmpeg static release](https://github.com/eugeneware/ffmpeg-static/releases/tag/b6.1.1), [Deno release](https://github.com/denoland/deno/releases/tag/v2.5.6), and Chromium distributed with the pinned [Playwright](https://playwright.dev/python/docs/browsers) version.

## Verify

From a graphical macOS session, run:

```sh
build/macos/venv/bin/python tools/verify_macos.py "dist/macos/VRKA Plus.app"
```

This serves generated media over loopback, downloads it using the bundled tools, checks MP3, Opus and WAV conversion, and verifies a captured media response, the browser extensions, and completion through the real queue when the fixture rejects downloader replay. Test the same disk image on macOS 14 before recording that release as supported.

Browser-assisted detection passes DASH manifests to yt-dlp. If replay fails, the helper can reconstruct static, single-period DASH with explicit segment timelines when all required responses were captured. Other DASH layouts require successful replay. Browser response capture depends on the pages and requests Chromium exposes to the helper.

## Update and remove

Quit VRKA and replace VRKA Plus.app with the version in the newer disk image. Downloads, settings, history and the task queue are stored independently of the app. Removing VRKA Plus.app removes the bundled runtime. Remove the following directories separately if you want to clear local application data:

- `~/Library/Application Support/VRKA/`
- `~/Library/Caches/VRKA/`
- `~/Library/Logs/VRKA/`
