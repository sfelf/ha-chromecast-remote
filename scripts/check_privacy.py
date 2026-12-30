"""Scan repository files without emitting their names, contents or tool output."""

import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote

from scripts.inventory import inventory

PROHIBITED = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "local.properties",
    "secrets.yaml",
    "configuration.yaml",
    ".storage",
    ".ha",
    ".android",
    "adbkey*",
    "*.log",
    "*.db",
    "*.db-*",
    "*.sqlite*",
    "*.zip",
    "*.tar",
    "*.tar.gz",
    "*.apk",
    "*.aab",
    "*.pcap*",
    "*.har",
    "*.hprof",
)
ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2}))")
FINDING = 12
SCANNERS = 4
# Gitleaks silently skips compressed and binary formats, so the summary must match
# the file size. Any warning, error or changed format also fails the match.
SCANNED = re.compile(
    rb"[^\n]* INF scanned ~(\d+) bytes [^\n]*\n[^\n]* INF no leaks found\n"
)


def prohibited(name: str) -> bool:
    # Inspection only. Never reopen a decoded path or include it in a diagnostic.
    for _ in range(8):
        if not name.isprintable() or re.search(r"\\[abfnrtv0]", name):
            return True
        parts = re.split(r"[/\\]", name.casefold())
        if any(fnmatchcase(part, pattern) for part in parts for pattern in PROHIBITED):
            return True
        decoded = ESCAPE.sub(
            lambda match: chr(int(match[1] or match[2], 16)),
            unquote(name, errors="strict"),
        )
        if decoded == name:
            return False
        name = decoded
    return True


def scan_file(path: Path, work: str) -> str:
    with path.open("rb") as source:
        size = os.fstat(source.fileno()).st_size
        # Use the built-in rules, independent of local ignore and configuration files.
        result = subprocess.run(
            [
                "gitleaks",
                "stdin",
                "--redact=100",
                "--no-banner",
                "--no-color",
                "--ignore-gitleaks-allow",
                "--log-level=info",
                f"--exit-code={FINDING}",
            ],
            env={"PATH": os.environ["PATH"]},
            cwd=work,
            stdin=source,
            capture_output=True,
            timeout=60,
            check=False,
        )
    if result.returncode == FINDING:
        return "SECRET_DETECTED"
    summary = SCANNED.fullmatch(result.stderr)
    if result.returncode or result.stdout or summary is None or int(summary[1]) != size:
        return "SCAN_INCOMPLETE"
    return "PRIVACY_OK"


def scan(root: Path) -> str:
    names = inventory(root)
    if any(prohibited(name) for name in names):
        return "PROHIBITED_FILE"

    # Starting Gitleaks takes most of the time, so check several files at once.
    with TemporaryDirectory() as work, ThreadPoolExecutor(SCANNERS) as pool:
        paths = (root / name for name in sorted(names))
        for status in pool.map(scan_file, paths, repeat(work), buffersize=SCANNERS):
            if status != "PRIVACY_OK":
                return status
    return "PRIVACY_OK"


def main() -> int:
    try:
        status = scan(Path.cwd())
    except OSError, ValueError, KeyError, subprocess.SubprocessError, KeyboardInterrupt:
        status = "SCAN_INCOMPLETE"
    print(status)
    return int(status != "PRIVACY_OK")


if __name__ == "__main__":
    sys.exit(main())
