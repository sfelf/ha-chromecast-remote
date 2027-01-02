"""Check identity, bindings, conflicts, views and saved state."""

import copy
import json
from collections.abc import Callable
from itertools import product
from typing import Any
from uuid import UUID

import pytest

from custom_components.multi_tv_remote.capabilities import Link, Power, derive
from custom_components.multi_tv_remote.diagnostics import Code, Decision
from custom_components.multi_tv_remote.reports import Playback
from custom_components.multi_tv_remote.resolver import (
    Problem,
    Resolver,
    ResolverError,
    Role,
)
from tests.contracts.support import valid
from tests.resolver.support import CLOCK, A, B, C, D, World, report

PRIVATE = "synthetic-private"


@pytest.fixture
def world() -> World:
    return World()


def generation(world: World, device_id: str) -> int:
    snapshot = world.tv.lookup(device_id)
    assert snapshot is not None
    return snapshot.generation


def target(world: World, device_id: str) -> str | None:
    snapshot = world.tv.lookup(device_id)
    assert snapshot is not None
    return snapshot.target


def links(world: World, device_id: str) -> dict[str, str]:
    found: dict[str, str] = world.tv.view(device_id)["links"]
    return found


# Identity


def test_registration_generates_a_uuid() -> None:
    tv = Resolver(lambda: CLOCK)
    first, second = tv.register("Same"), tv.register("Same")
    assert first.device_id != second.device_id
    assert str(UUID(first.device_id)) == first.device_id
    assert first.affected == {first.device_id}
    assert tv.device_ids == (first.device_id, second.device_id)


def test_identity_survives_everyday_changes(world: World) -> None:
    before = world.states()
    assert world.tv.rename(A, "Example B") == {A}
    assert world.tv.move(A) == frozenset()
    world.tv.observe(Role.REMOTE, "kiwi", Link.DISCONNECTED)
    world.tv.observe(Role.REMOTE, "kiwi", Link.CONNECTED)
    after = world.states()
    assert after.pop(A) == {**before.pop(A), "name": "Example B"}
    assert after == before


def test_same_hardware_with_a_new_anchor(world: World) -> None:
    assert world.tv.link(A, Role.REMOTE, "mango") == {A}
    assert generation(world, A) == 2
    assert target(world, A) is None
    world.tv.observe(Role.REMOTE, "mango", Link.CONNECTED)
    assert target(world, A) == "mango"


def test_replacement_gets_a_new_identity(world: World) -> None:
    replaced = world.tv.replace(C, {Role.REMOTE: "pear"})
    assert replaced.device_id == D
    assert replaced.affected == {C, D}
    assert world.tv.lookup(C) is None
    view = world.tv.view(D)
    assert (view["name"], view["generation"], view["power"]) == (
        "Example C",
        1,
        "unknown",
    )
    assert view["links"]["companion"] == "not_configured"
    assert world.tv.report("companion-c", report(1)).code is Code.STALE_BINDING
    # The old pairing can end without touching the replacement.
    assert world.tv.unpair("companion-c") == frozenset()
    assert world.tv.report("companion-c", report(1)).code is Code.PERMISSION_DENIED


# Links


@pytest.mark.parametrize("role", [Role.ADB, Role.CAST, Role.AUDIO])
def test_optional_links_are_independent(world: World, role: Role) -> None:
    """Add, lose and remove a link while everything else stays the same."""
    world.tv.report("companion-c", report(1, title="Example"))
    world.tv.unlink(C, role)
    before = world.states()
    # C already had ADB and Cast, so their earlier targets must be used again.
    name = {"adb": "lime", "cast": "date", "audio": "first"}[role]
    assert world.tv.link(C, role, name) == {C}
    for state in (Link.CONNECTED, Link.DISCONNECTED):
        world.tv.observe(role, name, state)
        changed = world.states()
        assert changed[C]["links"].pop(role) == state
        expected = copy.deepcopy(before)
        del expected[C]["links"][role]
        assert changed == expected
    world.tv.unlink(C, role)
    assert world.states() == before


