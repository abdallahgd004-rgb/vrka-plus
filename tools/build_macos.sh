#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
build="$root/build/macos"
dist="${VRKA_MACOS_DIST:-$root/dist/macos}"
downloads="$build/downloads"
python="$build/venv/bin/python"
mkdir -p "$downloads" "$build/python" "$dist"
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]]

fetch() {
    local name="$1" url="$2"
    if [[ ! -f "$downloads/$name" ]]; then
        curl --fail --location --silent --show-error --retry 2 "$url" -o "$downloads/$name.partial"
        mv "$downloads/$name.partial" "$downloads/$name"
    fi
}

fetch python.tar.gz 'https://github.com/astral-sh/python-build-standalone/releases/download/20251014/cpython-3.12.12%2B20251014-aarch64-apple-darwin-install_only.tar.gz'
fetch ffmpeg 'https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffmpeg-darwin-arm64'
fetch ffprobe 'https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/ffprobe-darwin-arm64'
fetch deno.zip 'https://github.com/denoland/deno/releases/download/v2.5.6/deno-aarch64-apple-darwin.zip'
(cd "$downloads" && shasum -a 256 -c "$root/tools/macos-runtime.sha256")

if [[ ! -x "$python" ]]; then
    tar -xzf "$downloads/python.tar.gz" -C "$build/python"
    "$build/python/python/bin/python3.12" -m venv "$build/venv"
fi
"$python" -m pip install -r requirements-macos.lock
"$python" -m pip check
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$build/chromium}"
"$python" -m playwright install --no-shell chromium
chromium="$("$python" -c 'from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    print(p.chromium.executable_path)')"
chromium_dir="${chromium%/chrome-mac-arm64/*}"
if [[ "$chromium_dir" == "$chromium" || ! -x "$chromium" ]]; then
    echo "Could not find the pinned ARM64 Chromium executable" >&2
    exit 1
fi
unzip -p "$downloads/deno.zip" deno > "$downloads/deno"
chmod +x "$downloads"/{ffmpeg,ffprobe,deno}
for binary in "$downloads"/{ffmpeg,ffprobe,deno} "$chromium"; do
    lipo -verify_arch arm64 "$binary"
    minimum="$(vtool -arch arm64 -show-build "$binary" | awk '/minos/ { print $2; exit }')"
    if [[ -z "$minimum" || "${minimum%%.*}" -gt 14 ]]; then
        echo "Unsupported deployment target for $binary: $minimum" >&2
        exit 1
    fi
done

"$python" -c 'from PIL import Image; Image.open("assets/branding/vrka-plus-1024.png").save("build/macos/vrka.icns", format="ICNS")'

export PYINSTALLER_CONFIG_DIR="$build/pyinstaller-cache"
"$python" -m PyInstaller --noconfirm --workpath "$build/pyinstaller" --distpath "$dist" VRKA-macOS.spec
app="$dist/VRKA Plus.app"
chrome_app="${chromium%/Contents/MacOS/*}"
bundled_chrome="$app/Contents/Frameworks/${chrome_app##*/}"
ditto "$chrome_app" "$bundled_chrome"
codesign --force --deep --sign - --preserve-metadata=entitlements "$bundled_chrome"
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
"$python" tools/audit_macos_bundle.py "$app"

env PATH=/usr/bin:/bin "$app/Contents/MacOS/VRKA" --smoke
env PATH=/usr/bin:/bin "$app/Contents/MacOS/VRKA" __ytdlp_cli__ --version
for binary in ffmpeg_bin/ffmpeg ffmpeg_bin/ffprobe; do
    "$app/Contents/Frameworks/$binary" -version 2>/dev/null | sed -n '1p'
done

"$app/Contents/Frameworks/deno_bin/deno" --version

image="VRKA-Plus-4.5.3-macos-arm64.dmg"
staging="$(mktemp -d "$build/dmg.XXXXXX")"
trap 'rm -rf "$staging"' EXIT
ditto "$app" "$staging/VRKA Plus.app"
ln -sfn /Applications "$staging/Applications"
hdiutil create -ov -format UDZO -volname 'VRKA Plus' -srcfolder "$staging" "$dist/$image"
(cd "$dist" && shasum -a 256 "$image" > "$image.sha256")
{
    git rev-parse HEAD
    git status --short
    "$python" --version
    "$python" -m pip freeze
    "$app/Contents/Frameworks/ffmpeg_bin/ffmpeg" -version | sed -n '1p'
    "$app/Contents/Frameworks/ffmpeg_bin/ffprobe" -version | sed -n '1p'
    "$app/Contents/Frameworks/deno_bin/deno" --version
    echo "Chromium: ${chromium_dir##*/}"
    cat tools/macos-runtime.sha256
} > "$dist/build-manifest.txt"
