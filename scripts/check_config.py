"""Validate tool settings privately before allowing source diagnostics."""

import subprocess
import sys
import tomllib
from pathlib import Path


def accepts(*args: str) -> bool:
    # Both tools can warn about configuration on stderr and still exit zero.
    result = subprocess.run(
        [sys.executable, "-m", *args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=False,
    )
    return result.returncode == 0 and not result.stderr


def valid() -> bool:
    with Path("pyproject.toml").open("rb") as config:
        tools = tomllib.load(config)["tool"]
    return (
        tools["mypy"]["strict"] is True
        and accepts(
            "ruff",
            "--config",
            "pyproject.toml",
            "check",
            "--show-settings",
            "scripts/check_config.py",
        )
        and accepts("mypy", "--config-file", "pyproject.toml", "--strict", "-c", "pass")
    )


if __name__ == "__main__":
    try:
        sys.exit(0 if valid() else 1)
    except OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError:
        sys.exit(1)
