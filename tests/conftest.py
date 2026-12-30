"""Require the smoke test in full verification, while allowing focused pytest runs."""

import pytest

SMOKE = "tests/test_environment.py::test_schema_validation"
smoke_passed = False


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
