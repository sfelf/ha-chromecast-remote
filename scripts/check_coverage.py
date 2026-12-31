"""Require evidence for every production Python file, including unused modules."""

import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tokenize
import tomllib
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

import coverage
import pytest

from scripts.check_config import settings
from scripts.inventory import inventory
from scripts.run_tests import run_tests


def pytest_configure(config: pytest.Config) -> None:
    """Record the settings file pytest-cov uses, so the report reads the same one."""
    selected = Path(os.environ["COVERAGE_FILE"]).with_name("selected")
    selected.write_text(config.getoption("--cov-config"))


def sources(root: Path) -> tuple[set[str], set[str]]:
    files = {
        name
        for name in inventory(root)
        if name.endswith(".py") and not name.startswith(("tests/", "scripts/"))
    }
    with (root / "pyproject.toml").open("rb") as config:
        paths = tomllib.load(config)["tool"]["foundation"]["critical"]
    if not isinstance(paths, list) or any(
        not isinstance(path, str) or path not in files for path in paths
    ):
        raise ValueError("Invalid critical module")
    return files, set(paths)


def counts(
    summary: dict[str, int], total: str, hits: str, misses: str
) -> tuple[int, int]:
    size, covered, missed = summary[total], summary[hits], summary[misses]
    if (
        any(type(n) is not int or n < 0 for n in (size, covered, missed))
        or covered + missed != size
    ):
        raise ValueError("Invalid counts")
    return covered, size


def partial_branches(config: str) -> list[str]:
    """List the patterns, such as a pragma, that stop coverage reporting a branch."""
    always = "report:partial_branches_always"
    report = coverage.Coverage(config_file=config, data_file=None)
    default = coverage.Coverage(config_file=False, data_file=None).get_option(always)
    patterns, constant = (
        report.get_option("report:partial_branches"),
        report.get_option(always),
    )
    if not (
        isinstance(patterns, list)
        and isinstance(constant, list)
        and isinstance(default, list)
    ):
        raise TypeError("Invalid branch patterns")
    # The defaults cover only constant conditions, which have no second branch.
    return patterns + [pattern for pattern in constant if pattern not in default]


def hides_code(path: Path, excluded: list[int], partial: Sequence[str] = ()) -> bool:
    """Find code that can run but is left out, so not an if TYPE_CHECKING block."""
    if not excluded and not partial:
        return False
    with tokenize.open(path) as file:
        source = file.read()
    if any(re.search(pattern, source, re.MULTILINE) for pattern in partial):
        return True
    allowed: set[int] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.If) and ast.unparse(node.test) in (
            "TYPE_CHECKING",
            "typing.TYPE_CHECKING",
        ):
            # An else branch runs, so it is not part of the allowed block.
            allowed.update(range(node.lineno, (node.body[-1].end_lineno or 0) + 1))
    # Coverage also lists the blank and comment lines around an excluded block.
    lines = [line.strip() for line in source.split("\n")]
    return any(
        lines[number - 1] and not lines[number - 1].startswith("#")
        for number in set(excluded) - allowed
    )


def evaluate(
    report: Path, files: set[str], critical: set[str], partial: Sequence[str] = ()
) -> bool:
    data = json.loads(report.read_bytes())
    if (
        data["meta"]["branch_coverage"] is not True
        or not isinstance(data["files"], dict)
        or set(data["files"]) != files
        or not critical <= files
    ):
        raise ValueError("Incomplete report")

    hits = total = 0
    missed_critical = excluded_critical = False
    for name in files:
        summary = data["files"][name]["summary"]
        lines, statements = counts(
            summary, "num_statements", "covered_lines", "missing_lines"
        )
        taken, branches = counts(
            summary, "num_branches", "covered_branches", "missing_branches"
        )
        hits += lines + taken
        total += statements + branches
        if name in critical:
            if not branches:
                print("Critical module has no branches")
            # Straight-line code has no branches, so require its statements too.
            missed_critical |= taken != branches or lines != statements
            excluded_critical |= hides_code(
                Path(name), data["files"][name]["excluded_lines"], partial
            )

    if total:
        print(f"Application coverage: {hits}/{total} ({100 * hits / total:.2f}%)")
    else:
        print("Application coverage: unmeasured")
    below_target = 10 * hits < 9 * total
    if below_target:
        print("Application coverage below 90% before rounding")
    if missed_critical:
        print("Missing critical branches or statements")
    if excluded_critical:
        print("Critical module excludes code from coverage")
    return not (below_target or missed_critical or excluded_critical)


def coverage_options() -> list[str]:
    """A bare --cov would cancel every explicit package supplied in addopts."""
    table = settings().get("pytest", {})
    value = table.get("ini_options", table).get("addopts", [])
    args = shlex.split(value) if isinstance(value, str) else list(value)
    args.extend(shlex.split(os.environ.get("PYTEST_ADDOPTS", "")))
    for arg in reversed(args):
        if arg == "--cov-reset":
            break
        if arg == "--cov" or arg.startswith("--cov="):
            return []
    return ["--cov"]


def write_coverage(
    kind: str, output: Path, config: str, files: set[str], env: dict[str, str]
) -> bool:
    """Write one report from this run's data, or fail if coverage has a warning."""
    # Explicit report inputs count unused modules without walking ignored trees.
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            kind,
            "--quiet",
            # The policy decides, so a configured limit must not hide it.
            "--fail-under=0",
            f"--rcfile={config}",
            "-o",
            str(output),
            "--",
            *sorted(files),
        ],
        env=env,
        capture_output=True,
        check=True,
    )
    if result.stderr:
        print("CONFIG_INVALID")
    return not result.stderr


def verify() -> bool:
    # CI publishes this file, so an earlier run must not leave one behind.
    export = os.environ.get("COVERAGE_XML")
    if export:
        Path(export).unlink(missing_ok=True)
    files, critical = sources(Path.cwd())
    options = ["-q"]
    with TemporaryDirectory() as directory:
        # Keep both raw data and the report unique to this run.
        env = dict(os.environ, COVERAGE_FILE=str(Path(directory) / ".coverage"))
        # Tests run these checks on synthetic projects, which must not be exported.
        env.pop("COVERAGE_XML", None)
        if files:
            options.extend([*coverage_options(), "--cov-branch", "--cov-report="])
            options.extend(["-p", "scripts.check_coverage"])
        if run_tests(*options, env=env):
            return False
        if not files:
            print("Application coverage: unmeasured")
            return True
        report = Path(directory) / "coverage.json"
        selected = (Path(directory) / "selected").read_text()
        if not write_coverage("json", report, selected, files, env):
            return False
        partial = partial_branches(selected) if critical else []
        if not evaluate(report, files, critical, partial):
            return False
        measured = any(
            data["summary"]["num_statements"]
            for data in json.loads(report.read_bytes())["files"].values()
        )
        if export and measured:
            xml = Path(directory) / "coverage.xml"
            if not write_coverage("xml", xml, selected, files, env):
                return False
            shutil.copyfile(xml, export)
        return True


def main() -> int:
    try:
        return 0 if verify() else 1
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
        RecursionError,
    ):
        print("COVERAGE_INCOMPLETE")
        return 1


if __name__ == "__main__":
    sys.exit(main())
