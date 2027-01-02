"""Name decisions and problems without repeating untrusted or private values."""

from enum import StrEnum

REMOVED = "[removed]"
LARGEST_COUNT = 999_999


class Code(StrEnum):
    """Published error codes that reading a message can produce."""

    INVALID_MESSAGE = "INVALID_MESSAGE"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    STALE_BINDING = "STALE_BINDING"
    UNSUPPORTED_VERSION = "UNSUPPORTED_VERSION"


class Decision(StrEnum):
    """What happened to a received message."""

    ACCEPTED = "accepted"
    PARTIAL = "partial"
    IGNORED = "ignored"
    REJECTED = "rejected"


SAFE_WORDS = frozenset(
    {
        *Code,
        *Decision,
        "companion-report",
        "title",
        "position_seconds",
        "duration_seconds",
    }
)


class Rejection(Exception):
    """Carry only a published code, never the rejected value."""

    def __init__(self, code: Code) -> None:
        super().__init__(code.value)
        self.code = code


def safe(value: object) -> str:
    """Keep a small count or a known word. Never decode or repair a value."""
    if type(value) is int and 0 <= value <= LARGEST_COUNT:
        return str(value)
    if isinstance(value, str) and value in SAFE_WORDS:
        return str(value)
    return REMOVED


def diagnostic(*values: object) -> str:
    """Join safe values into one printable line.

    A small number looks like a count, so never pass a sequence or generation.
    """
    return " ".join(map(safe, values))
