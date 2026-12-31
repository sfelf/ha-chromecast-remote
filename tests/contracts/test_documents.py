"""Keep the published guides in step with the schemas."""

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

from tests.contracts.replay import index
from tests.contracts.support import CONTRACTS, ROOT, schema, valid

DOCS = ROOT.parents[1] / "docs"
RULES = DOCS / "contracts" / "validation-and-errors.md"
CAPABILITIES = DOCS / "contracts" / "capabilities.md"
RESPONSES = {
    "Silent recovery",
    "Contextual warning",
    "Persistent repair guidance",
}
EXAMPLE = re.compile(
    r"^```json (\S+) (valid|invalid)\n(.*?)^```$", re.MULTILINE | re.DOTALL
)
LINK = re.compile(r"\]\((?!https?:)([^)#]*)(?:#([^)]+))?\)")


def section(text: str, heading: str) -> list[list[str]]:
    """Read the table rows under a heading, without the header row."""
    body = re.split(rf"\n#+ {re.escape(heading)}\n", text)[1].split("\n#", 1)[0]
    rows = [line for line in body.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows[2:]]


def fields(contract: str) -> set[str]:
    document = schema(contract)
    definitions = document["$defs"]

    def walk(node: dict[str, Any], prefix: str) -> Iterator[str]:
        if "$ref" in node:
            node = definitions[node["$ref"].rsplit("/", 1)[1]]
        for name, child in node.get("properties", {}).items():
            yield prefix + name
            if isinstance(child, dict):
                yield from walk(child, f"{prefix}{name}.")
        extra = node.get("additionalProperties")
        if isinstance(extra, dict):
            yield from walk(extra, f"{prefix}*.")

    return set(walk(definitions.get("core", document), ""))


def undocumented(contract: str, rows: list[list[str]]) -> set[str]:
    listed = {
        row[1].strip("`")
        for row in rows
        if row[0] == f"`{contract}`" and len(row) == 6 and all(row)
    }
    return listed ^ fields(contract)


@pytest.mark.parametrize("contract", CONTRACTS)
def test_every_field_has_a_policy(contract: str) -> None:
    rows = section(RULES.read_text("utf-8"), "Field policies")
    assert {row[5] for row in rows} == {"Safe", "Never"}
    assert undocumented(contract, rows) == set()
    # Removing one policy must be noticed.
    mine = next(row for row in rows if row[0] == f"`{contract}`")
    rows.remove(mine)
    assert undocumented(contract, rows) == {mine[1].strip("`")}


def test_every_code_has_a_response() -> None:
    codes = schema("control-result")["properties"]["code"]["enum"]
    rows = section(RULES.read_text("utf-8"), "Codes")
    assert sorted(row[0].strip("`") for row in rows) == sorted(codes)
    for code, _, retryable, response in rows:
        assert response in RESPONSES
        # The flag may be true only where some outcome allows it for this code.
        allowed = any(
            valid(
                "control-result",
                {
                    "version": 1,
                    "request_id": "00000000-0000-4000-8000-0000000000a1",
                    "outcome": outcome,
                    "code": code.strip("`"),
                    "retryable": True,
                },
            )
            for outcome in ("rejected", "failed", "unknown")
        )
        assert allowed is (retryable == "`true` or `false`"), code


def test_capability_table_matches_the_schema() -> None:
    text = CAPABILITIES.read_text("utf-8")
    definitions = schema("device-view")["$defs"]
    names = [row[0].strip("`") for row in section(text, "Initial capabilities")]
    assert names == definitions["capabilities"]["required"]
    reasons = definitions["capability"]["properties"]["reason"]["enum"]
    temporary = [reason for reason in reasons if reason != "UNSUPPORTED"]
    listed = re.search(r"The temporary reasons are (.*?)\.", text)
    assert listed and re.findall(r"`(\w+)`", listed[1]) == temporary

    values: dict[str, list[bool | None]] = {
        "`true`": [True],
        "`false`": [False],
        "`null`": [None],
    }
    values["`true` or `null`"] = [True, None]
    documented: set[tuple[object, object, object]] = set()
    for supported, available, reason, _ in section(text, "Values"):
        for support in values[supported]:
            choices: dict[str, list[str | None]] = {
                "Absent": [None],
                "Any other temporary reason": [*temporary[1:]],
            }
            for choice in choices.get(reason, [reason.strip("`")]):
                documented.add((support, values[available][0], choice))
    permitted: set[tuple[object, object, object]] = set()
    for support in (True, False, None):
        for usable in (True, False):
            for name in (None, *reasons):
                capability: dict[str, object] = {
                    "supported": support,
                    "available": usable,
                }
                if name:
                    capability["reason"] = name
                if valid("device-view", capability, "capability"):
                    permitted.add((support, usable, name))
    assert documented == permitted


def test_readme_examples() -> None:
    examples = EXAMPLE.findall((ROOT / "README.md").read_text("utf-8"))
    assert len(examples) == 4
    for contract, expected, text in examples:
        assert valid(contract, json.loads(text)) is (expected == "valid")


def slug(heading: str) -> str:
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def test_local_links() -> None:
    pages = [ROOT / "README.md", *DOCS.rglob("*.md")]
    for page in pages:
        for path, anchor in LINK.findall(page.read_text("utf-8")):
            target = (page.parent / path).resolve() if path else page
            assert target.exists(), (page.name, path)
            if anchor:
                headings = re.findall(
                    r"^#+ (.+)$", target.read_text("utf-8"), re.MULTILINE
                )
                assert anchor in map(slug, headings), (page.name, anchor)


def test_transition_table() -> None:
    """Each kind of state must point to published cases that show it."""
    text = (DOCS / "testing.md").read_text("utf-8")
    rows = section(text, "States and transitions")
    states = ("Success", "Empty", "Partial", "Failed", "Retryable", "Unknown")
    assert [row[0] for row in rows] == [*states, "Invalid"]
    published = {case["id"] for case in index()["cases"]}
    for row in rows:
        names = re.findall(r"`([a-z0-9-]+/[a-z0-9/-]+)`", row[3])
        assert names, row[0]
        assert set(names) <= published, row[0]
