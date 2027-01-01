"""Run the shared scenarios with the real resolver.

Steps that need the command processor are listed and skipped. Issue #5 runs
those scenarios in full.
"""

import copy
import random
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from custom_components.multi_tv_remote.capabilities import Link, Power
from custom_components.multi_tv_remote.resolver import Resolver, Role
from tests.contracts.support import ROOT, valid
from tests.resolver.support import CASES, CLOCK, A, World, document, encode, load

OTHER = {"intent", "dispatch", "observe", "close", "set_permission"}
SCENARIOS = {
    name: load(case["input"])
    for name, case in CASES.items()
    if name.startswith(("scenario/reports/", "scenario/identity/"))
}
SKIPPED = {
    name: [n for n, step in enumerate(steps) if step["event"] in OTHER]
    for name, steps in SCENARIOS.items()
}


def leaves(value: object, path: str = "") -> dict[str, object]:
    if isinstance(value, dict):
        found: dict[str, object] = {}
        for name, item in value.items():
            found |= leaves(item, f"{path}/{name}")
        return found
    return {path: value}


class Adapter:
    """Translate case events into resolver calls."""

    def __init__(self, initial: dict[str, Any]) -> None:
        self.new_id = ""
        self.tv = Resolver(lambda: CLOCK, lambda: self.new_id)
        devices = {}
        for device_id, device in initial["devices"].items():
            links = {}
            for role in Role:
                used = device["links"][role] != "not_configured"
                name = f"{role}-{device_id}" if used else None
                links[role.value] = {
                    "target": name,
                    "last": name,
                    "room_dependent": False,
                    "verified": True,
                }
            devices[device_id] = {
                "name": device["name"],
                "generation": device["generation"],
                "sequence": device["sequence"],
                "links": links,
            }
        pairings = {
            source: {"device_id": value["device"], "generation": value["generation"]}
            for source, value in initial["sources"].items()
        }
        self.tv.load({"format": 1, "devices": devices, "pairings": pairings})
        for device_id, device in initial["devices"].items():
            self.tv.set_power(device_id, Power(device["power"]))
            self.observe(device_id, device["links"])
        for source in pairings:
            self.tv.observe_companion(source, connected=True)
        assert self.state() == leaves(
            {"devices": initial["devices"], "sources": initial["sources"]}
        )

    def target(self, device_id: str, role: str) -> Any:
        return self.tv.save()["devices"][device_id]["links"][role]["target"]

    def observe(self, device_id: str, links: dict[str, str]) -> None:
        for role in Role:
            if name := self.target(device_id, role):
                self.tv.observe(role, name, Link(links[role]))

    def state(self) -> dict[str, object]:
        """Describe all trusted state with the paths that the cases use."""
        saved = self.tv.save()
        devices = {}
        for device_id, device in self.tv._devices.items():
            playback = device.playback
            devices[device_id] = {
                "name": device.name,
                "generation": device.generation,
                "revision": device.revision,
                "power": device.power.value,
                "links": {
                    name: link.value for name, link in self.tv._links(device).items()
                },
                "sequence": device.sequence,
                "playback": None if playback is None else playback.message(),
            }
        sources = {
            source: {"device": value["device_id"], "generation": value["generation"]}
            for source, value in saved["pairings"].items()
        }
        return leaves({"devices": devices, "sources": sources})

    def run(self, step: dict[str, Any]) -> dict[str, Any]:
        before = self.state()
        found = getattr(self, f"on_{step['event']}")(step) or {}
        after = self.state()
        changes = {
            path: after.get(path)
            for path in before.keys() | after.keys()
            if before.get(path) != after.get(path)
        }
        if changes:
            found["changes"] = changes
        return {"decision": "done", **found}

    def on_rename(self, step: dict[str, Any]) -> None:
        self.tv.rename(step["device"], step["name"])

    def on_move(self, step: dict[str, Any]) -> None:
        self.tv.move(step["device"])

    def on_restart_companion(self, step: dict[str, Any]) -> None:
        """The resolver is not told. It keeps the accepted sequence."""

    def on_set_power(self, step: dict[str, Any]) -> None:
        self.tv.set_power(step["device"], Power(step["power"]))

    def on_set_link(self, step: dict[str, Any]) -> None:
        device_id, name, state = step["device"], step["link"], Link(step["state"])
        if name == "companion":
            source = next(
                source
                for source, pairing in self.tv.save()["pairings"].items()
                if pairing["device_id"] == device_id
            )
            self.tv.observe_companion(source, connected=state is Link.CONNECTED)
        elif state is Link.NOT_CONFIGURED:
            self.tv.unlink(device_id, Role(name))
        else:
            self.tv.observe(Role(name), self.target(device_id, name), state)

    def on_reassign(self, step: dict[str, Any]) -> None:
        self.tv.reassign(step["device"])

    def on_restore(self, step: dict[str, Any]) -> None:
        """Restore in place, with every link verified and observed again."""
        views = {name: self.tv.view(name) for name in self.tv.device_ids}
        revisions = {
            name: device.revision - 1 for name, device in self.tv._devices.items()
        }
        self.tv.restore(self.tv.save(), {name: list(Role) for name in views})
        for device_id, view in views.items():
            self.tv.set_power(device_id, Power(view["power"]))
            self.observe(device_id, view["links"])
            # A restart starts revisions again. The case has no restart.
            self.tv._devices[device_id].revision = revisions[device_id]

    def on_replace(self, step: dict[str, Any]) -> None:
        old = self.tv.view(step["device"])
        self.new_id = step["replacement"]
        names = {
            role: f"{role}-{self.new_id}"
            for role in Role
            if self.target(step["device"], role)
        }
        self.tv.replace(step["device"], names)
        self.tv.set_power(self.new_id, Power(old["power"]))
        self.observe(self.new_id, old["links"])

    def on_pair(self, step: dict[str, Any]) -> None:
        self.tv.pair(step["source"], step["device"])

    def on_unpair(self, step: dict[str, Any]) -> None:
        self.tv.unpair(step["source"])

    def on_capture(self, step: dict[str, Any]) -> dict[str, Any]:
        view = self.tv.view(step["device"])
        assert valid("device-view", view)
        return {"view": view}

    def on_report(self, step: dict[str, Any]) -> dict[str, Any]:
        result = self.tv.report(step["source"], encode(load(step["input"])))
        found: dict[str, Any] = {"decision": result.decision.value}
        if result.code is not None:
            found["code"] = result.code.value
        if result.dropped:
            found["dropped"] = list(result.dropped)
        return found


