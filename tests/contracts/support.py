"""Load the published contract files. Failure text must never include their values."""

import json
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2] / "contracts" / "v1"
CONTRACTS = ("device-view", "control-intent", "control-result", "companion-report")
MAX_INTEGER = 2**53 - 1


@cache
def schema(contract: str) -> dict[str, Any]:
    text = (ROOT / "schemas" / f"{contract}.schema.json").read_text("utf-8")
    loaded: dict[str, Any] = json.loads(text)
    return loaded


@cache
def validator(contract: str, definition: str | None = None) -> Draft202012Validator:
    """Check a whole message, or one named part of it such as `core`."""
    source = schema(contract)
    if definition is not None:
        source = {
            "$schema": source["$schema"],
            "$ref": f"#/$defs/{definition}",
            "$defs": source["$defs"],
        }
    return Draft202012Validator(source)


def valid(contract: str, message: object, definition: str | None = None) -> bool:
    return validator(contract, definition).is_valid(message)
