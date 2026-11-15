param(
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectDir

Write-Host "[1/5] Setting up Python environment..."
if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe" -PathType Leaf)) {
    $SystemPython = (Get-Command python -ErrorAction Stop).Source
    & $SystemPython -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment." }
}
$Python = Join-Path $ProjectDir ".venv\Scripts\python.exe"

& $Python -c "import platform, struct, sys; sys.exit(not (platform.machine().upper() == 'AMD64' and struct.calcsize('P') == 8))"
if ($LASTEXITCODE -ne 0) { throw "Windows x64 Python is required." }

Write-Host "[2/5] Installing dependencies..."
& $Python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
& $Python -m pip check
if ($LASTEXITCODE -ne 0) { throw "Dependency check failed." }

Write-Host "[3/5] Preparing Deno for the YouTube download backend..."
$RuntimeDir = Join-Path $ProjectDir "build\windows"
New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null
$DenoArchive = Join-Path $RuntimeDir "deno-2.5.6.zip"
$DenoSha256 = "1327356cd63e23d0da7d11d5f5ca6b45902b1b62ee2debd4fbbd0aad2aab9786"
if (-not (Test-Path -LiteralPath $DenoArchive -PathType Leaf)) {
    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/denoland/deno/releases/download/v2.5.6/deno-x86_64-pc-windows-msvc.zip" -OutFile "$DenoArchive.download"
    Move-Item -LiteralPath "$DenoArchive.download" -Destination $DenoArchive -Force
}
if ((Get-FileHash -LiteralPath $DenoArchive -Algorithm SHA256).Hash -ne $DenoSha256) {
    Remove-Item -LiteralPath $DenoArchive
    throw "Deno archive checksum mismatch. Run the build again to download a fresh copy."
}
Expand-Archive -LiteralPath $DenoArchive -DestinationPath $RuntimeDir -Force
& (Join-Path $RuntimeDir "deno.exe") --version
if ($LASTEXITCODE -ne 0) { throw "Deno could not start." }

Write-Host "[4/5] Building VRKA.exe with PyInstaller..."
& $Python -m PyInstaller --noconfirm --clean VRKA-Windows.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
if (-not (Test-Path -LiteralPath "dist\VRKA.exe" -PathType Leaf)) {
    throw "PyInstaller finished without producing dist\VRKA.exe."
}
Write-Host "Standalone binary generated at dist\VRKA.exe"

$Smoke = Start-Process -FilePath "dist\VRKA.exe" -ArgumentList "--smoke" -Wait -PassThru
if ($Smoke.ExitCode -ne 0) { throw "Packaged VRKA failed its Qt startup check." }

# The portable artifact includes the executable and its distribution notices.
New-Item -ItemType Directory -Path "VRKA-portable" -Force | Out-Null
Copy-Item -LiteralPath "dist\VRKA.exe" -Destination "VRKA-portable\VRKA.exe" -Force
Copy-Item -LiteralPath "LICENSE", "THIRD_PARTY_NOTICES.md" -Destination "VRKA-portable" -Force
Compress-Archive -LiteralPath "VRKA-portable\VRKA.exe", "VRKA-portable\LICENSE", "VRKA-portable\THIRD_PARTY_NOTICES.md" -DestinationPath "dist\VRKA-Windows-x64-Portable.zip" -Force

if ($SkipInstaller) {
    Write-Host "[5/5] Installer skipped as requested."
    exit 0
}

Write-Host "[5/5] Building Windows installer..."
$InnoCandidates = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
)
$InnoCompiler = $InnoCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $InnoCompiler) {
    throw "Inno Setup 6 compiler (ISCC.exe) not found. Portable binary is ready in dist\VRKA.exe."
}

& $InnoCompiler VRKA-4.0.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }
$SetupPath = "releases\VRKA-4.5.3-Build-021\VRKA-4.5.3-Build-021-Setup.exe"
if (-not (Test-Path -LiteralPath $SetupPath -PathType Leaf)) {
    throw "Inno Setup completed without producing $SetupPath."
}
Write-Host "Setup package created at $SetupPath"
