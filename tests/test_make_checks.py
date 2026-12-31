"""Exercise the same Make targets as CI in disposable, offline checkouts."""

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any
from unittest.mock import patch
from xml.etree import ElementTree

import pytest
import tomli_w

from scripts import check_config
from scripts.run_tests import PYTEST, run_tests

ROOT = Path(__file__).resolve().parents[1]
REAL_PATH = os.environ["PATH"]
# Report a complete, clean scan in the format of the real scanner.
CLEAN_SCANNER = """#!/bin/sh
if [ "$1" = version ]; then echo VERSION; exit; fi
size=$(wc -c | tr -d ' ')
printf 'now INF scanned ~%s bytes (synthetic)\\nnow INF no leaks found\\n' "$size" >&2
"""


def without_critical(config: str) -> str:
    """Drop designated modules, which disposable checkouts do not contain."""
    project = tomllib.loads(config)
    project["tool"]["foundation"]["critical"] = []
    return tomli_w.dumps(project)


@pytest.mark.parametrize("paths", ['["app.py"]', '[\n    "app.py",\n    "b.py",\n]'])
def test_without_critical(paths: str) -> None:
    config = without_critical(f"[tool.foundation]\ncritical = {paths}\nother = [1]\n")
    assert tomllib.loads(config)["tool"]["foundation"] == {"critical": [], "other": [1]}


def test_critical_isolation_preserves_other_tables() -> None:
    config = '[tool.other]\ncritical = [1]\n[tool.foundation]\ncritical=["policy].py"] # keep separate\n'
    result = tomllib.loads(without_critical(config))
    assert result["tool"] == {
        "foundation": {"critical": []},
        "other": {"critical": [1]},
    }


# The type checks need these mypy settings. Others can name files a copy lacks.
MYPY_SETTINGS = {"python_version", "strict", "explicit_package_bases"}


def without_project_rules(config: str) -> str:
    """Drop settings that disposable checkouts lack files for or cannot satisfy."""
    project = tomllib.loads(config)
    for tool in ("coverage", "pytest", "ruff"):
        project["tool"].pop(tool, None)
    mypy = project["tool"]["mypy"]
    project["tool"]["mypy"] = {key: mypy[key] for key in mypy.keys() & MYPY_SETTINGS}
    return tomli_w.dumps(project)


@pytest.mark.parametrize("table", ["pytest", "pytest.ini_options"])
def test_settings_isolation(table: str) -> None:
    config = f"""[tool.coverage.run]
source = ["custom_components"]
[tool.{table}]
usefixtures = ["project_fixture"]
[tool.ruff]
extend = "ruff-base.toml"
[tool.ruff.lint]
extend-select = ["D"]
[tool.mypy]
strict = true
plugins = ["typing_plugin.py"]
[[tool.mypy.overrides]]
module = "example"
"""
    assert tomllib.loads(without_project_rules(config))["tool"] == {
        "mypy": {"strict": True},
    }


