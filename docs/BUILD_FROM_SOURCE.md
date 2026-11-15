# Building VRKA from Source

This guide provides instructions for building and running VRKA on Windows 10 and 11 (x64).

---

## Prerequisites

- **Operating System**: Windows 10 or 11 (x64)
- **Python**: Version 3.10, 3.11, or 3.12 (64-bit)
- **Git**: For source version control
- **Internet connection**: The build downloads Python dependencies and verifies the pinned Deno archive. The app provisions checksum-verified FFmpeg and FFprobe when first needed.
- **Inno Setup 6** *(Optional)*: Required only if compiling the Windows setup installer

---

## Step 1: Clone the Repository

```powershell
git clone https://github.com/MaverickRox/VRKA.git
cd VRKA
```

---

## Step 2: Set Up Virtual Environment

```powershell
# Create an isolated Python virtual environment
python -m venv .venv

# Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# Upgrade pip and install dependencies
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

---

## Step 3: Run the Application

```powershell
python vrka_qml_app.py
```

---

## Step 4: Compiling Executable Packages

Build the portable executable and ZIP with:

```powershell
powershell -ExecutionPolicy Bypass -File .\build_windows.ps1 -SkipInstaller
```

Install Inno Setup 6 and omit `-SkipInstaller` to also build the setup executable.

- Run `dist\VRKA.exe` or extract `dist\VRKA-Windows-x64-Portable.zip`.
- Find the installer in `releases\VRKA-4.5.3-Build-021`.
- The [Windows build workflow](https://github.com/MaverickRox/VRKA/actions/workflows/windows-build.yml) packages both files on Windows and uploads them as the `VRKA-Windows-x64` artifact.

For Apple Silicon builds, see [Building VRKA for macOS](BUILD_MACOS.md).
