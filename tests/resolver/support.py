"""Build synthetic resolvers and load shared cases without the reference model."""

import json
from functools import cache
from typing import Any

from custom_components.multi_tv_remote.capabilities import Link, Power
from custom_components.multi_tv_remote.resolver import Resolver, Role
from tests.contracts.support import ROOT

FIXTURES = ROOT / "fixtures"
INDEX: dict[str, Any] = json.loads((ROOT / "cases.json").read_text("utf-8"))
CLOCK: int = INDEX["clock_ms"]
CASES: dict[str, dict[str, Any]] = {
    case["id"]: case for case in INDEX["cases"] if "ha" in case["consumers"]
}
A, B, C, D = (f"00000000-0000-4000-8000-00000000000{number}" for number in range(1, 5))


@cache
def document(path: str) -> Any:
    return json.loads((FIXTURES / path).read_text("utf-8"))


def load(reference: str) -> Any:
    """Read `file.json#name` as JSON and any other path as exact bytes."""
    path, _, name = reference.partition("#")
    return document(path)[name] if name else (FIXTURES / path).read_bytes()


def encode(message: object) -> bytes:
    if isinstance(message, bytes):
        return message
    return json.dumps(message, ensure_ascii=False).encode("utf-8")


def report(sequence: int, **playback: object) -> bytes:
    """Build a current report. Pass playback fields to replace the defaults."""
    return encode(
        {
            "version": 1,
            "kind": "playback",
            "sequence": sequence,
            "sampled_at_ms": CLOCK,
            "playback": {"state": "playing", "session_id": "session-1", **playback},
        }
    )


class World:
    """Three TVs with unrelated targets: native, with ADB, and with everything."""

    def __init__(self) -> None:
        self.now = CLOCK
        self.ids = iter((A, B, C, D))
        self.tv = self.resolver()
        self.tv.register("Example A", {Role.REMOTE: "kiwi"})
        self.tv.register("Example B", {Role.REMOTE: "plum", Role.ADB: "fig"})
        self.tv.register(
            "Example C", {Role.REMOTE: "pear", Role.ADB: "lime", Role.CAST: "date"}
        )
        self.tv.pair("companion-c", C)
        self.connect()

    def resolver(self) -> Resolver:
        return Resolver(lambda: self.now, lambda: next(self.ids))

    def connect(self) -> None:
        """Observe every current target as connected and every TV as on."""
        for device_id, device in self.tv.save()["devices"].items():
            self.tv.set_power(device_id, Power.ON)
            for role, link in device["links"].items():
                if link["target"]:
                    self.tv.observe(Role(role), link["target"], Link.CONNECTED)
        for source in self.tv.save()["pairings"]:
            self.tv.observe_companion(source, connected=True)

    def states(self) -> dict[str, dict[str, Any]]:
        """Return every view without its revision, which rises on each capture."""
        views = {name: self.tv.view(name) for name in self.tv.device_ids}
        for view in views.values():
            del view["revision"]
        return views
