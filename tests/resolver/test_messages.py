"""Check strict parsing, report fields and safe output against the contracts."""

import copy
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from jsonschema.validators import extend

from custom_components.multi_tv_remote.diagnostics import Code, Rejection, diagnostic
from custom_components.multi_tv_remote.diagnostics import safe as redact
from custom_components.multi_tv_remote.parsing import MAX_BYTES, parse
from custom_components.multi_tv_remote.reports import MAX_INTEGER, Report, read
from tests.contracts.support import schema
from tests.resolver.support import CASES, CLOCK, FIXTURES, encode, load

CANARY = "synthetic-canary"
OPTIONAL = ("title", "position_seconds", "duration_seconds")
REPORTS = [
    name for name, case in CASES.items() if case.get("contract") == "companion-report"
]
# A schema alone counts 1.0 as an integer, but HA must not.
Strict = extend(  # type: ignore[no-untyped-call]
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _, value: type(value) is int
    ),
)


def conforms(definition: str, value: object) -> bool:
    source = {
        "$ref": f"#/$defs/{definition}",
        "$defs": schema("companion-report")["$defs"],
    }
    return bool(Strict(source).is_valid(value))


def receive(raw: bytes) -> dict[str, Any]:
    try:
        report = read(parse(raw), CLOCK)
    except Rejection as error:
        return {"decision": "rejected", "code": error.code.value}
    if report.dropped:
        return {"decision": "partial", "dropped": list(report.dropped)}
    return {"decision": "accepted"}


def test_report_case_count() -> None:
    assert len(REPORTS) == 52


@pytest.mark.parametrize("name", REPORTS)
def test_report_case(name: str) -> None:
    expected = {k: v for k, v in CASES[name]["expect"].items() if k != "schema"}
    if receive(encode(load(CASES[name]["input"]))) != expected:
        pytest.fail(f"{name}: unexpected decision", pytrace=False)


def variants() -> Iterator[dict[str, Any]]:
    """Change one value at a time, on both sides of each limit."""
    values: tuple[object, ...] = (
        *(None, True, False, 0, -1, 1, 1.0, 0.5, -0.5, "", "a", "1", [], {}),
        *(MAX_INTEGER, MAX_INTEGER + 1, 31_536_000, 31_536_000.5),
        *("a" * 128, "a" * 129, "a" * 512, "a" * 513, "a\n", "\x7f", "\x9f", "\xa0"),
        *("é", "session 1", "playing", "idle", "playback"),
        {"a" * 64: 1},
        {"a" * 65: 1},
        {"": 1},
        {str(number): 1 for number in range(16)},
        {str(number): 1 for number in range(17)},
    )
    bases = [
        load(f"companion-report/messages.json#{name}")
        for name in ("complete", "minimal-idle", "paused-100")
    ]
    for base in bases:
        for path in ((), ("playback",)):
            target = base["playback"] if path else base
            names = {*target, "extensions", "session_id", "unknown", *OPTIONAL}
            for name in sorted(names):
                for value in values:
                    changed = copy.deepcopy(base)
                    (changed["playback"] if path else changed)[name] = value
                    yield changed
                changed = copy.deepcopy(base)
                (changed["playback"] if path else changed).pop(name, None)
                yield changed


def test_reading_matches_the_schema() -> None:
    """Compare handwritten checks with the published definitions."""
    accepted = rejected = 0
    for message in variants():
        found: Report | None
        try:
            found = read(message, CLOCK)
        except Rejection:
            found = None
        # Comparing plain booleans keeps message values out of a failure.
        core = conforms("core", message)
        assert (found is not None) is core
        if found is None:
            rejected += 1
            continue
        accepted += 1
        given = message["playback"]
        fresh = CLOCK - 60_000 <= message["sampled_at_ms"] <= CLOCK + 5_000
        for name in OPTIONAL:
            expected = (
                name in given
                and given["state"] != "idle"
                and conforms(name, given[name])
            )
            if name == "position_seconds":
                expected = expected and fresh
            if name == "duration_seconds" and expected:
                expected = given[name] >= (found.playback.position_seconds or 0)
            kept = getattr(found.playback, name) is not None
            dropped, given_up = name in found.dropped, name in given and not expected
            assert kept is expected
            assert dropped is given_up
    assert accepted > 100 and rejected > 100


@pytest.mark.parametrize(
    ("sampled", "kept"),
    [(-60_001, False), (-60_000, True), (5_000, True), (5_001, False)],
)
def test_freshness_limits(sampled: int, kept: bool) -> None:
    message = load("companion-report/messages.json#complete")
    playback = read({**message, "sampled_at_ms": CLOCK + sampled}, CLOCK).playback
    assert (playback.position_seconds is not None) is kept
    assert (playback.sampled_at_ms is not None) is kept
    assert playback.title is not None


def test_message_size_limit() -> None:
    padding = MAX_BYTES - len(b'{"a":""}')
    assert parse(b'{"a":"' + b"x" * padding + b'"}')
    with pytest.raises(Rejection):
        parse(b'{"a":"' + b"x" * (padding + 1) + b'"}')


@pytest.mark.parametrize("path", sorted(FIXTURES.rglob("*.raw")), ids=lambda p: p.stem)
def test_rejections_carry_no_input(path: Path) -> None:
    try:
        parse(path.read_bytes())
    except Rejection as error:
        assert error.args == ("INVALID_MESSAGE",)
        # A chained decoding error would keep the original bytes.
        assert error.__context__ is None and error.__cause__ is None


@pytest.mark.parametrize(
    "value",
    [
        *(f"{CANARY}{end}" for end in ("\n", "\\u000a", "%0A", "%250A", "%25250A")),
        *("accepted\n", "Été · 東京", "192.0.2.1"),
        "00000000-0000-4000-8000-000000000001",
        *(-1, 1_000_000, 1.0, True, None, [CANARY]),
    ],
)
def test_diagnostics_remove_everything_else(value: object) -> None:
    before = repr(value)
    line = diagnostic("companion-report", 1, Code.INVALID_MESSAGE, value)
    assert line == "companion-report 1 INVALID_MESSAGE [removed]"
    assert redact(redact(value)) == redact(value)
    assert repr(value) == before


def test_text_is_preserved() -> None:
    for name in (
        *("unicode-title", "percent-encoded-title"),
        *("repeatedly-encoded-title", "longest-title"),
    ):
        message = load(f"companion-report/messages.json#{name}")
        report = read(parse(encode(message)), CLOCK)
        assert report.dropped == ()
        assert report.playback.title == message["playback"]["title"]


def test_debug_output_hides_content() -> None:
    message = copy.deepcopy(load("companion-report/messages.json#complete"))
    message["playback"]["title"] = CANARY
    report = read(message, CLOCK)
    assert CANARY not in f"{report!r} {report.playback!r}"
