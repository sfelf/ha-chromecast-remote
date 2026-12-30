"""Exercise the same Make targets as CI in disposable, offline checkouts."""

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest


def without_critical(config: str) -> str:
    """Drop designated modules, which disposable checkouts do not contain."""
    result, found = re.subn(
        r"^critical = \[.*?\]", "critical = []", config, flags=re.DOTALL | re.MULTILINE
    )
    assert found == 1
    return result


@pytest.mark.parametrize("paths", ['["app.py"]', '[\n    "app.py",\n    "b.py",\n]'])
def test_without_critical(paths: str) -> None:
    config = without_critical(f"[tool.foundation]\ncritical = {paths}\nother = [1]\n")
    assert tomllib.loads(config)["tool"]["foundation"] == {"critical": [], "other": [1]}


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    root = Path(__file__).resolve().parents[1]
    for name in (
        ".gitignore",
        ".python-version",
        "Makefile",
        "uv.lock",
    ):
        shutil.copyfile(root / name, tmp_path / name)
    config = (root / "pyproject.toml").read_text()
    (tmp_path / "pyproject.toml").write_text(without_critical(config))
    for directory in ("scripts", "tests"):
        (tmp_path / directory).mkdir()
    for source in (root / "scripts").glob("*.py"):
        shutil.copyfile(source, tmp_path / "scripts" / source.name)
    for name in ("conftest.py", "test_environment.py"):
        shutil.copyfile(root / "tests" / name, tmp_path / "tests" / name)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    return tmp_path


def make(root: Path, target: str, **extra: str) -> tuple[int, bytes]:
    env = dict(os.environ, UV_OFFLINE="1")
    for key in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "MAKEFLAGS", "COVERAGE_FILE"):
        env.pop(key, None)
    env.update(extra)
    run = subprocess.run(
        ["make", "-j4", target],
        cwd=root,
        env=env,
        capture_output=True,
        timeout=90,
        check=False,
    )
    return run.returncode, run.stdout + run.stderr


@pytest.mark.parametrize("target", ["setup", "privacy", "check"])
def test_scan_precedes_project_parsing(checkout: Path, target: str) -> None:
    # Assemble an invented detector match only inside the temporary checkout.
    marker = "ghp_" + "Fy7zaNTVqM6XluJ0Pp" + "GfD82oVcARZ53t4nir"
    (checkout / "pyproject.toml").write_text(
        f'github_token = "{marker}" invalid-syntax\n'
    )
    status, output = make(checkout, target)
    if marker.encode() in output:
        pytest.fail("Metadata reached public diagnostics", pytrace=False)
    assert status != 0
    assert b"SECRET_DETECTED" in output
    assert not (checkout / ".venv").exists()


@pytest.mark.parametrize("target", ["setup", "check"])
def test_metadata_error_after_clean_scan(checkout: Path, target: str) -> None:
    (checkout / "pyproject.toml").write_text('label = "synthetic-label" invalid\n')
    status, output = make(checkout, target)
    assert status != 0
    assert b"PRIVACY_OK" in output
    assert b"synthetic-label" not in output
    assert (b"SETUP_FAILED" if target == "setup" else b"ENVIRONMENT_INVALID") in output


@pytest.mark.parametrize("target", ["setup", "check"])
def test_unpinned_uv_is_rejected(checkout: Path, tmp_path: Path, target: str) -> None:
    real = shutil.which("uv")
    assert real
    tools = tmp_path / ".venv-tools"
    tools.mkdir()
    (tools / "uv").write_text(
        f'#!/bin/sh\n[ "$1" = --version ] && echo "uv 9.9.9" || exec "{real}" "$@"\n'
    )
    (tools / "uv").chmod(0o700)
    path = f"{tools}{os.pathsep}{os.environ['PATH']}"
    status, output = make(checkout, target, PATH=path)
    assert status != 0
    assert (b"SETUP_FAILED" if target == "setup" else b"ENVIRONMENT_INVALID") in output
    assert not (checkout / ".venv").exists()


# Reuse the verified environment read-only, so an emptied uv cache cannot break checks.
REUSE = {"UV_PROJECT_ENVIRONMENT": sys.prefix, "UV_NO_SYNC": "1"}


def test_typecheck_accepts_adjacent_stub(checkout: Path) -> None:
    (checkout / "app.py").write_text("def size(x: int) -> int:\n    return x\n")
    stub = checkout / "app.pyi"
    stub.write_text("def size(x: int) -> int: ...\n")
    assert make(checkout, "typecheck", **REUSE)[0] == 0

    stub.write_text("def size(x: Missing) -> int: ...\n")
    status, output = make(checkout, "typecheck", **REUSE)
    assert status != 0
    assert b"app.pyi" in output


def test_typecheck_uses_git_inventory(checkout: Path) -> None:
    generated = checkout / "build" / "generated.py"
    generated.parent.mkdir()
    generated.write_text('value: int = "wrong"\n')
    status, output = make(checkout, "typecheck", **REUSE)
    assert status == 0
    assert b"generated.py" not in output

    subprocess.run(["git", "add", "-f", "build/generated.py"], cwd=checkout, check=True)
    status, output = make(checkout, "typecheck", **REUSE)
    assert status != 0
    assert b"generated.py" in output


def test_coverage_uses_git_inventory(checkout: Path) -> None:
    (checkout / "app.py").write_text("value = 1\n")
    (checkout / "tests/test_app.py").write_text(
        "import app\n\ndef test_value() -> None:\n    assert app.value == 1\n"
    )
    generated = checkout / "build" / "generated.py"
    generated.parent.mkdir()
    generated.write_text("ignored = 2\n")
    status, output = make(checkout, "coverage", **REUSE)
    assert status == 0
    assert b"Application coverage: 1/1" in output

    (checkout / "unused.py").write_text("untested = 3\n")
    status, output = make(checkout, "coverage", **REUSE)
    assert status != 0
    assert b"Application coverage: 1/2" in output

    subprocess.run(["git", "add", "-f", "build/generated.py"], cwd=checkout, check=True)
    status, output = make(checkout, "coverage", **REUSE)
    assert status != 0
    assert b"Application coverage: 1/3" in output
