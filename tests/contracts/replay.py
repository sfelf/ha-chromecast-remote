"""Load the shared cases and compare them with the reference model."""

import json
from collections.abc import Iterator
from functools import cache
from typing import Any

from tests.contracts.model import World, receive, same
from tests.contracts.support import ROOT, valid

FIXTURES = ROOT / "fixtures"
Case = dict[str, Any]


@cache
def document(path: str) -> Any:
    return json.loads((FIXTURES / path).read_text("utf-8"))


def load(reference: str) -> Any:
    """Read `file.json#name` as JSON and any other path as exact bytes."""
    path, _, name = reference.partition("#")
    return document(path)[name] if name else (FIXTURES / path).read_bytes()


def index() -> Case:
    loaded: Case = json.loads((ROOT / "cases.json").read_text("utf-8"))
    return loaded


def encode(message: object) -> bytes:
    if isinstance(message, bytes):
        return message
    return json.dumps(message, ensure_ascii=False).encode("utf-8")


def outcomes(case: Case, clock_ms: int) -> Iterator[tuple[int, Case, Case]]:
    """Yield the step number with the found and the expected outcome."""
    source = load(case["input"])
    if case["kind"] != "scenario":
        found = receive(case["contract"], encode(source), clock_ms)
        if case["kind"] == "message":
            accepted = valid(case["contract"], source)
            found["schema"] = "valid" if accepted else "invalid"
        yield 0, found, case["expect"]
        return
    world = World(document(case["initial"]), clock_ms)
    for number, original in enumerate(source):
        step, expected = dict(original), dict(original["expect"])
        if "input" in step:
            message = load(step["input"])
            step.update(raw=encode(message), message=message)
        if "inputs" in step:
            step["messages"] = [load(reference) for reference in step["inputs"]]
        if "view" in expected:
            expected["view"] = load(expected["view"])
        yield number, world.apply(step), expected


def differences(case: Case, clock_ms: int) -> list[str]:
    """Name only the step and the kind of result, never a fixture value."""
    found = []
    try:
        for number, actual, expected in outcomes(case, clock_ms):
            found += [
                f"step {number}: {name}"
                for name in sorted(actual.keys() | expected.keys())
                if not same(actual.get(name), expected.get(name))
            ]
    except Exception:  # noqa: BLE001 - its text could contain a fixture value
        found.append("could not run")
    return found