def test_missing_anchor(world: World) -> None:
    world.tv.unlink(B, Role.REMOTE)
    assert target(world, B) is None
    view = world.tv.view(B)
    assert view["links"]["adb"] == "connected"
    assert view["capabilities"]["navigation.tap"] == {
        "supported": True,
        "available": False,
        "reason": "NOT_CONFIGURED",
    }


def test_different_target_after_removal_and_restart(world: World) -> None:
    world.tv.unlink(C, Role.ADB)
    saved = json.loads(json.dumps(world.tv.save()))
    world.tv = world.resolver()
    world.tv.load(saved)
    before = generation(world, C)
    world.tv.link(C, Role.ADB, "other")
    assert generation(world, C) == before + 1
    assert links(world, C)["companion"] == "not_configured"
    assert world.tv.report("companion-c", report(1)).code is Code.STALE_BINDING


def test_shared_target_blocks_both_devices(world: World) -> None:
    assert world.tv.link(B, Role.REMOTE, "kiwi") == {A, B}
    assert (generation(world, A), generation(world, B)) == (1, 2)
    for device_id in (A, B):
        assert target(world, device_id) is None
        view = world.tv.view(device_id)
        assert view["links"]["remote"] == "conflict"
        reason = view["capabilities"]["navigation.tap"]["reason"]
        assert reason == "BINDING_CONFLICT"
    assert target(world, C) == "pear"
    assert world.tv.link(B, Role.REMOTE, "plum") == {A, B}
    assert (generation(world, A), generation(world, B)) == (1, 3)
    assert target(world, A) == "kiwi"


def test_same_reference_in_another_role_is_no_conflict(world: World) -> None:
    world.tv.link(A, Role.ADB, "plum")
    assert links(world, A)["adb"] == "disconnected"
    assert links(world, B)["remote"] == "connected"


def test_reported_conflict(world: World) -> None:
    assert world.tv.observe(Role.REMOTE, "kiwi", Link.CONFLICT) == {A}
    assert target(world, A) is None
    assert generation(world, A) == 1
    assert world.tv.observe(Role.REMOTE, "kiwi", Link.CONNECTED) == {A}
    assert target(world, A) == "kiwi"


def test_late_observation_of_an_old_target(world: World) -> None:
    world.tv.link(A, Role.REMOTE, "mango")
    assert world.tv.observe(Role.REMOTE, "kiwi", Link.CONNECTED) == frozenset()
    assert target(world, A) is None


def test_room_moves(world: World) -> None:
    world.tv.link(A, Role.AUDIO, "bar", room_dependent=True)
    world.tv.link(B, Role.AUDIO, "amp")
    for name in ("bar", "amp"):
        world.tv.observe(Role.AUDIO, name, Link.CONNECTED)
    before = world.states()
    assert world.tv.move(B) == frozenset()
    assert world.tv.move(A) == {A}
    after = world.states()
    assert after[A]["links"].pop("audio") == "not_configured"
    assert before[A]["links"].pop("audio") == "connected"
    assert after == before
    # Moving again must not make it usable.
    world.tv.move(A)
    assert links(world, A)["audio"] == "not_configured"
    world.tv.link(A, Role.AUDIO, "bar", room_dependent=True)
    assert links(world, A)["audio"] == "connected"
    assert generation(world, A) == 1


def test_unverified_link_still_shows_a_conflict(world: World) -> None:
    world.tv.link(A, Role.AUDIO, "bar", room_dependent=True)
    world.tv.move(A)
    world.tv.link(B, Role.AUDIO, "bar")
    assert links(world, A)["audio"] == links(world, B)["audio"] == "conflict"


# Generations and pairing