def mine(expected: dict[str, Any]) -> dict[str, Any]:
    """Leave out the results and request states of the command processor."""
    found = {name: value for name, value in expected.items() if name != "results"}
    if "view" in found:
        found["view"] = load(found["view"])
    if "changes" in found:
        found["changes"] = {
            path: value
            for path, value in found["changes"].items()
            if not path.startswith(("/requests/", "/callers/"))
        }
    return {name: value for name, value in found.items() if value != {}}


def differences(name: str, steps: list[dict[str, Any]]) -> list[str]:
    """Name only the step and the kind of result, never a fixture value."""
    adapter = Adapter(copy.deepcopy(document(CASES[name]["initial"])))
    found = []
    for number, step in enumerate(steps):
        if number in SKIPPED[name]:
            continue
        actual, expected = adapter.run(step), mine(step["expect"])
        found += [
            f"step {number}: {kind}"
            for kind in sorted(actual.keys() | expected.keys())
            if actual.get(kind) != expected.get(kind)
        ]
    return found


def test_scope() -> None:
    """Keep the numbers that the pull request reports."""
    assert len(SCENARIOS) == 24
    assert sum(not steps for steps in SKIPPED.values()) == 16
    assert {name: steps for name, steps in SKIPPED.items() if steps} == {
        "scenario/reports/companion-moved": [1],
        "scenario/identity/rename-and-move": [2, 3],
        "scenario/identity/duplicate-names": [1, 2, 3, 4],
        "scenario/identity/replacement": [0, 2, 3, 4, 5, 6],
        "scenario/identity/restored-backup": [3],
        "scenario/identity/conflicting-anchor": [3, 4, 5, 6],
        "scenario/identity/missing-anchor": [2],
        "scenario/identity/optional-link-lost-and-recovered": [3, 4],
    }


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario(name: str) -> None:
    if found := differences(name, SCENARIOS[name]):
        pytest.fail(f"{name}: {', '.join(found)}", pytrace=False)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_any_order(seed: int) -> None:
    names = list(SCENARIOS)
    random.Random(seed).shuffle(names)
    assert [name for name in names if differences(name, SCENARIOS[name])] == []


