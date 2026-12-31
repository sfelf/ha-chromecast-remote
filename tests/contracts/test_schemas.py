"""Check each schema alone with invented messages, without fixtures or a network."""

import copy
import re
from collections.abc import Iterator
from itertools import product
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from tests.contracts.support import CONTRACTS, MAX_INTEGER, schema, valid

DEVICE = "00000000-0000-4000-8000-000000000001"
REQUEST = "00000000-0000-4000-8000-0000000000a1"
OFF = {"supported": True, "available": False, "reason": "DEVICE_OFFLINE"}
CAPABILITIES = (
    "navigation.tap",
    "navigation.long_press",
    "playback.state",
    "playback.metadata",
    "playback.position",
    "playback.seek",
)
CODES = tuple(schema("control-result")["properties"]["code"]["enum"])
RETRYABLE = {"DEVICE_OFFLINE", "STALE_BINDING", "MEDIA_CHANGED", "EXECUTION_FAILED"}
FAILED = {"DEVICE_OFFLINE", "MEDIA_CHANGED", "EXECUTION_FAILED"}

MINIMAL: dict[str, dict[str, Any]] = {
    "device-view": {
        "version": 1,
        "device_id": DEVICE,
        "generation": 1,
        "revision": 0,
        "name": "Example A",
        "links": {
            "remote": "connected",
            "adb": "not_configured",
            "cast": "not_configured",
            "companion": "not_configured",
            "audio": "not_configured",
        },
        "power": "on",
        "capabilities": {name: OFF for name in CAPABILITIES},
    },
    "control-intent": {
        "version": 1,
        "device_id": DEVICE,
        "generation": 1,
        "request_id": REQUEST,
        "action": "select",
        "arguments": {"press": "tap"},
    },
    "control-result": {
        "version": 1,
        "request_id": REQUEST,
        "outcome": "sent",
        "retryable": False,
    },
    "companion-report": {
        "version": 1,
        "kind": "playback",
        "sequence": 0,
        "sampled_at_ms": 0,
        "playback": {"state": "idle"},
    },
}


def changed(contract: str, path: str, value: object) -> dict[str, Any]:
    """Copy the minimal message with one value set at a slash-separated path."""
    message = copy.deepcopy(MINIMAL[contract])
    *parents, last = path.split("/")
    target = message
    for name in parents:
        target = target[name]
    target[last] = value
    return message


def playing(**fields: object) -> dict[str, Any]:
    playback = {"state": "playing", "session_id": "session-1", **fields}
    return changed("companion-report", "playback", playback)


def nodes(value: object) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from nodes(item)
    elif isinstance(value, list):
        for item in value:
            yield from nodes(item)


@pytest.mark.parametrize("contract", CONTRACTS)
def test_minimal_messages(contract: str) -> None:
    Draft202012Validator.check_schema(schema(contract))
    assert valid(contract, MINIMAL[contract])
    for name in MINIMAL[contract]:
        message = copy.deepcopy(MINIMAL[contract])
        del message[name]
        assert not valid(contract, message), name
        assert not valid(contract, changed(contract, name, None)), name
    assert not valid(contract, changed(contract, "surprise", 1))
    assert not valid(contract, changed(contract, "version", 2))


@pytest.mark.parametrize("contract", CONTRACTS)
def test_extension_area(contract: str) -> None:
    message = changed(contract, "extensions", {"example.future": {"any": [None]}})
    # A command has no extension area, so nothing unknown can reach dispatch.
    assert valid(contract, message) is (contract != "control-intent")
    crowded = {f"example.{index}": 1 for index in range(17)}
    assert not valid(contract, changed(contract, "extensions", crowded))


@pytest.mark.parametrize(
    ("contract", "path"),
    [
        ("device-view", "generation"),
        ("device-view", "revision"),
        ("control-intent", "generation"),
        ("companion-report", "sequence"),
        ("companion-report", "sampled_at_ms"),
    ],
)
def test_counters(contract: str, path: str) -> None:
    for value, expected in (
        (0, True),
        (MAX_INTEGER, True),
        (MAX_INTEGER + 1, False),
        (-1, False),
        (1.5, False),
        ("1", False),
        (True, False),
    ):
        assert valid(contract, changed(contract, path, value)) is expected


