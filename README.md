<div align="center">
  <img src="assets/branding/vrka-plus-256.png" alt="VRKA Plus icon" width="110" />
  <h1>VRKA Plus</h1>
  <p><strong>A desktop video downloader with a streamlined interface and extra macOS support.</strong></p>
  <p>A community fork of <a href="https://github.com/MaverickRox/VRKA">VRKA</a>, built with Qt Quick, Python, yt-dlp and FFmpeg.</p>
  <p>
    <img src="https://img.shields.io/badge/macOS-Apple%20Silicon-00afc5?style=flat-square" alt="macOS Apple Silicon" />
    <img src="https://img.shields.io/badge/Windows-source%20build-5077ae?style=flat-square" alt="Windows source build" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-green?style=flat-square" alt="GPL-3.0 or later" /></a>
  </p>
  <p>
    <a href="https://github.com/abdallahgd004-rgb/vrka-plus/releases/latest"><b>Download for macOS</b></a> ·
    <a href="#whats-new-in-vrka-plus">What's new</a> ·
    <a href="#getting-started">Getting started</a> ·
    <a href="#building-from-source">Build from source</a> ·
    <a href="https://github.com/abdallahgd004-rgb/vrka-plus/issues">Report an issue</a>
  </p>
  <img src="docs/images/vrka-plus-dashboard.png" alt="VRKA Plus dashboard with sidebar, download controls and an example task" width="900" />
  <p><em>Download dashboard with sidebar navigation and a sample task.</em></p>
</div>

## What is VRKA Plus?

VRKA Plus is a fork of VRKA for downloading video and audio from supported sources. Paste a link, choose a format and quality, and follow each task in the queue. The fork adds an Apple Silicon macOS build, a redesigned dashboard and improvements to selected download paths while retaining advanced settings and the original project's queue and history.

## What's new in VRKA Plus

- **Apple Silicon macOS app:** a native arm64 app bundle and disk image with bundled media tools and a browser-assisted detection path. The build targets macOS 14 or later.
- **Redesigned dashboard:** a light cyan interface with a sidebar for Download, Queue, History, Settings and Advanced, plus a dark-mode option.
- **Video thumbnails:** task cards show a thumbnail when the extractor or source provides one. YouTube links can show a thumbnail immediately; other sources may fall back to an icon.
- **Video without audio:** choose Video only when you need the video stream without a soundtrack.
- **Parallel downloads:** eligible HTTP downloads can use multiple byte ranges; HLS/DASH transfers can download multiple fragments concurrently. The app falls back to a single connection when parallel HTTP is unavailable. Actual speed depends on the source, network and file.
- **Public Reddit video fallback:** attempts to resolve video from Reddit's public embed when normal extraction fails. Availability depends on the post and Reddit's response.
- **Google Drive video links:** downloads accessible shared video files; if playback metadata cannot be retrieved, it can try the original downloadable file. Access and download permissions still apply.
- **QuickTime compatibility:** an optional YouTube format preference for videos intended to play in QuickTime on macOS.
- **Updated branding:** a VRKA Plus icon with transparent rounded edges and an updated application name.

Existing capabilities include quality selection, audio extraction, a persistent queue, download history, playlists, selected time ranges and advanced networking options. Browser-assisted detection may help with some dynamic pages; it cannot guarantee access to every video.

## Getting started

Download the [latest VRKA Plus release for macOS](https://github.com/abdallahgd004-rgb/vrka-plus/releases/latest). Open the `.dmg` and drag **VRKA Plus.app** to Applications. The available build requires an Apple Silicon Mac and macOS 14 or later.

The app uses a local ad-hoc signature and is not notarized; macOS may require approval when opening a copy. See [macOS build notes](docs/BUILD_MACOS.md). The upstream [VRKA releases](https://github.com/MaverickRox/VRKA/releases) are for the original project, not this fork.

1. Open VRKA Plus and paste a video link.
2. Choose **MP4 (Video)**, **Audio only**, or **Video only (no sound)** and select a quality or audio format.
3. Select **Download** and follow the task on the dashboard or in **Queue**.
4. Use **Advanced** and **Settings** for options such as clips, playlists, destination and network settings.

## Building from source

### macOS — Apple Silicon

Requires an Apple Silicon Mac, macOS 14 or later, Xcode Command Line Tools, and an internet connection for the build dependencies.

```bash
git clone https://github.com/abdallahgd004-rgb/vrka-plus.git
cd vrka-plus
./tools/build_macos.sh
```

The script builds `dist/macos/VRKA Plus.app` and `dist/macos/VRKA-Plus-4.5.3-macos-arm64.dmg`, validates the bundle and runs smoke checks. See [BUILD_MACOS.md](docs/BUILD_MACOS.md) for dependencies, verification and platform details.

### Windows

The repository retains a Windows build configuration. The current VRKA Plus changes have not been verified in a Windows release build.

```powershell
git clone https://github.com/abdallahgd004-rgb/vrka-plus.git
cd vrka-plus
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python vrka_qml_app.py
```

See [BUILD_FROM_SOURCE.md](docs/BUILD_FROM_SOURCE.md) for the upstream Windows build workflow.

## Supported sites and limitations

VRKA Plus uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) to extract media. Its [supported sites list](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md) is a useful reference, but extraction can fail when a site changes, a video requires authentication, or access is restricted. Some pages need browser interaction, and some thumbnails cannot be fetched. The application does not bypass DRM.

Use the software for media you have permission to download. See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), [PRIVACY.md](PRIVACY.md) and [SECURITY.md](SECURITY.md).

## Credits and license

VRKA Plus is based on [VRKA by MaverickRox](https://github.com/MaverickRox/VRKA). Thanks to the original project and its contributors, along with the maintainers of yt-dlp, FFmpeg, Qt and the other dependencies.

This project is licensed under [GPL-3.0-or-later](LICENSE). Third-party notices are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSES](LICENSES/).