@pytest.mark.parametrize(
    ("change", "advance", "paired"),
    [
        (lambda tv: tv.link(C, Role.AUDIO, "bar"), 0, True),
        (lambda tv: tv.unlink(C, Role.ADB), 0, True),
        (lambda tv: tv.link(C, Role.ADB, "lime"), 0, True),
        (lambda tv: tv.observe(Role.ADB, "lime", Link.DISCONNECTED), 0, True),
        (lambda tv: tv.observe(Role.ADB, "lime", Link.CONFLICT), 0, True),
        (lambda tv: tv.observe_companion("companion-c", connected=False), 0, True),
        (lambda tv: tv.rename(C, "Other"), 0, True),
        (lambda tv: tv.move(C), 0, True),
        (lambda tv: tv.set_power(C, Power.OFF), 0, True),
        (lambda tv: tv.link(C, Role.ADB, "other"), 1, False),
        (lambda tv: tv.reassign(C), 1, False),
        (lambda tv: tv.pair("companion-c", C), 1, True),
        (lambda tv: tv.pair("companion-new", C), 1, True),
        (lambda tv: tv.unpair("companion-c"), 1, False),
    ],
)
def test_generation_rule(
    world: World, change: Callable[[Resolver], object], advance: int, paired: bool
) -> None:
    world.tv.report("companion-c", report(7))
    before = generation(world, C)
    change(world.tv)
    assert generation(world, C) == before + advance
    assert (links(world, C)["companion"] != "not_configured") is paired
    # Advancing forgets the accepted sequence. Otherwise it is kept.
    saved = world.tv.save()["devices"][C]["sequence"]
    assert saved == (None if advance else 7)


def test_companion_moves_to_another_device(world: World) -> None:
    world.tv.report("companion-c", report(7))
    assert world.tv.pair("companion-c", A) == {A, C}
    assert "playback" not in world.tv.view(C)
    assert links(world, C)["companion"] == "not_configured"
    result = world.tv.report("companion-c", report(0))
    assert result.decision is Decision.ACCEPTED
    assert result.affected == {A}


def test_unknown_companions_change_nothing(world: World) -> None:
    before = world.states()
    assert world.tv.unpair("nobody") == frozenset()
    assert world.tv.observe_companion("nobody", connected=True) == frozenset()
    assert world.tv.report("nobody", report(1)).code is Code.PERMISSION_DENIED
    assert world.states() == before


# Reports


def test_report_order(world: World) -> None:
    before = world.states()
    del before[C]
    decisions = []
    for sequence in (100, 102, 101, 102, 103):
        result = world.tv.report("companion-c", report(sequence, title=str(sequence)))
        decisions.append(result.decision.value)
        assert result.code is None
        assert result.affected <= {C}
        after = world.states()
        # Only accepted reports may change the title.
        last = "100" if sequence == 100 else "103" if sequence == 103 else "102"
        assert after.pop(C)["playback"]["title"] == last
        assert after == before
    assert decisions == ["accepted", "accepted", "rejected", "ignored", "accepted"]


def test_media_sessions_do_not_mix(world: World) -> None:
    world.tv.report("companion-c", report(1, title="First", duration_seconds=10))
    world.tv.report("companion-c", report(2, session_id="session-2"))
    assert world.tv.view(C)["playback"] == {
        "state": "playing",
        "session_id": "session-2",
    }


def test_partial_report(world: World) -> None:
    raw = report(1, title="Kept %0A é", position_seconds=5, duration_seconds=-1)
    result = world.tv.report("companion-c", raw)
    assert result.decision is Decision.PARTIAL
    assert result.diagnostic() == "companion-report partial duration_seconds"
    playback = world.tv.view(C)["playback"]
    assert playback["title"] == "Kept %0A é"
    assert playback["position_seconds"] == 5
    assert "duration_seconds" not in playback


def test_rejected_reports_change_nothing(world: World) -> None:
    world.tv.report("companion-c", report(1, title="Kept"))
    before = world.states(), world.tv.save()
    unsafe = f"{PRIVATE}\x1b[31m\n%250A"
    for raw, code in (
        (report(2).replace(b'"version": 1', b'"version": 2'), Code.UNSUPPORTED_VERSION),
        (report(2, state=unsafe), Code.INVALID_MESSAGE),
        (report(2, device_id=A), Code.INVALID_MESSAGE),
        (unsafe.encode(), Code.INVALID_MESSAGE),
    ):
        result = world.tv.report("companion-c", raw)
        assert result.code is code
        assert result.diagnostic() == f"companion-report rejected {code}"
        assert PRIVATE not in repr(result)
    assert (world.states(), world.tv.save()) == before