@pytest.mark.parametrize(
    ("contract", "path"),
    [
        ("device-view", "device_id"),
        ("control-intent", "device_id"),
        ("control-intent", "request_id"),
        ("control-result", "request_id"),
    ],
)
def test_identifiers(contract: str, path: str) -> None:
    upper = "ABCDEF00-0000-4000-8000-000000000001"
    for index, value in enumerate(
        (DEVICE + "\n", DEVICE[:-1], upper, "Example A", "192.0.2.1", 1)
    ):
        assert not valid(contract, changed(contract, path, value)), index


def test_navigation_allowlist() -> None:
    actions = ("up", "down", "left", "right", "select", "back", "home")
    for action, press in product(actions, ("tap", "long")):
        message = changed("control-intent", "action", action)
        message["arguments"] = {"press": press}
        assert valid("control-intent", message)
    unknown = ("menu", "power", "UP", "up\n", "text:example", "DPAD_UP", 1)
    for value in unknown:
        assert not valid("control-intent", changed("control-intent", "action", value))
    for name in ("repeat", "duration", "hold_secs", "service", "endpoint", "shell"):
        extra = {"press": "tap", name: 1}
        assert not valid(
            "control-intent", changed("control-intent", "arguments", extra)
        )
        assert not valid("control-intent", changed("control-intent", name, 1))
    invalid: tuple[object, ...] = ({}, {"press": "hold"}, {"press": None})
    for arguments in invalid:
        assert not valid(
            "control-intent", changed("control-intent", "arguments", arguments)
        )


def test_every_result_combination() -> None:
    accepted = 0
    outcomes = ("rejected", "sent", "confirmed", "failed", "unknown")
    for outcome, code, retryable in product(outcomes, (None, *CODES), (True, False)):
        message = {**MINIMAL["control-result"], "outcome": outcome}
        message["retryable"] = retryable
        if code is not None:
            message["code"] = code
        if outcome in ("sent", "confirmed"):
            expected = code is None and not retryable
        elif outcome == "unknown":
            expected = code == "DELIVERY_UNKNOWN" and not retryable
        elif outcome == "failed":
            expected = code in FAILED
        else:
            expected = code not in (None, "DELIVERY_UNKNOWN", "EXECUTION_FAILED") and (
                not retryable or code in RETRYABLE
            )
        assert valid("control-result", message) is expected, (outcome, code, retryable)
        accepted += expected
    assert accepted == 22


def test_every_capability_combination() -> None:
    reasons = schema("device-view")["$defs"]["capability"]["properties"]["reason"]
    for supported, available, reason in product(
        (True, False, None), (True, False), (None, *reasons["enum"])
    ):
        capability: dict[str, object] = {"supported": supported, "available": available}
        if reason is not None:
            capability["reason"] = reason
        if available:
            expected = supported is True and reason is None
        elif supported is False:
            expected = reason == "UNSUPPORTED"
        else:
            expected = reason not in (None, "UNSUPPORTED")
        message = changed("device-view", "capabilities/navigation.tap", capability)
        assert valid("device-view", message) is expected, (supported, available, reason)


def test_added_and_missing_capabilities() -> None:
    assert valid("device-view", changed("device-view", "capabilities/app.launch", OFF))
    for name in ("Upper", "with space", "line\n", ""):
        message = changed("device-view", f"capabilities/{name}", OFF)
        assert not valid("device-view", message)
    for name in CAPABILITIES:
        message = copy.deepcopy(MINIMAL["device-view"])
        del message["capabilities"][name]
        assert not valid("device-view", message), name


def test_view_playback() -> None:
    session = {"state": "paused", "session_id": "session-1"}
    for playback, expected in (
        ({"state": "idle"}, True),
        (session, True),
        ({**session, "title": "Example"}, True),
        ({**session, "position_seconds": 1.5, "sampled_at_ms": 1}, True),
        ({**session, "position_seconds": 1.5}, False),
        ({**session, "duration_seconds": -1}, False),
        ({"state": "paused"}, False),
        ({"state": "idle", "session_id": "session-1"}, False),
        ({"state": "idle", "title": "Example"}, False),
        (None, False),
    ):
        message = changed("device-view", "playback", playback)
        assert valid("device-view", message) is expected


