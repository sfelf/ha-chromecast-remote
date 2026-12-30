"""Publish normal pytest output only after the test tools have finished."""

import subprocess
import sys

from pytest import ExitCode

# Other pytest configuration files would take priority over the validated settings.
PYTEST = (sys.executable, "-m", "pytest", "-c", "pyproject.toml")
FINISHED = (
    ExitCode.OK,
    ExitCode.TESTS_FAILED,
    ExitCode.INTERRUPTED,
    ExitCode.NO_TESTS_COLLECTED,
)


def run_tests(*options: str, env: dict[str, str] | None = None) -> int:
    command = [*PYTEST, "tests", "--require-smoke", *options]
    # pytest-cov can emit configuration diagnostics as late as coverage teardown,
    # even on exit zero. Never forward partial output from such a run.
    result = subprocess.run(command, env=env, capture_output=True, check=False)
    if result.returncode not in FINISHED:
        # The other settings are already validated. If pytest still breaks without
        # coverage, the test code is at fault and its diagnostics are safe to show.
        result = subprocess.run(
            [*command, "--no-cov"], env=env, capture_output=True, check=False
        )
        if result.returncode not in FINISHED:
            sys.stdout.buffer.write(result.stdout + result.stderr)
            print("TESTS_INCOMPLETE")
            return 1
        print("CONFIG_INVALID")
        return 1
    if result.stderr:
        print("CONFIG_INVALID")
        return 1
    sys.stdout.buffer.write(result.stdout)
    return result.returncode


if __name__ == "__main__":
    sys.exit(run_tests())
