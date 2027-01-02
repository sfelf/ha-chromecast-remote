"""Read untrusted JSON strictly, before any contract is checked."""

import json
import math
from typing import Any

from .diagnostics import Code, Rejection

MAX_BYTES = 16_384


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError
    return found


def _finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError
    return number


def _refuse(_: str) -> None:
    raise ValueError


def _decode(raw: bytes) -> object:
    """Return None for unusable input, so no error keeps a copy of it."""
    try:
        value: object = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_float=_finite,
            parse_constant=_refuse,
        )
        # JSON can escape an unpaired surrogate, which is not valid text.
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except ValueError, RecursionError:
        return None
    return value


def parse(raw: bytes) -> dict[str, Any]:
    """Return one JSON object, or reject the message.

    A number written with a fraction or exponent stays a float, so callers can
    tell `1.0` from `1`.
    """
    value = _decode(raw) if len(raw) <= MAX_BYTES else None
    if not isinstance(value, dict):
        raise Rejection(Code.INVALID_MESSAGE)
    return value
