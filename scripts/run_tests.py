"""Report test failures without publishing tool configuration diagnostics."""

import os
import signal
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

# Other pytest configuration files would take priority over the validated settings.
PYTEST = (sys.executable, "-m", "pytest", "-c", "pyproject.toml")
FINISHED = (
    pytest.ExitCode.OK,
    pytest.ExitCode.TESTS_FAILED,
    pytest.ExitCode.INTERRUPTED,
    pytest.ExitCode.NO_TESTS_COLLECTED,
)


def record_test_error(error: BaseException) -> None:
    """Keep only a diagnostic originating in the project's own test code."""
    frame = error.__traceback__
    if frame is None:
        return
    while frame.tb_next:
        frame = frame.tb_next
    name = Path(frame.tb_frame.f_code.co_filename)
    line = frame.tb_lineno
    if isinstance(error, SyntaxError) and error.filename:
        name = Path(error.filename)
        line = error.lineno or line
    if not name.is_relative_to(Path.cwd() / "tests"):
        return
    location = name.relative_to(Path.cwd())
    diagnostic = f"{location}:{line}: {type(error).__name__}"
    # Exception text can contain runtime settings or paths. Keep only a printable
    # message already present as a literal in this test function or module.
    if len(error.args) == 1:
        message = error.args[0]
        if (
            type(message) is str
            and message.isprintable()
            and message in frame.tb_frame.f_code.co_consts
        ):
            diagnostic += ": " + (
                repr(message) if isinstance(error, KeyError) else message
            )
    Path(os.environ["TEST_DIAGNOSTIC"]).write_text(diagnostic)


@pytest.hookimpl(wrapper=True)
def pytest_load_initial_conftests() -> Iterator[None]:
    """Conftest import failures occur before pytest_internalerror can run."""
    try:
        yield
    except Exception as error:
        record_test_error(error.__cause__ or error)
        raise


def pytest_internalerror(excinfo: pytest.ExceptionInfo[BaseException]) -> None:
    record_test_error(excinfo.value)


def run_tests(*options: str, env: dict[str, str] | None = None) -> int:
    command = [*PYTEST, "-p", "scripts.run_tests", "tests", "--require-smoke", *options]
    # A retry can lose a one-time failure or echo a persistent settings error.
    # Keep the original diagnostic separate from both untrusted output streams.
    with TemporaryDirectory() as directory:
        diagnostic = Path(directory) / "error"
        child = dict(
            os.environ if env is None else env, TEST_DIAGNOSTIC=str(diagnostic)
        )
        result = subprocess.run(command, env=child, capture_output=True, check=False)
        if diagnostic.exists():
            print(diagnostic.read_text())
            print("TESTS_INCOMPLETE")
            return 1
    if result.returncode < 0:
        reason = (
            "Aborted"
            if -result.returncode == signal.SIGABRT
            else signal.strsignal(-result.returncode)
        )
        print(f"Fatal Python error: {reason}")
        print("TESTS_INCOMPLETE")
        return 1
    # Coverage can issue warnings at teardown even on exit zero.
    if result.returncode not in FINISHED or result.stderr:
        print("CONFIG_INVALID")
        return 1
    sys.stdout.buffer.write(result.stdout)
    return result.returncode


if __name__ == "__main__":
    sys.exit(run_tests())
