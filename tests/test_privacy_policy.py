import gzip
import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import check_privacy
from scripts.run_tests import PYTEST


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    return tmp_path


@pytest.mark.parametrize(
    "name",
    [
        "inner/secrets.yaml",
        "nested/.storage/state",
        "nested/pairing.KEY",
        "nested/.env.local",
        "nested/capture.pcapng",
        "key.jks",
        "signing.PFX",
        "inner%2fconfiguration.yaml",
        "%252eenv",
        r"\u002eenv",
        "x\nvalue",
        r"x\nvalue",
        r"x\x0avalue",
        r"x\u000avalue",
        "x%0avalue",
        "x%250avalue",
        "x%255cu000avalue",
    ],
    ids=lambda _: "unsafe",
)
def test_unsafe_names(name: str) -> None:
    assert check_privacy.prohibited(name)


def test_forced_ignored_file(repo: Path) -> None:
    (repo / ".gitignore").write_text("*.key\n")
    (repo / "empty.key").touch()
    subprocess.run(["git", "add", "-f", "empty.key"], check=True)
    assert check_privacy.scan(repo) == "PROHIBITED_FILE"


def test_original_bytes(repo: Path) -> None:
    content = "Été — Vol. 2! 100% 日本語\nC:\\new\\track.mp3\n/music/Side A\n".encode()
    path = repo / "Mix 100% (A+B) – café.txt"
    path.write_bytes(content)
    assert check_privacy.scan(repo) == "PRIVACY_OK"
    assert path.read_bytes() == content


@pytest.mark.parametrize(
    "content",
    [gzip.compress(b"synthetic"), b"%PDF-1.7\nsynthetic\n"],
    ids=["gzip", "pdf"],
)
def test_skipped_content_is_incomplete(repo: Path, content: bytes) -> None:
    (repo / "sample").write_bytes(content)
    assert check_privacy.scan(repo) == "SCAN_INCOMPLETE"


@pytest.mark.parametrize("position", [0, 6, 12])
def test_every_file_is_checked(repo: Path, position: int) -> None:
    for number in range(13):
        content = b"%PDF-1.7\nsynthetic\n" if number == position else b"synthetic\n"
        (repo / f"file{number:02}").write_bytes(content)
    assert check_privacy.scan(repo) == "SCAN_INCOMPLETE"


def test_complete_scan(repo: Path) -> None:
    (repo / "empty.py").touch()
    (repo / "large.txt").write_bytes(b"synthetic " * 30_000)
    assert check_privacy.scan(repo) == "PRIVACY_OK"


def test_hook_index_is_untouched(repo: Path) -> None:
    (repo / "staged").touch()
    subprocess.run(["git", "add", "staged"], check=True)
    index = repo / ".git" / "index"
    before = index.read_bytes()
    root = Path(__file__).resolve().parents[1]
    subprocess.run(
        [
            *PYTEST,
            "--no-cov",
            "-q",
            "tests/test_privacy_policy.py::test_forced_ignored_file",
        ],
        cwd=root,
        env=dict(os.environ, GIT_DIR=str(repo / ".git"), GIT_INDEX_FILE=str(index)),
        capture_output=True,
        check=True,
    )
    assert index.read_bytes() == before


def test_reject_link(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / "link").symlink_to(repo.parent)
    assert check_privacy.main() == 1
    assert capsys.readouterr() == ("SCAN_INCOMPLETE\n", "")


def test_reject_special_file(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (repo / "input").touch()
    subprocess.run(["git", "add", "input"], check=True)
    (repo / "input").unlink()
    os.mkfifo(repo / "input")
    assert check_privacy.main() == 1
    assert capsys.readouterr() == ("SCAN_INCOMPLETE\n", "")


@pytest.mark.parametrize("code", [0, 1, -15, 12, 99])
def test_no_scanner_output_escapes(
    repo: Path, capsys: pytest.CaptureFixture[str], code: int
) -> None:
    canary = b"private-value\nsecond line"
    (repo / "private-name").write_bytes(canary)
    result = subprocess.CompletedProcess(["scanner"], code, canary, canary)
    expected = "SECRET_DETECTED" if code == 12 else "SCAN_INCOMPLETE"
    with (
        patch.object(check_privacy, "inventory", return_value={"private-name"}),
        patch("subprocess.run", return_value=result),
    ):
        for _ in range(2):
            assert check_privacy.main() == 1
            output = capsys.readouterr()
            assert output == (expected + "\n", "")
            assert canary.splitlines()[0].decode() not in repr(output)
            assert "private-name" not in json.dumps(output)


@pytest.mark.parametrize(
    "failure", [FileNotFoundError, KeyboardInterrupt, TimeoutError]
)
def test_scanner_failure(
    repo: Path, capsys: pytest.CaptureFixture[str], failure: type[BaseException]
) -> None:
    (repo / "input").touch()
    with (
        patch.object(check_privacy, "inventory", return_value={"input"}),
        patch("subprocess.run", side_effect=failure("private-value\nsecond line")),
    ):
        assert check_privacy.main() == 1
        assert capsys.readouterr() == ("SCAN_INCOMPLETE\n", "")