@pytest.fixture(scope="session")
def clean_scanner(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Stand in for Gitleaks in tests of other checks, which would repeat its scans."""
    tools = tmp_path_factory.mktemp("scanner")
    version = re.search(
        r"^GITLEAKS_VERSION := (\S+)$", (ROOT / "Makefile").read_text(), re.MULTILINE
    )
    assert version
    scanner = tools / "gitleaks"
    scanner.write_text(CLEAN_SCANNER.replace("VERSION", version[1]))
    scanner.chmod(0o700)
    return tools


@pytest.fixture
def checkout(
    tmp_path: Path, clean_scanner: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    monkeypatch.setenv("PATH", f"{clean_scanner}{os.pathsep}{REAL_PATH}")
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    for name in (
        ".gitignore",
        ".python-version",
        "Makefile",
        "uv.lock",
    ):
        shutil.copyfile(ROOT / name, tmp_path / name)
    config = (ROOT / "pyproject.toml").read_text()
    config = without_project_rules(without_critical(config))
    (tmp_path / "pyproject.toml").write_text(config)
    # Copy the whole tree, because a script can import from a subpackage.
    ignored = shutil.ignore_patterns("__pycache__")
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts", ignore=ignored)
    (tmp_path / "tests").mkdir()
    # The project's conftest.py can import helpers or modules this copy lacks.
    for name, copy in (
        ("guards.py", "conftest.py"),
        ("test_environment.py", "test_environment.py"),
    ):
        shutil.copyfile(ROOT / "tests" / name, tmp_path / "tests" / copy)
    # The project's own format style is gone, so give the copies the default one.
    subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "--config",
            "pyproject.toml",
            "format",
            "-q",
            "--no-cache",
            ".",
        ],
        cwd=tmp_path,
        check=True,
    )
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    return tmp_path


def configure(root: Path, table: str, **values: Any) -> None:
    """Change parsed settings, so the project's own values cannot collide."""
    path = root / "pyproject.toml"
    project = tomllib.loads(path.read_text())
    target = project["tool"]
    for key in table.split("."):
        target = target.setdefault(key, {})
    target.update(values)
    path.write_text(tomli_w.dumps(project))


def make(root: Path, target: str, **extra: str) -> tuple[int, bytes]:
    env = dict(os.environ, UV_OFFLINE="1")
    for key in (
        "VIRTUAL_ENV",
        "UV_PROJECT_ENVIRONMENT",
        "MAKEFLAGS",
        "COVERAGE_FILE",
        "COVERAGE_XML",
        "PYTEST_ADDOPTS",
        "FORCE_COLOR",
        "PY_COLORS",
    ):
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


PROJECT_TARGETS = [
    "setup",
    "verify-environment",
    "format",
    "format-check",
    "lint",
    "typecheck",
    "test",
    "coverage",
    "check",
]


@pytest.mark.parametrize("target", ["privacy", *PROJECT_TARGETS])
def test_scan_precedes_project_parsing(checkout: Path, target: str) -> None:
    # Assemble an invented detector match only inside the temporary checkout.
    marker = "ghp_" + "Fy7zaNTVqM6XluJ0Pp" + "GfD82oVcARZ53t4nir"
    (checkout / "pyproject.toml").write_text(
        f'github_token = "{marker}" invalid-syntax\n'
    )
    status, output = make(checkout, target, PATH=REAL_PATH)
    if marker.encode() in output:
        pytest.fail("Metadata reached public diagnostics", pytrace=False)
    assert status != 0
    assert b"SECRET_DETECTED" in output
    assert not (checkout / ".venv").exists()


@pytest.mark.parametrize("target", PROJECT_TARGETS)
def test_metadata_error_after_clean_scan(checkout: Path, target: str) -> None:
    (checkout / "pyproject.toml").write_text('label = "synthetic-label" invalid\n')
    status, output = make(checkout, target)
    if b"synthetic-label" in output:
        pytest.fail("Project parsing exposed metadata", pytrace=False)
    assert status != 0
    assert b"PRIVACY_OK" in output
    assert (b"SETUP_FAILED" if target == "setup" else b"ENVIRONMENT_INVALID") in output


@pytest.mark.parametrize("target", ["privacy", *PROJECT_TARGETS])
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


@pytest.mark.parametrize("target", ["check", "typecheck"])
@pytest.mark.parametrize(
    "settings",
    [
        {"strict": "synthetic-label"},
        {"strict": False},
        {},
        {"strict": True, "unknown_setting": "synthetic-label"},
    ],
    ids=["invalid", "disabled", "missing", "warning"],
)
def test_invalid_mypy_configuration(
    checkout: Path, target: str, settings: dict[str, Any]
) -> None:
    path = checkout / "pyproject.toml"
    project = tomllib.loads(path.read_text())
    del project["tool"]["mypy"]["strict"]
    path.write_text(tomli_w.dumps(project))
    configure(checkout, "mypy", **settings)
    (checkout / "scripts/example.py").write_text(
        "def untyped(value):\n    return value\n"
    )
    status, output = make(checkout, target, **REUSE)
    if b"synthetic-label" in output:
        pytest.fail("mypy exposed metadata", pytrace=False)
    assert status != 0
    assert b"PRIVACY_OK" in output
    assert b"CONFIG_INVALID" in output


@pytest.mark.parametrize("target", ["check", "format", "format-check", "lint"])
def test_invalid_ruff_configuration(checkout: Path, target: str) -> None:
    configure(checkout, "ruff", **{"line-length": "synthetic-label"})
    status, output = make(checkout, target, **REUSE)
    if b"synthetic-label" in output:
        pytest.fail("Ruff exposed metadata", pytrace=False)
    assert status != 0
    assert b"PRIVACY_OK" in output
    assert b"CONFIG_INVALID" in output


@pytest.mark.parametrize("target", ["check", "test", "coverage"])
@pytest.mark.parametrize(
    ("table", "setting"),
    [
        ("pytest.ini_options", {"addopts": "--synthetic-label"}),
        ("pytest.ini_options", {"faulthandler_timeout": "synthetic-label"}),
        ("coverage.run", {"concurrency": "synthetic-label"}),
    ],
    ids=["pytest", "timeout", "coverage"],
)
def test_invalid_test_configuration(
    checkout: Path, target: str, table: str, setting: dict[str, Any]
) -> None:
    configure(checkout, table, **setting)
    (checkout / "app.py").write_text("value = 1\n")
    status, output = make(checkout, target, **REUSE)
    if b"synthetic-label" in output:
        pytest.fail("A test tool exposed metadata", pytrace=False)
    assert status != 0
    assert b"PRIVACY_OK" in output
    assert b"CONFIG_INVALID" in output


@pytest.mark.parametrize(
    ("table", "settings", "accepted"),
    [
        ("pytest.ini_options", {"minversion": "synthetic-label"}, False),
        ("pytest.ini_options", {"xfail_strict": "synthetic-label"}, False),
        ("pytest.ini_options", {"unknown_setting": "synthetic-label"}, False),
        ("pytest.ini_options", {"filterwarnings": ["synthetic-label"]}, False),
        (
            "pytest.ini_options",
            {"truncation_limit_lines": "synthetic-label"},
            False,
        ),
        ("pytest.ini_options", {"truncation_limit_lines": "20"}, True),
        ("pytest.ini_options", {"faulthandler_timeout": "3.5"}, True),
        ("pytest.ini_options", {"addopts": "--cov=app"}, True),
        ("coverage.run", {"concurrency": ["synthetic-label"]}, False),
        ("coverage.run", {"unknown_setting": "synthetic-label"}, False),
        (
            "pytest.ini_options",
            {
                "addopts": "-ra --strict-markers",
                "filterwarnings": ["error"],
                "markers": ["slow: synthetic"],
                "xfail_strict": True,
            },
            True,
        ),
        ("coverage.run", {"branch": True, "source": ["custom_components"]}, True),
        ("coverage.report", {"exclude_also": ["if TYPE_CHECKING:"]}, True),
        ("ruff", {"line-length": 88}, True),
        ("mypy", {"files": ["scripts"]}, True),
    ],
)
def test_configuration_policy(
    checkout: Path,
    monkeypatch: pytest.MonkeyPatch,
    table: str,
    settings: dict[str, Any],
    accepted: bool,
) -> None:
    configure(checkout, table, **settings)
    monkeypatch.chdir(checkout)
    assert check_config.valid() is accepted


@pytest.fixture
def measured(checkout: Path) -> Path:
    """Activate pytest-cov and give it one fully covered module."""
    (checkout / "app.py").write_text("value = 1\n")
    (checkout / "tests/test_app.py").write_text(
        "import app\n\n\ndef test_value() -> None:\n    assert app.value == 1\n"
    )
    return checkout


@pytest.mark.parametrize("target", ["coverage", "check"])
@pytest.mark.parametrize("failure", ["missing-config", "unimported-source"])
def test_coverage_configuration_is_private(
    measured: Path, target: str, failure: str
) -> None:
    marker = "synthetic_coverage_label"
    if failure == "missing-config":
        configure(measured, "pytest.ini_options", addopts=f"--cov-config={marker}")
    else:
        configure(measured, "coverage.run", source=["app", marker])
    status, output = make(measured, target, **REUSE)
    if marker.encode() in output:
        pytest.fail("Measurement exposed configuration", pytrace=False)
    assert status != 0
    assert b"CONFIG_INVALID" in output
    assert b"Application coverage:" not in output
    assert b"Traceback" not in output
    assert b" passed in " not in output

    configure(measured, "pytest.ini_options", addopts="--cov-config=pyproject.toml")
    configure(measured, "coverage.run", source=["app"])
    status, output = make(measured, target, **REUSE)
    assert status == 0
    assert b"Application coverage: 1/1" in output


@pytest.mark.parametrize("target", ["test", "coverage", "check"])
def test_measured_assertion_stays_visible(measured: Path, target: str) -> None:
    (measured / "tests/test_app.py").write_text(
        "import app\n\n\ndef test_value() -> None:\n    assert app.value == 0\n"
    )
    status, output = make(measured, target, **REUSE)
    assert status != 0
    assert b"assert 1 == 0" in output
    assert b"CONFIG_INVALID" not in output


HOOK = "def pytest_collection_modifyitems() -> None:\n    "


@pytest.mark.parametrize(
    ("target", "source", "expected"),
    [
        ("test", 'raise RuntimeError("invented")\n', b"RuntimeError: invented"),
        ("coverage", f'{HOOK}raise KeyError("invented")\n', b"KeyError: 'invented'"),
        ("coverage", f"{HOOK}os.abort()\n", b"Fatal Python error: Aborted"),
    ],
    ids=["conftest", "hook", "crash"],
)
def test_broken_test_code_is_reported(
    measured: Path, target: str, source: str, expected: bytes
) -> None:
    with (measured / "tests/conftest.py").open("a") as conftest:
        conftest.write(f"\n\n{source}")
    status, output = make(measured, target, **REUSE)
    assert status != 0
    assert expected in output
    assert b"TESTS_INCOMPLETE" in output
    assert b"CONFIG_INVALID" not in output


LATE = "def pytest_terminal_summary() -> None:\n    "
START = "def pytest_sessionstart() -> None:\n    "


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('import json\n\njson.loads("synthetic-label")\n', b"JSONDecodeError"),
        ('raise SystemExit("invented stop")\n', b"SystemExit: invented stop"),
        (f'{START}pytest.exit("invented stop")\n', b"Exit: invented stop"),
        (f'{LATE}raise RuntimeError("invented")\n', b"RuntimeError: invented"),
        ('pytest.importorskip("synthetic-label")\n', b"Skipped"),
        (f'{LATE}pytest.fail("invented stop")\n', b"Failed: invented stop"),
        (
            f'{LATE}raise RuntimeError("invented") from KeyError("synthetic-label")\n',
            b"RuntimeError: invented",
        ),
    ],
    ids=["library", "exit", "pytest-exit", "late-hook", "skip", "late-fail", "cause"],
)
def test_setup_stop_is_located(checkout: Path, source: str, expected: bytes) -> None:
    with (checkout / "tests/conftest.py").open("a") as conftest:
        conftest.write(f"\n\n{source}")
    status, output = make(checkout, "test", **REUSE)
    if b"synthetic-label" in output:
        pytest.fail("Test setup exposed runtime data", pytrace=False)
    assert status != 0
    assert b"tests/conftest.py:" in output
    assert expected in output
    assert b"TESTS_INCOMPLETE" in output


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('pytest_plugins = ["synthetic_label"]\n', b"ModuleNotFoundError"),
        ("def pytest_synthetic_label() -> None:\n    pass\n", b"PluginValidationError"),
        (
            '@pytest.fixture(scope="synthetic_label")\ndef x() -> None:\n    pass\n',
            b"Failed",
        ),
    ],
    ids=["plugin", "hook", "fixture"],
)
def test_rejected_setup_is_reported(
    checkout: Path, source: str, expected: bytes
) -> None:
    with (checkout / "tests/conftest.py").open("a") as conftest:
        conftest.write(f"\n\n{source}")
    status, output = make(checkout, "test", **REUSE)
    if b"synthetic_label" in output:
        pytest.fail("Test setup exposed runtime data", pytrace=False)
    assert status != 0
    assert b"tests/: " + expected + b"\nTESTS_INCOMPLETE" in output


