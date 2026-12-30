import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import check_coverage
from scripts.check_coverage import evaluate, hides_code, sources


def test_discovery(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    config = tmp_path / "pyproject.toml"
    config.write_text("[tool.foundation]\ncritical = []")
    for directory in ("scripts", "tests"):
        (tmp_path / directory).mkdir()
        (tmp_path / directory / "example.py").touch()
    assert sources(tmp_path) == (set(), set())
    (tmp_path / "unused.py").write_text("value = 1")
    assert sources(tmp_path) == ({"unused.py"}, set())
    config.write_text('[tool.foundation]\ncritical = ["missing.py"]')
    with pytest.raises(ValueError):
        sources(tmp_path)


def test_missing_report(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        evaluate(tmp_path / "absent.json", {"unused.py"}, set())


def write_report(
    path: Path, hits: int, total: int, missed: int = 0, branches: int = 2
) -> None:
    summary = {
        "num_statements": total,
        "covered_lines": hits,
        "missing_lines": total - hits,
        "num_branches": branches,
        "covered_branches": branches - missed,
        "missing_branches": missed,
    }
    path.write_text(
        json.dumps(
            {
                "meta": {"branch_coverage": True},
                "files": {"app.py": {"summary": summary, "excluded_lines": []}},
            }
        )
    )


@pytest.mark.parametrize(
    ("hits", "total", "passes"),
    [
        (6, 7, False),
        (7, 8, True),
        (8, 9, True),
        (89997, 99998, False),
    ],
)
def test_threshold(tmp_path: Path, hits: int, total: int, passes: bool) -> None:
    path = tmp_path / "report.json"
    write_report(path, hits, total)
    assert evaluate(path, {"app.py"}, set()) is passes


def test_critical_branches(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    write_report(path, 20, 20, missed=1)
    assert evaluate(path, {"app.py"}, set())
    assert not evaluate(path, {"app.py"}, {"app.py"})
    write_report(path, 20, 20)
    assert evaluate(path, {"app.py"}, {"app.py"})


def test_critical_statements_without_branches(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    write_report(path, 39, 40, branches=0)
    assert evaluate(path, {"app.py"}, set())
    assert not evaluate(path, {"app.py"}, {"app.py"})
    write_report(path, 40, 40, branches=0)
    assert evaluate(path, {"app.py"}, {"app.py"})


@pytest.mark.parametrize(
    ("source", "excluded", "hidden"),
    [
        ("if x:  # pragma: no cover\n    y = 1\n", [1, 2], True),
        ("if TYPE_CHECKING:\n    import os\n\n# note\n", [1, 2, 3, 4], False),
        ("if typing.TYPE_CHECKING:\n    import os\n", [1, 2], False),
        ("if TYPE_CHECKING:\n    x = 1\nelse:\n    x = 2\n", [1, 2, 4], True),
        ("if not TYPE_CHECKING:\n    x = 1\n", [1, 2], True),
    ],
    ids=["pragma", "types", "qualified", "else", "negated"],
)
def test_critical_exclusions(
    tmp_path: Path, source: str, excluded: list[int], hidden: bool
) -> None:
    path = tmp_path / "app.py"
    path.write_text(source)
    assert hides_code(path, excluded) is hidden


def test_incomplete_evidence(tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    report.write_text("{")
    with pytest.raises(ValueError):
        evaluate(report, {"app.py"}, set())
    write_report(report, 3, 2)
    with pytest.raises(ValueError):
        evaluate(report, {"app.py"}, set())
    write_report(report, 2, 2)
    with pytest.raises(ValueError):
        evaluate(report, {"app.py", "other.py"}, set())
    with pytest.raises(ValueError):
        evaluate(report, {"app.py"}, {"other.py"})
    report.write_text(report.read_text().replace("true", "false"))
    with pytest.raises(ValueError):
        evaluate(report, {"app.py"}, set())


@pytest.mark.parametrize(
    ("addopts", "env_options", "expected"),
    [
        ("--cov-config=custom.toml", "", ["--cov"]),
        ("--cov app", "", []),
        (["--cov=app"], "--cov-reset", ["--cov"]),
        ("--cov-reset", "--cov=other", []),
        ("", "--cov=other", []),
    ],
)
def test_coverage_options(
    monkeypatch: pytest.MonkeyPatch,
    addopts: str | list[str],
    env_options: str,
    expected: list[str],
) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", env_options)
    with patch.object(
        check_coverage, "settings", return_value={"pytest": {"addopts": addopts}}
    ):
        assert check_coverage.coverage_options() == expected


def test_interruption_and_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(check_coverage, "sources", lambda root: ({"app.py"}, set()))
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\n")
    write_report(tmp_path / "coverage.json", 1, 1)
    with patch("scripts.check_coverage.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], -15, b"", b"")
        assert check_coverage.main() == 1
        run.assert_called_once()
        run.return_value.returncode = 0
        assert check_coverage.main() == 1  # No fresh report.

        def complete(
            command: list[str], env: dict[str, str], **kwargs: object
        ) -> subprocess.CompletedProcess[bytes]:
            if "json" in command:
                assert "--rcfile=selected.toml" in command
                write_report(Path(command[command.index("-o") + 1]), 1, 1)
            else:
                selected = Path(env["COVERAGE_FILE"]).with_name("selected")
                selected.write_text("selected.toml")
                Path(env["TEST_DIAGNOSTIC"]).with_name("finished").touch()
            return subprocess.CompletedProcess(command, 0, b"", b"")

        run.side_effect = complete
        assert check_coverage.main() == 0
        assert {p.name for p in tmp_path.iterdir()} == {
            "coverage.json",
            "pyproject.toml",
        }
