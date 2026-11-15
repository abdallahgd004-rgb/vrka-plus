"""Reject Mach-O code incompatible with the ARM64/macOS 14 deployment target."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

MACHO_MAGICS = {b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe",
                b"\xca\xfe\xba\xbf", b"\xbe\xba\xfe\xca", b"\xbf\xba\xfe\xca"}


def dependencies(path: Path) -> str:
    if "(" not in path.name:
        return subprocess.check_output(["/usr/bin/otool", "-arch", "arm64", "-L", str(path)], text=True)
    # otool parses parentheses in file arguments as archive member syntax.
    with tempfile.TemporaryDirectory(prefix="vrka-otool-") as directory:
        alias = Path(directory) / "binary"
        alias.symlink_to(path)
        return subprocess.check_output(["/usr/bin/otool", "-arch", "arm64", "-L", str(alias)], text=True)


def audit(bundle: Path) -> None:
    count = 0
    errors = []
    for path in bundle.rglob("*"):
        if path.is_symlink() or not path.is_file() or path.suffix == ".a":
            continue
        with path.open("rb") as source:
            if source.read(4) not in MACHO_MAGICS:
                continue
        info = subprocess.run(["/usr/bin/lipo", "-verify_arch", "arm64", str(path)],
                              capture_output=True)
        if info.returncode:
            errors.append(f"{path.relative_to(bundle)} has no ARM64 slice")
            continue
        count += 1
        build = subprocess.check_output(["/usr/bin/vtool", "-arch", "arm64",
                                         "-show-build", str(path)], text=True)
        minimums = re.findall(r"^\s*minos\s+(\d+\.\d+(?:\.\d+)?)\s*$", build, re.M)
        minimums.extend(re.findall(r"LC_VERSION_MIN_MACOSX\s+cmdsize \d+\s+version (\d+\.\d+(?:\.\d+)?)", build))
        for minimum in minimums:
            if tuple(map(int, minimum.split(".")[:2])) > (14, 0):
                errors.append(f"{path.relative_to(bundle)} requires macOS {minimum}")
        libraries = dependencies(path)
        for line in libraries.splitlines()[1:]:
            dependency = line.strip().split(" (compatibility", 1)[0]
            if dependency.startswith("/") and not dependency.startswith(("/System/Library/", "/usr/lib/")):
                errors.append(f"{path.relative_to(bundle)} refers to {dependency}")
    if not count:
        raise SystemExit("No Mach-O code found in the application bundle.")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Verified architecture, deployment targets, and library paths for {count} Mach-O files.")


if __name__ == "__main__":
    audit(Path(sys.argv[1]).resolve())