@pytest.mark.parametrize("code", [0, 3, 7])
@pytest.mark.parametrize("stop", ["os._exit({})", 'pytest.exit("stop", returncode={})'])
def test_early_exit_is_incomplete(measured: Path, stop: str, code: int) -> None:
    # Run after the smoke test, so only the missing end of the session can fail.
    (measured / "tests/test_last.py").write_text(
        f"import os\n\nimport pytest\n\n\ndef test_stop() -> None:\n    {stop.format(code)}\n"
    )
    status, output = make(measured, "test", **REUSE)
    assert status != 0
    assert b"tests/test_environment.py ." in output
    assert b"TESTS_INCOMPLETE" in output
    assert b"CONFIG_INVALID" not in output


@pytest.mark.parametrize("passes", [True, False])
def test_timeout_names_slow_test(measured: Path, passes: bool) -> None:
    configure(measured, "pytest.ini_options", faulthandler_timeout="0.2")
    (measured / "tests/test_slow.py").write_text(
        "import time\n\n\ndef test_slow() -> None:\n    time.sleep(0.5)\n"
        f"    assert {passes}\n"
    )
    status, output = make(measured, "test", **REUSE)
    assert (status == 0) is passes
    assert b"tests/test_slow.py:5: Timeout\n" in output
    assert b"most recent call first" not in output
    assert b"CONFIG_INVALID" not in output


