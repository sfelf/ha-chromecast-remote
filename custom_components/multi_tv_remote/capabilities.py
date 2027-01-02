"""Work out what a device can do from trusted state, without contacting it."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .reports import Playback


class Link(StrEnum):
    """The state of one link, as a Device View shows it."""

    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    NOT_CONFIGURED = "not_configured"
    CONFLICT = "conflict"


class Power(StrEnum):
    ON = "on"
    OFF = "off"
    UNKNOWN = "unknown"


class Reason(StrEnum):
    """Why a capability is unavailable."""

    NOT_CONFIGURED = "NOT_CONFIGURED"
    BINDING_CONFLICT = "BINDING_CONFLICT"
    DEVICE_OFFLINE = "DEVICE_OFFLINE"
    NOT_REPORTED = "NOT_REPORTED"
    UNSUPPORTED = "UNSUPPORTED"


@dataclass(frozen=True)
class Capability:
    """One capability. It is available exactly when it has no reason."""

    supported: bool | None
    reason: Reason | None = None

    @property
    def available(self) -> bool:
        return self.reason is None

    def message(self) -> dict[str, Any]:
        found: dict[str, Any] = {
            "supported": self.supported,
            "available": self.available,
        }
        if self.reason is not None:
            found["reason"] = self.reason.value
        return found


def _through(link: Link, power: Power, unknown: bool | None) -> Capability:
    """Describe a feature of one link. `unknown` is its support while unusable."""
    if link is Link.NOT_CONFIGURED:
        return Capability(unknown, Reason.NOT_CONFIGURED)
    if link is Link.CONFLICT:
        return Capability(unknown, Reason.BINDING_CONFLICT)
    if link is Link.DISCONNECTED or power is not Power.ON:
        return Capability(True, Reason.DEVICE_OFFLINE)
    return Capability(True)


def derive(
    links: Mapping[str, Link], power: Power, playback: Playback | None
) -> dict[str, Capability]:
    """Return every v1 capability for the current state."""
    navigation = _through(links["remote"], power, True)
    companion = _through(links["companion"], power, None)

    def reported(value: object) -> Capability:
        if companion.available and value is None:
            return Capability(True, Reason.NOT_REPORTED)
        return companion

    return {
        "navigation.tap": navigation,
        "navigation.long_press": navigation,
        "playback.state": reported(playback and playback.state),
        "playback.metadata": reported(playback and playback.title),
        "playback.position": reported(playback and playback.position_seconds),
        # No v1 action can seek, whatever playback details are known.
        "playback.seek": Capability(False, Reason.UNSUPPORTED),
    }
