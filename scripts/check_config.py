"""Validate tool settings privately before allowing source diagnostics."""

import math
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import coverage
import pytest

from scripts.run_tests import PYTEST


def settings() -> dict[str, Any]:
    with Path("pyproject.toml").open("rb") as config:
        tools: dict[str, Any] = tomllib.load(config)["tool"]
    return tools


def pytest_configure(config: pytest.Config) -> None:
    """Read every pytest setting now, because pytest converts some only on use."""
    table = settings().get("pytest", {})
    for name in table.get("ini_options", table):
        value = config.getini(name)
        # pytest converts these limits only when an assertion fails.
        if name.startswith("truncation_limit_"):
            int(value)

    # The fault handler converts its timeout on the first test, past collection.
    timeout = float(config.getini("faulthandler_timeout") or 0)
    if not math.isfinite(timeout) or timeout < 0:
        raise ValueError("Invalid test timeout")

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
            # An empty file replaces any configured inputs, which -c would conflict with.
            "-m",
            "mypy",
            "--config-file",
            "pyproject.toml",
            "--strict",
            os.devnull,
        )
        # Collect a file without tests, so errors in real tests stay visible later.
        # The hook above starts coverage. pytest-cov would warn that nothing was measured.
        and accepts(
            *PYTEST[1:],
            "--collect-only",
            "--no-cov",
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
