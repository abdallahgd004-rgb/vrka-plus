"""Native arm64, onedir macOS bundle."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH)
runtime = root / "build/macos"
datas = [
    (str(root / "vrka_qml/qml"), "vrka_qml/qml"),
    (str(root / "assets/branding"), "assets/branding"),
    (str(root / "assets/fonts"), "assets/fonts"),
    (str(root / "assets/browser_protection"), "assets/browser_protection"),
    (str(root / "third_party/media_observer"), "third_party/media_observer"),
    (str(root / "LICENSE"), "."),
    (str(root / "THIRD_PARTY_NOTICES.md"), "."),
]
binaries = [
    (str(runtime / "downloads/ffmpeg"), "ffmpeg_bin"),
    (str(runtime / "downloads/ffprobe"), "ffmpeg_bin"),
    (str(runtime / "downloads/deno"), "deno_bin"),
]
hiddenimports = ["PySide6.QtQuick", "PySide6.QtQuickControls2", "yt_dlp.version", "yt_dlp.extractor"]
for package in ("curl_cffi", "yt_dlp_ejs", "playwright"):
    package_data, package_binaries, package_imports = collect_all(package)
    datas.extend(package_data)
    binaries.extend(package_binaries)
    hiddenimports.extend(package_imports)

analysis = Analysis(
    [str(root / "vrka_qml_app.py")], pathex=[str(root)],
    datas=datas, binaries=binaries, hiddenimports=hiddenimports,
    excludes=["tkinter", "webview"],
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive, analysis.scripts, [], exclude_binaries=True, name="VRKA",
    console=False, target_arch="arm64", upx=False,
)
collection = COLLECT(executable, analysis.binaries, analysis.datas, name="VRKA", upx=False)
bundle = BUNDLE(
    collection, name="VRKA Plus.app", icon=str(runtime / "vrka.icns"),
    bundle_identifier="local.vrka.personal", version="4.5.3",
    info_plist={
        "CFBundleDisplayName": "VRKA Plus",
        "CFBundleName": "VRKA Plus",
        "CFBundleVersion": "4.5.3.1",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
    },
)