def test_timeout_does_not_hide_other_diagnostics(
    capsys: pytest.CaptureFixture[str],
) -> None:
    dump = b'Timeout (0:00:01.000000)!\nThread 0x1 (most recent call first):\n  File "x", line 1 in y\n'
    result = subprocess.CompletedProcess([], 0, b"", dump + b"synthetic-label\n")
    with patch("scripts.run_tests.subprocess.run", return_value=result):
        assert run_tests() == 1
    assert capsys.readouterr() == ("CONFIG_INVALID\n", "")


def test_warning_limit_shows_warnings(measured: Path) -> None:
    configure(measured, "pytest.ini_options", max_warnings="0")
    (measured / "tests/test_warning.py").write_text(
        "import warnings\n\n\ndef test_warning() -> None:\n"
        '    warnings.warn("invented warning", stacklevel=1)\n'
    )
    status, output = make(measured, "test", **REUSE)
    assert status != 0
    assert b"UserWarning: invented warning" in output
    assert b"CONFIG_INVALID" not in output


@pytest.mark.parametrize("target", ["test", "coverage", "check"])
def test_one_time_hook_failure(measured: Path, target: str) -> None:
    with (measured / "tests/conftest.py").open("a") as conftest:
        conftest.write(
            """

def pytest_collection_modifyitems() -> None:
    from pathlib import Path

    calls = Path("calls")
    previous = calls.read_text() if calls.exists() else ""
    calls.write_text(previous + "x")
    if not previous:
        raise RuntimeError("one time failure")
"""
        )
    status, output = make(measured, target, **REUSE)
    assert status != 0
    assert b"TESTS_INCOMPLETE" in output
    assert b"RuntimeError: one time failure" in output
    assert b"CONFIG_INVALID" not in output
    assert (measured / "calls").read_text() == "x"