def test_report_core_is_independent_of_optional_fields() -> None:
    message = playing(title="Example", position_seconds=5, duration_seconds=-1)
    assert not valid("companion-report", message)
    assert valid("companion-report", message, "core")
    assert valid("companion-report", "Example", "title")
    assert valid("companion-report", 5, "position_seconds")
    assert not valid("companion-report", -1, "duration_seconds")
    for core in (
        playing(device_id=DEVICE),
        playing(state="unknown"),
        playing(session_id="has space"),
        playing(session_id="session-1\n"),
        changed("companion-report", "playback", {"state": "playing"}),
        changed("companion-report", "playback", {"state": "idle", "session_id": "a"}),
        changed("companion-report", "device_id", DEVICE),
        changed("companion-report", "kind", "launcher"),
    ):
        assert not valid("companion-report", core, "core")
        assert not valid("companion-report", core)


def test_report_optional_bounds() -> None:
    limits = schema("companion-report")["$defs"]
    longest = limits["title"]["maxLength"]
    latest = limits["seconds"]["maximum"]
    for title, expected in (
        ("Été · 東京 — “100%” %0A \U0001f3ac", True),
        ("x" * longest, True),
        ("\U0001f3ac" * longest, True),
        ("x" * (longest + 1), False),
        ("", False),
        ("a\nb", False),
        ("a\n", False),
        ("a\x1b", False),
        ("a\x85", False),
        (1, False),
        (None, False),
    ):
        assert valid("companion-report", playing(title=title)) is expected
    for name in ("position_seconds", "duration_seconds"):
        for value, expected in (
            (0, True),
            (0.25, True),
            (latest, True),
            (latest + 1, False),
            (-0.001, False),
            ("1", False),
            (None, False),
        ):
            assert valid("companion-report", playing(**{name: value})) is expected
        idle = {"state": "idle", name: 1}
        assert not valid(
            "companion-report", changed("companion-report", "playback", idle)
        )


def problems(document: dict[str, Any]) -> list[str]:
    """List the uses of JSON Schema that differ between validators or need a network."""
    found = []
    for node in nodes(document):
        reference = node.get("$ref")
        if isinstance(reference, str) and not reference.startswith("#/$defs/"):
            found.append("remote reference")
        pattern = node.get("pattern")
        if isinstance(pattern, str) and re.search(r"\\[dDwWsSbB]", pattern):
            found.append("character class")
        if node.get("type") == "string" and "maxLength" not in node:
            found.append("unbounded string")
        if (
            isinstance(pattern, str)
            and pattern.endswith("$")
            and node.get("minLength", 0) != node.get("maxLength")
        ):
            found.append("line end")
        limit = node.get("const", node.get("maximum"))
        if node.get("type") == "integer" and limit not in (1, MAX_INTEGER):
            found.append("integer limit")
        if "format" in node:
            found.append("format")
    return found


def test_portable_offline_schemas() -> None:
    shared: dict[str, object] = {}
    for contract in CONTRACTS:
        document = schema(contract)
        assert document["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert problems(document) == []
        for name, definition in document["$defs"].items():
            assert shared.setdefault(name, definition) == definition, name


@pytest.mark.parametrize(
    ("node", "problem"),
    [
        ({"$ref": "https://example.invalid/schema"}, "remote reference"),
        ({"$ref": "other.schema.json"}, "remote reference"),
        ({"type": "string", "maxLength": 9, "pattern": "\\d"}, "character class"),
        ({"type": "string", "maxLength": 9, "pattern": "^a$"}, "line end"),
        ({"type": "string"}, "unbounded string"),
        ({"type": "integer"}, "integer limit"),
        ({"format": "uuid"}, "format"),
    ],
)
def test_portability_check_detects(node: dict[str, Any], problem: str) -> None:
    assert problems({"properties": {"example": [node]}}) == [problem]
