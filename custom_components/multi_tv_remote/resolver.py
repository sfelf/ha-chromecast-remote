"""Keep the trusted association of each physical Chromecast.

Call it from one thread, such as Home Assistant's event loop. It performs no
input or output. Targets and sources are opaque trusted references from the
caller. They never appear in views, errors or debug output.
"""

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any
from uuid import uuid4

from .capabilities import Capability, Link, Power, derive
from .diagnostics import Code, Decision, Rejection, diagnostic
from .parsing import parse
from .reports import Playback, is_counter, is_text, read

VIEW_VERSION = 1
STATE_FORMAT = 1
COMPANION = "companion"

_UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class Role(StrEnum):
    """Links that have a target. A companion is paired instead."""

    REMOTE = "remote"
    ADB = "adb"
    CAST = "cast"
    AUDIO = "audio"


class Problem(StrEnum):
    """Why a trusted caller's request cannot be carried out."""

    UNKNOWN_DEVICE = "UNKNOWN_DEVICE"
    INVALID_NAME = "INVALID_NAME"
    INVALID_TARGET = "INVALID_TARGET"
    INVALID_STATE = "INVALID_STATE"


class ResolverError(Exception):
    """Carry only a fixed problem name."""

    def __init__(self, problem: Problem) -> None:
        super().__init__(problem.value)
        self.problem = problem


@dataclass(frozen=True, repr=False)
class Registration:
    """A new UUID and every device whose state changed."""

    device_id: str
    affected: frozenset[str]


@dataclass(frozen=True, repr=False)
class Snapshot:
    """One device's current state for the final check before dispatch.

    `target` is the Android TV Remote destination. It is None unless that link is
    connected and not in conflict. The caller's permission is not checked here.
    """

    device_id: str
    generation: int
    power: Power
    capabilities: Mapping[str, Capability]
    target: str | None


@dataclass(frozen=True, repr=False)
class ReportResult:
    """What happened to one report. A late report is rejected without a code."""

    decision: Decision
    code: Code | None = None
    dropped: tuple[str, ...] = ()
    affected: frozenset[str] = frozenset()

    def diagnostic(self) -> str:
        """Return one printable line that is safe to log."""
        code = () if self.code is None else (self.code,)
        return diagnostic("companion-report", self.decision, *code, *self.dropped)


@dataclass(repr=False)
class _NativeLink:
    target: str | None = None
    # Kept after removal, so a different target added later is noticed.
    last: str | None = None
    room_dependent: bool = False
    verified: bool = True
    observed: Link = Link.DISCONNECTED


@dataclass(repr=False)
class _Device:
    name: str
    generation: int = 1
    revision: int = 0
    power: Power = Power.UNKNOWN
    links: dict[Role, _NativeLink] = field(
        default_factory=lambda: {role: _NativeLink() for role in Role}
    )
    companion: Link = Link.NOT_CONFIGURED
    sequence: int | None = None
    playback: Playback | None = None

    def advance(self) -> None:
        """End all work for the old association, including its pairing."""
        self.generation += 1
        self.companion = Link.NOT_CONFIGURED
        self.sequence = None
        self.playback = None


@dataclass(frozen=True, repr=False)
class _Pairing:
    device_id: str
    generation: int


def _require(condition: bool) -> None:
    if not condition:
        raise ResolverError(Problem.INVALID_STATE)


def _is_reference(value: object) -> bool:
    return isinstance(value, str) and value != ""


def _check_name(name: str) -> None:
    if not is_text(name):
        raise ResolverError(Problem.INVALID_NAME)


def _check_target(target: str) -> None:
    if not _is_reference(target):
        raise ResolverError(Problem.INVALID_TARGET)


