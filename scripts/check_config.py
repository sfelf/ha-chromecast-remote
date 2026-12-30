"""Validate tool settings privately before allowing source diagnostics."""

import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import coverage
import pytest


def settings() -> dict[str, Any]:
    with Path("pyproject.toml").open("rb") as config:
        tools: dict[str, Any] = tomllib.load(config)["tool"]
    return tools


def pytest_configure(config: pytest.Config) -> None:
    """Read every pytest setting now, because pytest converts some only on use."""
    table = settings().get("pytest", {})
    for name in table.get("ini_options", table):
        config.getini(name)

    # Use pytest-cov's parsed option, including values supplied through addopts.
    run = coverage.Coverage(
        config_file=config.getoption("--cov-config"), data_file=None, branch=True
    )
    run.start()
    run.stop()


def accepts(*args: str, status: int = 0) -> bool:
    # The tools can warn about configuration on stderr and still exit zero.
    result = subprocess.run(
        [sys.executable, *args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=False,
    )
    return result.returncode == status and not result.stderr


def valid() -> bool:
    return (
        settings()["mypy"]["strict"] is True
        and accepts(
            "-m",
            "ruff",
            "--config",
            "pyproject.toml",
            "check",
            "--show-settings",
            "scripts/check_config.py",
        )
        and accepts(
            "-m", "mypy", "--config-file", "pyproject.toml", "--strict", "-c", "pass"
        )
        # Collect a file without tests, so errors in real tests stay visible later.
        and accepts(
            "-m",
            "pytest",
            "--collect-only",
            "-p",
            "scripts.check_config",
            "scripts/inventory.py",
            status=pytest.ExitCode.NO_TESTS_COLLECTED,
        )
    )


if __name__ == "__main__":
    try:
        sys.exit(0 if valid() else 1)
    except OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError:
        sys.exit(1)