# Capabilities and views


def test_every_state_gives_valid_capabilities() -> None:
    playbacks = (
        None,
        Playback("idle"),
        Playback("playing", "s", "Title", 1, 2, CLOCK),
        Playback("playing", "s"),
    )
    for remote, companion, power, playback in product(Link, Link, Power, playbacks):
        found = derive({"remote": remote, "companion": companion}, power, playback)
        messages = {name: value.message() for name, value in found.items()}
        assert valid("device-view", messages, "capabilities")
        on = power is Power.ON
        assert found["navigation.tap"].available is (remote is Link.CONNECTED and on)
        feedback = companion is Link.CONNECTED and on and playback is not None
        assert found["playback.state"].available is feedback
        detailed = feedback and playback is playbacks[2]
        assert found["playback.metadata"].available is detailed
        assert found["playback.position"].available is detailed
        assert found["playback.seek"].supported is False


def test_views_are_valid_ordered_and_separate(world: World) -> None:
    world.tv.report("companion-c", report(1, title="First", position_seconds=3))
    first = world.tv.view(C)
    kept = copy.deepcopy(first)
    world.tv.report("companion-c", report(2, title="Second"))
    second = world.tv.view(C)
    assert first == kept
    assert second["revision"] == first["revision"] + 1
    assert second["playback"]["title"] == "Second"
    for device_id in world.tv.device_ids:
        assert valid("device-view", world.tv.view(device_id))


def test_lookup_is_a_fixed_snapshot(world: World) -> None:
    before = world.tv.lookup(C)
    assert before is not None
    assert world.tv.reassign(C) == {C}
    world.tv.set_power(C, Power.OFF)
    after = world.tv.lookup(C)
    assert after is not None
    assert (after.generation, after.power) == (before.generation + 1, Power.OFF)
    assert before.capabilities["navigation.tap"].available
    assert not after.capabilities["navigation.tap"].available
    with pytest.raises(TypeError):
        before.capabilities["navigation.tap"] = after.capabilities["navigation.tap"]  # type: ignore[index]


# Errors


def test_errors_name_only_the_problem(world: World) -> None:
    before = world.states(), world.tv.save()
    calls: list[tuple[Callable[[], object], Problem]] = [
        (lambda: world.tv.view(PRIVATE), Problem.UNKNOWN_DEVICE),
        (lambda: world.tv.rename(A, f"{PRIVATE}\n"), Problem.INVALID_NAME),
        (lambda: world.tv.register(""), Problem.INVALID_NAME),
        (lambda: world.tv.link(A, Role.ADB, ""), Problem.INVALID_TARGET),
        (lambda: world.tv.register("New", {Role.ADB: ""}), Problem.INVALID_TARGET),
        (lambda: world.tv.pair("", A), Problem.INVALID_TARGET),
        (
            lambda: world.tv.observe(Role.ADB, "fig", Link.NOT_CONFIGURED),
            Problem.INVALID_STATE,
        ),
    ]
    for call, problem in calls:
        with pytest.raises(ResolverError) as caught:
            call()
        assert caught.value.problem is problem
        assert str(caught.value) == problem.value
    assert (world.states(), world.tv.save()) == before
    assert world.tv.lookup(PRIVATE) is None


def test_debug_output_hides_private_values(world: World) -> None:
    world.tv.rename(C, PRIVATE)
    world.tv.report("companion-c", report(1, title=PRIVATE))
    snapshot = world.tv.lookup(C)
    private = [world.tv, snapshot, world.tv.register("New"), *vars(world.tv).values()]
    text = repr(private)
    for value in (PRIVATE, "pear", "lime"):
        assert value not in text


# Saved state