def test_wrong_expectations_are_noticed() -> None:
    for name, steps in SCENARIOS.items():
        for number, step in enumerate(steps):
            if number in SKIPPED[name]:
                continue
            for kind in mine(step["expect"]).keys() - {"view"}:
                wrong = copy.deepcopy(steps)
                value = wrong[number]["expect"][kind]
                if kind == "changes":
                    value["/altered"] = 1
                else:
                    wrong[number]["expect"][kind] = "altered"
                assert differences(name, wrong) == [f"step {number}: {kind}"]


def test_the_reference_model_is_not_used() -> None:
    use = re.compile(
        r"^(from|import) tests\.contracts(\.| import )(model|replay)", re.MULTILINE
    )
    for path in Path(__file__).parent.glob("*.py"):
        assert not use.search(path.read_text("utf-8")), path.name
    assert use.search("from tests.contracts.model import World")


def test_guide_example() -> None:
    text = (ROOT.parents[1] / "docs" / "resolver.md").read_text("utf-8")
    (example,) = re.findall(r"^```python\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    subprocess.run([sys.executable, "-c", example], cwd=ROOT.parents[1], check=True)


def test_three_profiles_stay_isolated() -> None:
    """Compare every view after each event for three unrelated TVs."""
    world = World()
    tv = world.tv
    b, c = tv.device_ids[1:3]
    raw = encode(load("companion-report/messages.json#sequence-100"))
    events: list[tuple[Callable[[], frozenset[str]], set[str]]] = [
        (lambda: tv.rename(b, "Example A"), {b}),
        (lambda: tv.report("companion-c", raw).affected, {c}),
        (lambda: tv.report("companion-c", raw).affected, set()),
        (lambda: tv.observe(Role.ADB, "fig", Link.DISCONNECTED), {b}),
        (lambda: tv.observe(Role.ADB, "fig", Link.CONNECTED), {b}),
        (lambda: tv.observe_companion("companion-c", connected=False), {c}),
        (lambda: tv.observe_companion("companion-c", connected=True), {c}),
        (lambda: tv.set_power(A, Power.UNKNOWN), {A}),
        (lambda: tv.set_power(A, Power.ON), {A}),
        (lambda: tv.unlink(b, Role.REMOTE), {b}),
        (lambda: tv.link(b, Role.REMOTE, "kiwi"), {A, b}),
        (lambda: tv.link(b, Role.REMOTE, "plum"), {A, b}),
        (lambda: tv.observe(Role.REMOTE, "plum", Link.CONNECTED), {b}),
        (lambda: tv.reassign(c), {c}),
        (lambda: tv.report("companion-c", raw).affected, set()),
        (lambda: tv.replace(A, {Role.REMOTE: "new"}).affected, {A, "new"}),
    ]
    for event, expected in events:
        before = world.states()
        affected = event()
        after = world.states()
        changed = {
            name
            for name in before.keys() | after.keys()
            if before.get(name) != after.get(name)
        }
        if "new" in expected:
            expected = {A, tv.device_ids[-1]}
        assert changed == affected == expected
    # A restart followed by fresh observations gives the same views.
    world.connect()
    before = world.states()
    saved = tv.save()
    world.tv = world.resolver()
    world.tv.load(saved)
    assert world.states() != before
    world.connect()
    assert world.states() == before