class Resolver:
    """Resolve devices, accept reports and describe current state.

    Methods that change state return the UUIDs of devices whose view or
    destination changed. Use them to cancel pending work and publish new views.
    """

    def __init__(
        self,
        clock_ms: Callable[[], int],
        new_id: Callable[[], str] = lambda: str(uuid4()),
    ) -> None:
        self._clock_ms = clock_ms
        self._new_id = new_id
        self._devices: dict[str, _Device] = {}
        self._pairings: dict[str, _Pairing] = {}

    # Identity

    @property
    def device_ids(self) -> tuple[str, ...]:
        """List every registered device, in order of registration."""
        return tuple(self._devices)

    def register(
        self, name: str, targets: Mapping[Role, str] | None = None
    ) -> Registration:
        """Give a physical Chromecast a new UUID."""
        before = self._visible()
        device_id = self._add(name, targets or {})
        return Registration(device_id, self._changed(before))

    def rename(self, device_id: str, name: str) -> frozenset[str]:
        device = self._device(device_id)
        _check_name(name)
        before = self._visible()
        device.name = name
        return self._changed(before)

    def move(self, device_id: str) -> frozenset[str]:
        """Note a new room. Audio that depends on the room needs `link` again."""
        audio = self._device(device_id).links[Role.AUDIO]
        before = self._visible()
        audio.verified = audio.verified and not audio.room_dependent
        return self._changed(before)

    def replace(
        self, device_id: str, targets: Mapping[Role, str] | None = None
    ) -> Registration:
        """Register replacement hardware under the same name with a new UUID."""
        old = self._device(device_id)
        before = self._visible()
        new = self._add(old.name, targets or {})
        # An earlier pairing keeps pointing at the old UUID, so it is stale.
        del self._devices[device_id]
        return Registration(new, self._changed(before))

    def reassign(self, device_id: str) -> frozenset[str]:
        """End all earlier work for a device without changing its targets."""
        device = self._device(device_id)
        before = self._visible()
        device.advance()
        return self._changed(before)

    # Links and power

    def link(
        self, device_id: str, role: Role, target: str, *, room_dependent: bool = False
    ) -> frozenset[str]:
        """Set or verify a link's target.

        For a new anchor this means the same hardware. Use `replace` for other
        hardware.
        """
        device = self._device(device_id)
        _check_target(target)
        before = self._visible()
        link = device.links[role]
        if link.last is not None and link.last != target:
            device.advance()
        if link.target != target:
            # Nothing has been observed about this target on this device yet.
            link.observed = Link.DISCONNECTED
        link.target = link.last = target
        link.room_dependent = room_dependent
        link.verified = True
        return self._changed(before)

    def unlink(self, device_id: str, role: Role) -> frozenset[str]:
        """Remove a link and remember its target."""
        link = self._device(device_id).links[role]
        before = self._visible()
        link.target = None
        return self._changed(before)

    def observe(self, role: Role, target: str, state: Link) -> frozenset[str]:
        """Apply what the trusted registry reports about a target.

        Call it after `link`, which starts a new target as disconnected. An event
        about a target that no device holds changes nothing. Use
        `CONFLICT` when the registry finds a conflict that targets cannot show,
        such as two entries for one physical TV.
        """
        if state is Link.NOT_CONFIGURED:
            raise ResolverError(Problem.INVALID_STATE)
        before = self._visible()
        for device in self._devices.values():
            if device.links[role].target == target:
                device.links[role].observed = state
        return self._changed(before)

    def set_power(self, device_id: str, power: Power) -> frozenset[str]:
        device = self._device(device_id)
        before = self._visible()
        device.power = power
        return self._changed(before)

    # Companion

    def pair(self, source: str, device_id: str) -> frozenset[str]:
        """Pair an authenticated installation, ending any earlier pairing."""
        device = self._device(device_id)
        _check_target(source)
        before = self._visible()
        for other, pairing in list(self._pairings.items()):
            if pairing.device_id == device_id:
                del self._pairings[other]
        # An installation serves one device, so it leaves any other one.
        self._end_pairing(source)
        device.advance()
        device.companion = Link.CONNECTED
        self._pairings[source] = _Pairing(device_id, device.generation)
        return self._changed(before)

    def unpair(self, source: str) -> frozenset[str]:
        before = self._visible()
        self._end_pairing(source)
        return self._changed(before)

    def observe_companion(self, source: str, *, connected: bool) -> frozenset[str]:
        """Note whether a paired installation is reachable."""
        before = self._visible()
        device = self._paired(source)
        if device is not None:
            device.companion = Link.CONNECTED if connected else Link.DISCONNECTED
        return self._changed(before)

    def report(self, source: str, raw: bytes) -> ReportResult:
        """Read one Companion Report from an authenticated source."""
        if source not in self._pairings:
            return ReportResult(Decision.REJECTED, Code.PERMISSION_DENIED)
        device = self._paired(source)
        if device is None:
            return ReportResult(Decision.REJECTED, Code.STALE_BINDING)
        try:
            report = read(parse(raw), self._clock_ms())
        except Rejection as error:
            return ReportResult(Decision.REJECTED, error.code)
        if device.sequence is not None and report.sequence <= device.sequence:
            late = report.sequence < device.sequence
            return ReportResult(Decision.REJECTED if late else Decision.IGNORED)
        before = self._visible()
        device.sequence = report.sequence
        device.playback = report.playback
        decision = Decision.PARTIAL if report.dropped else Decision.ACCEPTED
        return ReportResult(
            decision, dropped=report.dropped, affected=self._changed(before)
        )

    # Current state

    def view(self, device_id: str) -> dict[str, Any]:
        """Capture a Device View with a new revision."""
        device = self._device(device_id)
        device.revision += 1
        links = self._links(device)
        capabilities = derive(links, device.power, device.playback)
        view: dict[str, Any] = {
            "version": VIEW_VERSION,
            "device_id": device_id,
            "generation": device.generation,
            "revision": device.revision,
            "name": device.name,
            "links": {name: state.value for name, state in links.items()},
            "power": device.power.value,
            "capabilities": {
                name: capability.message() for name, capability in capabilities.items()
            },
        }
        if device.playback is not None and capabilities["playback.state"].available:
            view["playback"] = device.playback.message()
        return view

    def lookup(self, device_id: str) -> Snapshot | None:
        """Return the current state, or None for a device that is not registered."""
        device = self._devices.get(device_id)
        if device is None:
            return None
        links = self._links(device)
        usable = links[Role.REMOTE] is Link.CONNECTED
        return Snapshot(
            device_id=device_id,
            generation=device.generation,
            power=device.power,
            capabilities=MappingProxyType(derive(links, device.power, device.playback)),
            target=device.links[Role.REMOTE].target if usable else None,
        )

    # Saved state

    def save(self) -> dict[str, Any]:
        """Return private JSON-compatible state without playback details."""
        return {
            "format": STATE_FORMAT,
            "devices": {
                device_id: {
                    "name": device.name,
                    "generation": device.generation,
                    "sequence": device.sequence,
                    "links": {
                        role.value: {
                            "target": link.target,
                            "last": link.last,
                            "room_dependent": link.room_dependent,
                            "verified": link.verified,
                        }
                        for role, link in device.links.items()
                    },
                }
                for device_id, device in self._devices.items()
            },
            "pairings": {
                source: {
                    "device_id": pairing.device_id,
                    "generation": pairing.generation,
                }
                for source, pairing in self._pairings.items()
            },
        }

    def load(self, state: object) -> None:
        """Continue after an ordinary restart, or change nothing on an error.

        Links stay disconnected and power unknown until they are observed.
        """
        self._devices, self._pairings = _read_state(state)

    def restore(self, state: object, verified: Mapping[str, Collection[Role]]) -> None:
        """Load a backup. Only links listed in `verified` become usable.

        The saved data looks the same after a restart, so the caller must know
        which one happened. Use `link` to verify another link later.
        """
        devices, pairings = _read_state(state)
        for device_id, device in devices.items():
            device.advance()
            for role, link in device.links.items():
                link.verified = role in verified.get(device_id, ())
        self._devices, self._pairings = devices, pairings

    # Helpers

    def _device(self, device_id: str) -> _Device:
        device = self._devices.get(device_id)
        if device is None:
            raise ResolverError(Problem.UNKNOWN_DEVICE)
        return device

    def _add(self, name: str, targets: Mapping[Role, str]) -> str:
        _check_name(name)
        device = _Device(name)
        for role, target in targets.items():
            _check_target(target)
            device.links[role] = _NativeLink(target=target, last=target)
        device_id = self._new_id()
        self._devices[device_id] = device
        return device_id

    def _paired(self, source: str) -> _Device | None:
        """Return the source's device only while its pairing is current."""
        pairing = self._pairings.get(source)
        device = self._devices.get(pairing.device_id) if pairing else None
        if device and pairing and device.generation == pairing.generation:
            return device
        return None

    def _end_pairing(self, source: str) -> None:
        device = self._paired(source)
        self._pairings.pop(source, None)
        # A replaced device or newer generation has already ended the pairing.
        if device is not None:
            device.advance()

    def _links(self, device: _Device) -> dict[str, Link]:
        found = {role.value: self._state(role, device.links[role]) for role in Role}
        return {**found, COMPANION: device.companion}

    def _state(self, role: Role, link: _NativeLink) -> Link:
        if link.target is None:
            return Link.NOT_CONFIGURED
        holders = sum(
            other.links[role].target == link.target for other in self._devices.values()
        )
        if holders > 1:
            return Link.CONFLICT
        return link.observed if link.verified else Link.NOT_CONFIGURED

    def _visible(self) -> dict[str, tuple[object, ...]]:
        """Summarize what views and lookups show, to find affected devices."""
        return {
            device_id: (
                device.name,
                device.generation,
                device.power,
                device.playback,
                self._links(device),
                device.links[Role.REMOTE].target,
            )
            for device_id, device in self._devices.items()
        }

    def _changed(self, before: dict[str, tuple[object, ...]]) -> frozenset[str]:
        after = self._visible()
        return frozenset(
            device_id
            for device_id in before.keys() | after.keys()
            if before.get(device_id) != after.get(device_id)
        )


