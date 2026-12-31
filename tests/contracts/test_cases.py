"""Verify the shared cases, their index and what a failure is allowed to say."""

import copy
import json
import random
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts.inventory import inventory
from tests.contracts import model
from tests.contracts.replay import FIXTURES, differences, document, index, load
from tests.contracts.support import CONTRACTS, ROOT, valid

INDEX = index()
CASES = {case["id"]: case for case in INDEX["cases"]}
CLOCK = INDEX["clock_ms"]
CONSUMERS = {"ha", "dashboard", "companion"}
REPOSITORY = ROOT.parents[1]
CANARY = "synthetic-canary"
# Forms that a browser's or a producer's standard parser cannot notice.
ONLY_HA = ("duplicate", "fractional", "exponent", "too-long")


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("Contract checks must stay offline")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.mark.parametrize("name", CASES)
def test_case(name: str) -> None:
    if found := differences(CASES[name], CLOCK):
        pytest.fail(f"{name}: {', '.join(found)}", pytrace=False)


def references(value: object) -> set[str]:
    """Collect every fixture reference, including those inside scenarios."""
    if isinstance(value, dict):
        return set().union(*map(references, value.values()), set())
    if isinstance(value, list):
        return set().union(*map(references, value), set())
    if isinstance(value, str) and re.fullmatch(r"[\w/-]+\.(json(#.+)?|raw)", value):
        return {value}
    return set()


def published(root: Path) -> set[str]:
    """List every fixture by the reference that should use it."""
    names = set()
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.suffix == ".raw" or name == "scenarios/initial-state.json":
            names.add(name)
        elif path.is_file():
            loaded = json.loads(path.read_text("utf-8"))
            names |= {f"{name}#{item}" for item in loaded}
    return names


def index_problems(cases: list[dict[str, Any]], fixtures: set[str]) -> list[str]:
    found = []
    ids = [case["id"] for case in cases]
    if len(set(ids)) != len(ids):
        found.append("duplicate id")
    if not all(re.fullmatch(r"[a-z0-9-]+(/[a-z0-9-]+)+", name) for name in ids):
        found.append("unsafe id")
    if any(
        not case["consumers"] or set(case["consumers"]) - CONSUMERS for case in cases
    ):
        found.append("unknown consumer")
    used = references(cases)
    scenarios = [name for name in used & fixtures if name.startswith("scenarios/")]
    used |= references([load(name) for name in scenarios if "#" in name])
    if used - fixtures:
        found.append("missing fixture")
    if fixtures - used:
        found.append("unused fixture")
    return found


def test_index() -> None:
    fixtures = published(FIXTURES)
    assert index_problems(INDEX["cases"], fixtures) == []
    assert {case.get("contract") for case in CASES.values()} == {*CONTRACTS, None}

    def broken(**change: object) -> list[dict[str, Any]]:
        return [{**INDEX["cases"][0], **change}, *INDEX["cases"][1:]]

    repeated = [*INDEX["cases"], INDEX["cases"][0]]
    assert index_problems(repeated, fixtures) == ["duplicate id"]
    assert index_problems(broken(id="Bad\nid"), fixtures) == ["unsafe id"]
    assert index_problems(broken(consumers=["tv"]), fixtures) == ["unknown consumer"]
    assert index_problems(broken(consumers=[]), fixtures) == ["unknown consumer"]
    assert "missing fixture" in index_problems(broken(input="none.raw"), fixtures)
    assert index_problems(INDEX["cases"], {*fixtures, "a.raw"}) == ["unused fixture"]


def test_consumers_can_detect_their_cases() -> None:
    for name, case in CASES.items():
        if case["kind"] == "raw" and any(form in name for form in ONLY_HA):
            assert case["consumers"] == ["ha"], name


def test_raw_fixtures_keep_their_bytes() -> None:
    paths = [path.relative_to(REPOSITORY) for path in FIXTURES.rglob("*.raw")]
    result = subprocess.run(
        ["git", "check-attr", "text", "--", *map(str, paths)],
        cwd=REPOSITORY,
        capture_output=True,
        check=True,
        text=True,
    )
    assert len(result.stdout.splitlines()) == len(paths) > 0
    assert all(line.endswith(": text: unset") for line in result.stdout.splitlines())
    assert b"\r\n" in load("companion-report/line-endings.raw")


def test_scenario_messages_from_producers_are_valid() -> None:
    """HA's own views and results, and the dashboard's intents, must be valid."""
    for name, case in CASES.items():
        if case["kind"] != "scenario":
            continue
        for step in load(case["input"]):
            expected = step["expect"]
            for result in expected.get("results", []):
                assert valid("control-result", result), name
            for intent in expected.get("intents", []):
                assert valid("control-intent", intent), name
            if "view" in expected:
                assert valid("device-view", load(expected["view"])), name


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_any_order(seed: int) -> None:
    names = list(CASES)
    random.Random(seed).shuffle(names)
    before = copy.deepcopy(document("scenarios/initial-state.json"))
    assert [name for name in names if differences(CASES[name], CLOCK)] == []
    # A case that changed the shared starting state would affect the next one.
    assert document("scenarios/initial-state.json") == before


def altered(value: object) -> object:
    if isinstance(value, dict):
        return {**value, "/altered": 1}
    if isinstance(value, list):
        return [*value, "altered"]
    return "device-view/messages.json#full" if "#" in str(value) else "altered"