def test_restart_keeps_identity_and_pairing(world: World) -> None:
    world.tv.link(A, Role.AUDIO, "bar", room_dependent=True)
    world.tv.move(A)
    world.tv.report("companion-c", report(5, title=PRIVATE))
    generations = {name: generation(world, name) for name in (A, B, C)}
    saved = json.loads(json.dumps(world.tv.save()))
    assert PRIVATE not in json.dumps(saved)
    world.tv = world.resolver()
    world.tv.load(saved)
    assert world.tv.save() == saved
    for device_id, view in world.states().items():
        assert view["generation"] == generations[device_id]
        assert view["power"] == "unknown"
        assert view["links"]["remote"] == "disconnected"
        assert view["links"]["audio"] == "not_configured"
        assert "playback" not in view
    assert links(world, C)["companion"] == "disconnected"
    world.connect()
    assert world.tv.report("companion-c", report(5)).decision is Decision.IGNORED
    assert "playback" not in world.tv.view(C)
    assert world.tv.report("companion-c", report(6)).decision is Decision.ACCEPTED
    assert "playback" in world.tv.view(C)


def test_restored_backup(world: World) -> None:
    world.tv.report("companion-c", report(5))
    generations = {name: generation(world, name) for name in (A, B, C)}
    saved = world.tv.save()
    world.tv = world.resolver()
    world.tv.restore(saved, {A: [Role.REMOTE], C: [Role.REMOTE, Role.CAST]})
    world.connect()
    for device_id, before in generations.items():
        assert generation(world, device_id) == before + 1
    assert links(world, A)["remote"] == "connected"
    assert set(links(world, B).values()) == {"not_configured"}
    assert links(world, C) == {
        "remote": "connected",
        "adb": "not_configured",
        "cast": "connected",
        "audio": "not_configured",
        "companion": "not_configured",
    }
    assert world.tv.report("companion-c", report(6)).code is Code.STALE_BINDING
    world.tv.link(B, Role.REMOTE, "plum")
    assert generation(world, B) == generations[B] + 1
    assert target(world, B) == "plum"


def put(*path: str, value: object) -> Callable[[dict[str, Any]], None]:
    def change(state: dict[str, Any]) -> None:
        for name in path[:-1]:
            state = state[name]
        state[path[-1]] = value

    return change


LINKS = ("devices", C, "links")


@pytest.mark.parametrize(
    "change",
    [
        put("format", value=2),
        put("format", value=True),
        put("extra", value=1),
        put("devices", value=[]),
        put("devices", "not-a-uuid", value={}),
        put("devices", C, "name", value="\n"),
        put("devices", C, "generation", value=0),
        put("devices", C, "generation", value=1.0),
        put("devices", C, "sequence", value=-1),
        # A sequence without a pairing, and a pairing from a later generation.
        put("devices", A, "sequence", value=1),
        put("pairings", "companion-c", "generation", value=9),
        put("pairings", "companion-c", "generation", value="1"),
        put("pairings", "companion-c", "device_id", value=None),
        put("pairings", "", value={"device_id": A, "generation": 1}),
        put("pairings", "second", value={"device_id": C, "generation": 2}),
        put(*LINKS, "adb", value=None),
        put(*LINKS, "other", value=None),
        put(*LINKS, "adb", "target", value="different"),
        put(*LINKS, "adb", "last", value=1),
        put(*LINKS, "adb", "verified", value=1),
        put(*LINKS, "adb", "room_dependent", value=None),
    ],
)
def test_unusable_saved_state(
    world: World, change: Callable[[dict[str, Any]], None]
) -> None:
    before = world.states()
    saved = copy.deepcopy(world.tv.save())
    change(saved)
    for load in (world.tv.load, lambda state: world.tv.restore(state, {})):
        with pytest.raises(ResolverError, match="^INVALID_STATE$"):
            load(saved)
    assert world.states() == before


def test_saved_state_with_other_name_types(world: World) -> None:
    with pytest.raises(ResolverError, match="^INVALID_STATE$"):
        world.tv.load({"format": 1, "devices": {1: {}}, "pairings": {}})


def test_old_pairings_survive_a_restart(world: World) -> None:
    """A stale or orphaned installation must still be told it is stale."""
    world.tv.pair("companion-a", A)
    world.tv.reassign(A)
    world.tv.replace(C)
    saved = world.tv.save()
    world.tv = world.resolver()
    world.tv.load(saved)
    for source in ("companion-a", "companion-c"):
        assert world.tv.report(source, report(1)).code is Code.STALE_BINDING
