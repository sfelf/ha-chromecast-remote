# Device resolver

[Architecture](architecture.md) · [Contracts](../contracts/v1/README.md) · [Capabilities](contracts/capabilities.md) · [Validation and errors](contracts/validation-and-errors.md)

The resolver keeps one trusted association per physical Chromecast. It reads Companion Reports, produces Device Views and gives the current state for the final check before a command is sent. It is plain Python in `custom_components/multi_tv_remote/`, needs no Home Assistant (HA) installation and performs no input or output. HA cannot load the integration yet.

## Example

```python
import json

from custom_components.multi_tv_remote.capabilities import Link, Power
from custom_components.multi_tv_remote.resolver import Resolver, Role

now_ms = 1_893_456_000_000
resolver = Resolver(clock_ms=lambda: now_ms)

# Register a TV, then pass on what the trusted registry observes.
tv = resolver.register("Example TV", {Role.REMOTE: "remote-entry"}).device_id
resolver.observe(Role.REMOTE, "remote-entry", Link.CONNECTED)
resolver.set_power(tv, Power.ON)

# Check the current state immediately before sending a command.
current = resolver.lookup(tv)
assert current is not None
assert current.capabilities["navigation.tap"].available
assert current.target == "remote-entry"

# Pair a companion and read one of its reports.
resolver.pair("installation", tv)
report = {
    "version": 1,
    "kind": "playback",
    "sequence": 1,
    "sampled_at_ms": now_ms,
    "playback": {"state": "paused", "session_id": "session-1", "title": "Example Film"},
}
result = resolver.report("installation", json.dumps(report).encode())
assert result.affected == {tv}
assert resolver.view(tv)["playback"]["title"] == "Example Film"
```

## Interface

| Method | Use |
| --- | --- |
| `register`, `replace` | Add a TV, or new hardware in place of an old TV. Both return the new UUID. |
| `rename`, `move`, `reassign` | Change the name, note a new room, or end all earlier work for a TV |
| `link`, `unlink` | Set, verify or remove the target of a native link |
| `observe`, `set_power`, `observe_companion` | Pass on a trusted connection, conflict or power change |
| `pair`, `unpair` | Start or end a companion pairing |
| `report` | Read one Companion Report from an authenticated source |
| `view` | Capture a Device View with a new revision |
| `lookup` | Get the generation, power, capabilities and Android TV Remote target as one fixed snapshot |
| `save`, `load`, `restore` | Keep associations across a restart or restore them from a backup |

Every change returns or includes `affected`, the UUIDs of devices whose view or destination changed. Use it to recheck pending work and publish new views. Capabilities are worked out on each `view` and `lookup`, so a refresh is another call and never contacts a device.

`lookup` returns `None` for an unregistered UUID. Its `target` is `None` unless the Android TV Remote link is connected and not in conflict. It does not check the caller's permission or whether the TV is on, so check the permission and the capability as well.

`parsing.py` and `diagnostics.py` know nothing about Companion Reports, so other receivers can use them. `ReportResult.diagnostic()` gives one line that is safe to log.

## When the generation advances

| Event | Generation | Companion pairing |
| --- | --- | --- |
| First target for a link, a removed link, or the same target again | Same | Kept |
| A different target than the last one, even after a removal or restart | Advances | Ended |
| `reassign`, or `restore` for every device | Advances | Ended |
| `pair` | Advances | New |
| `unpair` | Advances | Ended |
| Connection, conflict, power, name or room change | Same | Kept |
| `replace` | New UUID that starts at 1 | Ended |

Changing the target of ADB, Cast or audio therefore also ends the companion pairing. Warn the user before such a change.

When two TVs hold the same target for a link, both show `conflict`. Only a TV whose own target changed advances.

## What the caller must do

- Pass only trusted targets and sources. Never take them from a message, name or address.
- Use `link` for a new registry entry of the same hardware and `replace` for other hardware. The resolver cannot tell them apart.
- Call `observe` after `link`. A new target starts as disconnected.
- Pass `room_dependent=True` for audio that depends on the room. After `move`, that link stays `not_configured` until `link` confirms it.
- Use `load` after an ordinary restart and `restore` for a backup. The saved data looks the same. Give `restore` only links that were verified.
- Treat saved state as private. It contains names, targets and sources, but no playback details.
- Call the resolver from one thread, such as HA's event loop.

## Limitations

- After a restart, playback stays absent until the companion sends a newer report.
- A soundbar or receiver shared by two TVs counts as a conflict. No v1 capability uses audio, so decide how to handle this before adding audio actions.
- A report with an unsupported version is rejected and changes nothing. The `UNSUPPORTED_VERSION` capability reason needs version negotiation, which does not exist yet.
- Live HA entries, storage, discovery and commands are not connected.
