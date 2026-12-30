"""Report test failures without publishing tool configuration diagnostics."""

import os
import re
import signal
import subprocess
import sys
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from traceback import walk_tb

import pytest

# Other pytest configuration files would take priority over the validated settings.
PYTEST = (sys.executable, "-m", "pytest", "-c", "pyproject.toml")
# pytest explains these failures in its normal output.
FAILED = (
    pytest.ExitCode.TESTS_FAILED,
    pytest.ExitCode.INTERRUPTED,
    pytest.ExitCode.NO_TESTS_COLLECTED,
    pytest.ExitCode.MAX_WARNINGS_ERROR,
)
ROOT = Path.cwd()
# With faulthandler_timeout set, pytest dumps the stack of a slow test and continues.
TIMEOUT = re.compile(
    rb"Timeout \([\d:.]+\)!\n"
    rb"(?:\n|(?:Current thread|Thread) 0x[^\n]*\n|(?:  )?\.\.\.\n"
    rb'|  (?:File "[^\n]*", line \S+ in [^\n]*|<[^\n]*>)\n)+'
)
# The dump escapes other characters in the same way.
TEST_FRAME = re.compile(
    rb'  File "'
    + re.escape(f"{ROOT}/".encode("ascii", "backslashreplace"))
    + rb'(tests/[^\n]*)", line (\d+) in '
)
collecting = running = interrupted = False


def frames_in_tests(error: BaseException) -> list[tuple[Path, int, tuple[object, ...]]]:
    """List the places in the project's own test code that an error passed through."""
    places = [
        (Path(frame.f_code.co_filename), line, frame.f_code.co_consts)
        for frame, line in walk_tb(error.__traceback__)
    ]
    if isinstance(error, SyntaxError) and error.filename:
        places.append((Path(error.filename), error.lineno or 0, ()))
    return [place for place in places if place[0].is_relative_to(ROOT / "tests")]


def record_test_error(error: BaseException) -> None:
    """Keep only a diagnostic that comes from the project's own test code."""
    output = Path(os.environ["TEST_DIAGNOSTIC"])
    places = frames_in_tests(error)
    # pytest wraps the original error when a conftest import fails.
    while not places and error.__cause__:
        error = error.__cause__
        places = frames_in_tests(error)
    if output.exists() or (running and not places):
        return
    if not places:
        # The settings already passed the same startup without the test code, so
        # pytest rejected that code itself, such as an unknown hook or plugin.
        output.write_text(f"tests/: {type(error).__name__}")
        return
    # Code called by a test hook can raise the error, so use the closest test frame.
    name, line, literals = places[-1]
    diagnostic = f"{name.relative_to(ROOT)}:{line}: {type(error).__name__}"
    # Exception text can contain runtime settings or paths. Keep only a printable
    # message already present as a literal in this test function or module.
    if len(error.args) == 1:
        message = error.args[0]
        if type(message) is str and message.isprintable() and message in literals:
            diagnostic += ": " + (
                repr(message) if isinstance(error, KeyError) else message
            )
    output.write_text(diagnostic)


@contextmanager
def recording() -> Iterator[None]:
    try:
        yield
    except (
        Exception,
        SystemExit,
        pytest.fail.Exception,
        pytest.skip.Exception,
    ) as error:
        record_test_error(error)
        raise


@pytest.hookimpl(wrapper=True)
def pytest_load_initial_conftests() -> Iterator[None]:
    """Conftest import failures occur before pytest_internalerror can run."""
    with recording():
        yield


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_sessionfinish() -> Iterator[None]:
    """pytest handles an exit here itself, so it never reaches the main hook."""
    with recording():
        yield


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_cmdline_main() -> Generator[None, object, object]:
    """Cover the last hooks, then confirm that the whole session ran."""
    with recording():
        status = yield
    if not interrupted:
        Path(os.environ["TEST_DIAGNOSTIC"]).with_name("finished").touch()
    return status


@pytest.hookimpl(tryfirst=True)
def pytest_collection() -> None:
    global collecting
    collecting = True


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop() -> None:
    global running
    running = True


def pytest_keyboard_interrupt(excinfo: pytest.ExceptionInfo[BaseException]) -> None:
    global interrupted
    interrupted = True
    # Once collection starts, pytest reports the exit in its normal output.
    if not collecting:
        record_test_error(excinfo.value)


def pytest_internalerror(excinfo: pytest.ExceptionInfo[BaseException]) -> None:
    record_test_error(excinfo.value)


def slow_tests(stderr: bytes) -> list[str]:
    """Name the closest test code in each timeout dump, without the full stack."""
    frames = [TEST_FRAME.search(dump) for dump in TIMEOUT.findall(stderr)]
    return [
        f"{frame[1].decode()}:{frame[2].decode()}: Timeout" if frame else "Timeout"
        for frame in frames
    ]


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
        finished = diagnostic.with_name("finished").exists()
    if result.returncode < 0:
        reason = (
            "Aborted"
            if -result.returncode == signal.SIGABRT
            else signal.strsignal(-result.returncode)
        )
        print(f"Fatal Python error: {reason}")
        print("TESTS_INCOMPLETE")
        return 1
    # A test can end the process early with any status, even a successful one.
    expected = result.returncode in (pytest.ExitCode.OK, *FAILED)
    # Coverage can issue warnings at teardown even on exit zero.
    if TIMEOUT.sub(b"", result.stderr) or (finished and not expected):
        print("CONFIG_INVALID")
        return 1
    sys.stdout.buffer.write(result.stdout)
    for slow in slow_tests(result.stderr):
        print(slow)
    if not finished and result.returncode not in FAILED:
        print("\nTESTS_INCOMPLETE")
        return 1
    return result.returncode


if __name__ == "__main__":
    sys.exit(run_tests())
