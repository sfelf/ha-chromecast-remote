"""Read one Companion Report. The caller decides its source and order."""

import re
from dataclasses import dataclass
from typing import Any

from .diagnostics import Code, Rejection

VERSION = 1
MAX_INTEGER = 2**53 - 1
MAX_SECONDS = 31_536_000
OLDEST_MS = 60_000
FUTURE_MS = 5_000
IDLE = "idle"
STATES = ("playing", "paused", "buffering", IDLE)
CORE = {"version", "kind", "sequence", "sampled_at_ms", "playback"}
OPTIONAL = {"title", "position_seconds", "duration_seconds"}

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_SESSION = re.compile(r"[A-Za-z0-9._-]{1,128}")


@dataclass(frozen=True, repr=False)
class Playback:
    """Accepted playback details. None means the value is unknown."""

    state: str
    session_id: str | None = None
    title: str | None = None
    position_seconds: float | None = None
    duration_seconds: float | None = None
    sampled_at_ms: int | None = None

    def message(self) -> dict[str, Any]:
        """Return the fields of a Device View, without unknown values."""
        return {name: value for name, value in vars(self).items() if value is not None}


@dataclass(frozen=True, repr=False)
class Report:
    """A report with a valid core and only its valid optional fields."""

    sequence: int
    playback: Playback
    dropped: tuple[str, ...]


def is_counter(value: object) -> bool:
    """Accept whole numbers only. True and 1.0 are not counters."""
    return type(value) is int and 0 <= value <= MAX_INTEGER


def is_text(value: object) -> bool:
    """Check a title or a device name."""
    return (
        isinstance(value, str) and 1 <= len(value) <= 512 and not _CONTROL.search(value)
    )


def _is_seconds(value: object) -> bool:
    return type(value) in (int, float) and 0 <= value <= MAX_SECONDS  # type: ignore[operator]


def _is_extensions(value: object) -> bool:
    return (
        isinstance(value, dict)
        and len(value) <= 16
        and all(1 <= len(name) <= 64 for name in value)
    )


def _is_core_playback(value: object) -> bool:
    """Check the state and media session, and refuse unknown fields."""
    if not isinstance(value, dict) or value.get("state") not in STATES:
        return False
    if value["state"] == IDLE:
        return value.keys() <= {"state", *OPTIONAL}
    session = value.get("session_id")
    return (
        value.keys() <= {"state", "session_id", *OPTIONAL}
        and isinstance(session, str)
        and _SESSION.fullmatch(session) is not None
    )


def _is_core(message: dict[str, Any]) -> bool:
    return (
        message.keys() - {"extensions"} == CORE
        and message["kind"] == "playback"
        and is_counter(message["sequence"])
        and is_counter(message["sampled_at_ms"])
        and _is_core_playback(message["playback"])
        and _is_extensions(message.get("extensions", {}))
    )


def read(message: dict[str, Any], now_ms: int) -> Report:
    """Check the version and core, then keep each valid optional field."""
    version = message.get("version")
    if type(version) is not int:
        raise Rejection(Code.INVALID_MESSAGE)
    if version != VERSION:
        raise Rejection(Code.UNSUPPORTED_VERSION)
    if not _is_core(message):
        raise Rejection(Code.INVALID_MESSAGE)

    given = message["playback"]
    sampled = message["sampled_at_ms"]
    active = given["state"] != IDLE
    fresh = now_ms - OLDEST_MS <= sampled <= now_ms + FUTURE_MS

    title = given.get("title")
    if not (active and is_text(title)):
        title = None
    position = given.get("position_seconds")
    if not (active and fresh and _is_seconds(position)):
        position = None
    duration = given.get("duration_seconds")
    if not (active and _is_seconds(duration) and duration >= (position or 0)):
        duration = None

    kept = {
        "title": title,
        "position_seconds": position,
        "duration_seconds": duration,
    }
    return Report(
        sequence=message["sequence"],
        playback=Playback(
            state=given["state"],
            session_id=given.get("session_id"),
            sampled_at_ms=None if position is None else sampled,
            **kept,
        ),
        dropped=tuple(
            name for name, value in kept.items() if name in given and value is None
        ),
    )