def test_every_wrong_expectation_is_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    kinds = set()
    for case in CASES.values():
        if case["kind"] != "scenario":
            for name, value in case["expect"].items():
                wrong = {**case, "expect": {**case["expect"], name: altered(value)}}
                assert differences(wrong, CLOCK) == [f"step 0: {name}"]
                kinds.add(name)
            continue
        steps = load(case["input"])
        for number, step in enumerate(steps):
            for name, value in step["expect"].items():
                changed = copy.deepcopy(steps)
                changed[number]["expect"][name] = altered(value)
                if changed == steps:
                    continue
                path, _, key = case["input"].partition("#")
                with monkeypatch.context() as patch:
                    patch.setitem(document(path), key, changed)
                    assert differences(case, CLOCK) == [f"step {number}: {name}"]
                kinds.add(name)
    assert kinds == {
        *("schema", "decision", "code", "dropped", "changes", "results"),
        *("dispatches", "intents", "view", "presentation"),
    }


def test_other_devices_never_change() -> None:
    """Expect changes only for the event's own device or its paired source.

    Moving an installation may also change the device that it leaves.
    """
    for name, case in CASES.items():
        if case["kind"] != "scenario":
            continue
        sources = document(case["initial"])["sources"]
        pairings = {source: pairing["device"] for source, pairing in sources.items()}
        for step in load(case["input"]):
            touched = {
                path.split("/")[2]
                for path in step["expect"].get("changes", {})
                if path.startswith("/devices/")
            }
            if step["event"] in ("restore", "replace"):
                continue
            allowed = {step.get("device")}
            if step["event"] in ("report", "unpair", "pair"):
                allowed.add(pairings.get(step["source"]))
            if step["event"] == "pair":
                pairings[step["source"]] = step["device"]
            assert touched <= allowed, name
            assert len(step["expect"].get("dispatches", [])) <= 1, name


def test_failures_hide_fixture_values(tmp_path: Path) -> None:
    """Run pytest on a disposable copy whose fixtures are wrong and unsafe."""
    for name in ("contracts", "tests/contracts", "scripts"):
        shutil.copytree(
            REPOSITORY / name,
            tmp_path / name,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    (tmp_path / "tests/__init__.py").touch()
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    messages = tmp_path / "contracts/v1/fixtures/companion-report/messages.json"
    loaded = json.loads(messages.read_text("utf-8"))
    title = f"{CANARY}\x1b[31m\n%0A%250A"
    loaded["complete"]["playback"]["title"] = title
    loaded["sequence-100"]["playback"]["title"] = title
    # Not an object, so the model itself also raises an unexpected error.
    loaded["paused-100"]["playback"] = [title]
    messages.write_text(json.dumps(loaded), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-c", "pytest.ini", "-q", "-l"]
        + ["tests/contracts/test_cases.py::test_case", "-p", "no:cacheprovider"],
        cwd=tmp_path,
        capture_output=True,
        check=False,
        text=True,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 1
    assert "companion-report/complete: step 0: decision, step 0: dropped" in output
    assert "scenario/reports/order: step 0: " in output
    assert CANARY not in output
    assert "\x1b[31m" not in output
    assert all(line.isprintable() for line in output.splitlines())


@pytest.mark.parametrize(
    "value",
    [
        f"{CANARY}\n",
        f"{CANARY}\\u000a",
        f"{CANARY}%0A",
        f"{CANARY}%250A",
        f"{CANARY}%25250A",
        "accepted\n",
        "Été · 東京",
        "00000000-0000-4000-8000-000000000001",
        "192.0.2.1",
        -1,
        1893456000000,
        True,
        None,
        [CANARY],
    ],
)
def test_diagnostics(value: object) -> None:
    before = repr(value)
    line = model.diagnostic("control-intent", 1, "rejected", "INVALID_MESSAGE", value)
    assert line == "control-intent 1 rejected INVALID_MESSAGE [removed]"
    assert line.isprintable()
    assert model.redact(model.redact(value)) == model.redact(value)
    assert repr(value) == before


@pytest.mark.parametrize("path", sorted(FIXTURES.rglob("*.raw")), ids=lambda p: p.stem)
def test_rejections_carry_no_input(path: Path) -> None:
    try:
        model.parse(path.read_bytes())
    except model.Rejection as error:
        # A chained decoding error would keep the original bytes.
        assert error.args == ("INVALID_MESSAGE",)
        assert error.__suppress_context__ or error.__context__ is None


def test_valid_text_is_preserved() -> None:
    for name in (
        "unicode-title",
        "percent-encoded-title",
        "repeatedly-encoded-title",
        "longest-title",
    ):
        message = load(f"companion-report/messages.json#{name}")
        kept, dropped = model.accept_playback(message, CLOCK)
        assert dropped == []
        assert kept["title"] == message["playback"]["title"]


def test_consumers_do_not_import_the_model() -> None:
    use = re.compile(r"tests[./]contracts|from tests\b|import tests\b")
    names = [
        name
        for name in inventory(REPOSITORY)
        if name.endswith((".py", ".pyi")) and not name.startswith("tests/")
    ]
    assert names
    for name in names:
        assert not use.search((REPOSITORY / name).read_text("utf-8")), name
    assert use.search("from tests.contracts.model import World")
