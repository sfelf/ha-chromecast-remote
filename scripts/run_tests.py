"""Publish normal pytest output only after the test tools have finished."""

import subprocess
import sys

from pytest import ExitCode


def run_tests(*options: str, env: dict[str, str] | None = None) -> int:
    # pytest-cov can emit configuration diagnostics as late as coverage teardown,
    # even on exit zero. Never forward partial output from such a run.
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "--require-smoke", *options],
        env=env,
        capture_output=True,
        check=False,
    )
    if result.stderr or result.returncode in (
        ExitCode.INTERNAL_ERROR,
        ExitCode.USAGE_ERROR,
    ):
        print("CONFIG_INVALID")
        return 1
    if result.returncode not in (
        ExitCode.OK,
        ExitCode.TESTS_FAILED,
        ExitCode.INTERRUPTED,
        ExitCode.NO_TESTS_COLLECTED,
    ):
        print("TESTS_INCOMPLETE")
        return 1
    sys.stdout.buffer.write(result.stdout)
    return result.returncode


if __name__ == "__main__":
    sys.exit(run_tests())