def _object(value: object, names: set[str] | None = None) -> dict[str, Any]:
    """Require an object, with exactly these names if they are fixed."""
    if not isinstance(value, dict):
        raise ResolverError(Problem.INVALID_STATE)
    _require(all(isinstance(name, str) for name in value))
    _require(names is None or value.keys() == names)
    return value


def _read_state(
    state: object,
) -> tuple[dict[str, _Device], dict[str, _Pairing]]:
    """Check all saved state before any of it is used."""
    saved = _object(state, {"format", "devices", "pairings"})
    _require(type(saved["format"]) is int and saved["format"] == STATE_FORMAT)
    devices = {}
    for device_id, value in _object(saved["devices"]).items():
        _require(_UUID.fullmatch(device_id) is not None)
        devices[device_id] = _read_device(value)
    pairings = {}
    for source, value in _object(saved["pairings"]).items():
        pairing = _object(value, {"device_id", "generation"})
        _require(_is_reference(source) and _is_reference(pairing["device_id"]))
        _require(is_counter(pairing["generation"]))
        pairings[source] = _Pairing(pairing["device_id"], pairing["generation"])
        device = devices.get(pairing["device_id"])
        if device is None:
            continue
        _require(pairing["generation"] <= device.generation)
        if pairing["generation"] == device.generation:
            # A device has one companion.
            _require(device.companion is Link.NOT_CONFIGURED)
            device.companion = Link.DISCONNECTED
    for device in devices.values():
        # A sequence belongs to a current pairing.
        _require(device.sequence is None or device.companion is Link.DISCONNECTED)
    return devices, pairings


def _read_device(value: object) -> _Device:
    saved = _object(value, {"name", "generation", "sequence", "links"})
    _require(is_text(saved["name"]))
    _require(is_counter(saved["generation"]) and saved["generation"] >= 1)
    _require(saved["sequence"] is None or is_counter(saved["sequence"]))
    links = _object(saved["links"], {role.value for role in Role})
    return _Device(
        name=saved["name"],
        generation=saved["generation"],
        sequence=saved["sequence"],
        links={role: _read_link(links[role.value]) for role in Role},
    )


def _read_link(value: object) -> _NativeLink:
    saved = _object(value, {"target", "last", "room_dependent", "verified"})
    target, last = saved["target"], saved["last"]
    _require(last is None or _is_reference(last))
    # A current target is always the last one.
    _require(target is None or target == last)
    _require(type(saved["room_dependent"]) is bool)
    _require(type(saved["verified"]) is bool)
    return _NativeLink(target, last, saved["room_dependent"], saved["verified"])