def test_hook_diagnostic_excludes_runtime_values(measured: Path) -> None:
    with (measured / "tests/conftest.py").open("a") as conftest:
        conftest.write(f'\n\n{HOOK}raise RuntimeError(os.environ["INVENTED_VALUE"])\n')
    status, output = make(
        measured, "coverage", **REUSE, INVENTED_VALUE="synthetic-label\nsecond line"
    )
    if b"synthetic-label" in output:
        pytest.fail("Hook diagnostic exposed runtime data", pytrace=False)
    assert status != 0
    assert b"tests/conftest.py:" in output
    assert b"RuntimeError" in output
    assert b"TESTS_INCOMPLETE" in output


def test_pytest_command_loads_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unlike python -m pytest, the command does not add the root to the path."""
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    result = subprocess.run(
        [
            Path(sys.executable).with_name("pytest"),
            *PYTEST[3:],
            "--no-cov",
            "tests/test_environment.py",
        ],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0


def test_nested_pytest_ignores_other_configuration(checkout: Path) -> None:
    name = "tests/test_privacy_policy.py"
    shutil.copyfile(ROOT / name, checkout / name)
    (checkout / "pytest.ini").write_text("[pytest]\naddopts = --synthetic-label\n")
    result = subprocess.run(
        [
            *PYTEST,
            "--no-cov",
            "-q",
            f"{name}::test_hook_index_is_untouched",
        ],
        cwd=checkout,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0


@pytest.mark.parametrize("target", ["test", "coverage", "check"])
@pytest.mark.parametrize(
    "selection", ["--cov=synthetic_missing", "--cov=app --cov synthetic_missing"]
)
def test_missing_coverage_selection(
    measured: Path, target: str, selection: str
) -> None:
    configure(measured, "pytest.ini_options", addopts=selection)
    status, output = make(measured, target, **REUSE)
    if b"synthetic_missing" in output:
        pytest.fail("Coverage exposed a module name", pytrace=False)
    assert status != 0
    assert b"CONFIG_INVALID" in output
    assert b"Application coverage:" not in output


@pytest.mark.parametrize("target", ["coverage", "check"])
def test_explicit_coverage_selection(measured: Path, target: str) -> None:
    configure(measured, "pytest.ini_options", addopts="--cov=app")
    status, output = make(measured, target, **REUSE)
    assert status == 0
    assert b"Application coverage: 1/1" in output


@pytest.mark.parametrize("critical", [True, False])
@pytest.mark.parametrize(
    ("condition", "report"),
    [
        ("value == 2:  # pragma: no cover", {}),
        ("value == 1:  # pragma: no branch", {}),
        ("value == 1:", {"partial_also": ["if value"]}),
        ("value == 1:", {"partial_branches_always": ["if value"]}),
    ],
    ids=["cover", "branch", "configured", "always"],
)
def test_critical_module_rejects_exclusions(
    measured: Path, critical: bool, condition: str, report: dict[str, list[str]]
) -> None:
    configure(measured, "coverage.report", **report)
    configure(measured, "pytest.ini_options", addopts="--cov-config=pyproject.toml")
    source = "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    import os\n\nvalue = 1\n"
    (measured / "app.py").write_text(source)
    configure(measured, "foundation", critical=["app.py"] if critical else [])
    assert make(measured, "coverage", **REUSE)[0] == 0

    with (measured / "app.py").open("a") as app:
        app.write(f"if {condition}\n    value = 1\n")
    status, output = make(measured, "coverage", **REUSE)
    assert (status != 0) is critical
    assert (b"Critical module excludes code from coverage" in output) is critical


def test_configured_limit_keeps_application_result(measured: Path) -> None:
    configure(measured, "pytest.ini_options", addopts="--cov=app")
    configure(measured, "coverage.report", fail_under=90)
    (measured / "unused.py").write_text("value = 1\n")
    status, output = make(measured, "coverage", **REUSE)
    assert status != 0
    assert b"Application coverage: 1/2" in output


def test_inherited_options_are_dropped(
    measured: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", "--cov=synthetic_missing")
    assert make(measured, "coverage", **REUSE)[0] == 0


@pytest.mark.parametrize("name", ["FORCE_COLOR", "PY_COLORS"])
def test_inherited_colors_are_dropped(
    checkout: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, "1")
    assert b"\x1b[" not in make(checkout, "test", **REUSE)[1]


def test_other_pytest_configuration_is_ignored(measured: Path) -> None:
    (measured / "pytest.ini").write_text("[pytest]\nxfail_strict = synthetic-label\n")
    (measured / "tests/test_xfail.py").write_text(
        "import pytest\n\n\n@pytest.mark.xfail\ndef test_x() -> None:\n    assert False\n"
    )
    status, output = make(measured, "coverage", **REUSE)
    if b"synthetic-label" in output:
        pytest.fail("pytest exposed configuration", pytrace=False)
    assert status == 0


def test_selected_coverage_file_is_reported(measured: Path) -> None:
    (measured / "app.py").write_text("value = 1\nif value == 2:\n    value = 3\n")
    (measured / "Été 1.toml").write_text(
        '[tool.coverage.report]\nexclude_also = ["if value"]\n'
    )
    status, output = make(measured, "coverage", **REUSE)
    assert status != 0
    assert b"Application coverage: 3/5" in output

    configure(measured, "pytest.ini_options", addopts="--cov-config='Été 1.toml'")
    status, output = make(measured, "coverage", **REUSE)
    assert status == 0
    assert b"Application coverage: 1/1" in output


def test_nested_worktree_is_ignored(checkout: Path) -> None:
    nested = checkout / ".claude" / "worktrees" / "example"
    nested.mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=nested, check=True)
    source = nested / "example.py"
    source.write_text("value=1\n")
    status, _ = make(checkout, "format", **REUSE)
    assert status == 0
    assert source.read_text() == "value=1\n"


def test_strict_type_error_is_reported(checkout: Path) -> None:
    (checkout / "scripts/example.py").write_text(
        "def untyped(value):\n    return value\n"
    )
    status, output = make(checkout, "typecheck", **REUSE)
    assert status != 0
    assert b"no-untyped-def" in output


def test_typecheck_accepts_adjacent_stub(checkout: Path) -> None:
    (checkout / "app.py").write_text("def size(x: int) -> int:\n    return x\n")
    stub = checkout / "app.pyi"
    stub.write_text("def size(x: int) -> int: ...\n")
    assert make(checkout, "typecheck", **REUSE)[0] == 0

    stub.write_text("def size(x: Missing) -> int: ...\n")
    status, output = make(checkout, "typecheck", **REUSE)
    assert status != 0
    assert b"app.pyi" in output


def test_typecheck_accepts_integration_layout(checkout: Path) -> None:
    package = checkout / "custom_components" / "example"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    (package / "core.py").write_text("value = 1\n")
    (checkout / "tests/test_core.py").write_text(
        "from custom_components.example import core\n\nassert core.value\n"
    )
    assert make(checkout, "typecheck", **REUSE)[0] == 0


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


def test_coverage_uses_git_inventory(measured: Path) -> None:
    checkout = measured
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


def test_coverage_export(
    measured: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    report = tmp_path_factory.mktemp("export") / "coverage.xml"
    # Enough covered statements to keep one module that no test imports above 90%.
    (measured / "app.py").write_text("value = 1\n" * 20)
    (measured / "unused.py").write_text("untested = 1\n")
    with (measured / "tests/test_app.py").open("a") as tests:
        # A nested run must not replace the report with its synthetic results.
        tests.write(
            "\n\ndef test_export_is_private() -> None:\n"
            "    import os\n\n"
            '    assert "COVERAGE_XML" not in os.environ\n'
        )
    status, output = make(measured, "check", **REUSE, COVERAGE_XML=str(report))
    assert status == 0, output
    assert b"Application coverage: 20/21" in output
    root = ElementTree.parse(report).getroot()
    assert {item.get("filename") for item in root.iter("class")} == {
        "app.py",
        "unused.py",
    }
    assert (root.get("lines-covered"), root.get("lines-valid")) == ("20", "21")
    assert "branches-valid" in root.attrib


@pytest.mark.parametrize("case", ["unmeasured", "empty", "threshold", "failed-test"])
def test_coverage_export_needs_measured_pass(
    checkout: Path, tmp_path_factory: pytest.TempPathFactory, case: str
) -> None:
    report = tmp_path_factory.mktemp("export") / "coverage.xml"
    report.write_text("stale")
    if case != "unmeasured":
        (checkout / "app.py").write_text("" if case == "empty" else "value = 1\n")
    if case == "failed-test":
        (checkout / "tests/test_app.py").write_text(
            "import app\n\n\ndef test_value() -> None:\n    assert app.value == 2\n"
        )
    status, _ = make(checkout, "coverage", **REUSE, COVERAGE_XML=str(report))
    assert (status == 0) is (case in ("unmeasured", "empty"))
    assert not report.exists()


def test_failed_coverage_export(measured: Path) -> None:
    missing = measured / "missing" / "coverage.xml"
    status, output = make(measured, "coverage", **REUSE, COVERAGE_XML=str(missing))
    assert status != 0
    assert b"COVERAGE_INCOMPLETE" in output
    assert str(missing).encode() not in output


def test_coverage_leaves_no_report(measured: Path) -> None:
    status, _ = make(measured, "coverage", **REUSE)
    assert status == 0
    assert not list(measured.rglob("coverage.*ml"))
