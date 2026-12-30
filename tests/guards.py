"""Isolate Git and require the smoke test in full verification, not focused runs."""

import os

import pytest

SMOKE = "tests/test_environment.py::test_schema_validation"
smoke_passed = False


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep disposable repositories away from the index a Git hook exports."""
    for name in list(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--require-smoke", action="store_true")


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    global smoke_passed
    if report.nodeid == SMOKE and report.when == "call":
        smoke_passed = report.passed and not hasattr(report, "wasxfail")


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    if session.config.getoption("--require-smoke") and not smoke_passed:
        print("Required schema smoke test did not pass")
        session.exitstatus = exitstatus or pytest.ExitCode.TESTS_FAILED
