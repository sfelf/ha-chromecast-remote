# Capabilities

[Contracts](../../contracts/v1/README.md) · [Validation and errors](validation-and-errors.md) · [Versioning](../versioning.md)

A Device View lists what one Chromecast can do now. HA works this out. The dashboard only displays it and never decides that an action is allowed.

## Values

| `supported` | `available` | `reason` | Presentation |
| --- | --- | --- | --- |
| `true` | `true` | Absent | Enabled |
| `true` or `null` | `false` | `NOT_CONFIGURED` | Accessible setup guidance |
| `true` | `false` | Any other temporary reason | Visible and disabled, with the reason |
| `null` | `false` | Any other temporary reason | Layout kept and action blocked |
| `false` | `false` | `UNSUPPORTED` | Hidden |

`null` means HA does not know yet. The temporary reasons are `NOT_CONFIGURED`, `DEVICE_OFFLINE`, `UNSUPPORTED_VERSION`, `PERMISSION_DENIED`, `BINDING_CONFLICT` and `NOT_REPORTED`. Every other combination is invalid. An action runs only when `supported` and `available` are both `true`.

## Initial capabilities

| Name | Kind | Needs |
| --- | --- | --- |
| `navigation.tap` | Control | A connected Android TV Remote link and power on |
| `navigation.long_press` | Control | A connected Android TV Remote link and power on |
| `playback.state` | Feedback | A connected companion |
| `playback.metadata` | Feedback | A connected companion and an active media session |
| `playback.position` | Feedback | A connected companion, an active media session and a fresh sample |
| `playback.seek` | Control | A verified way to seek. Position and duration are not enough. |

Feedback never implies control. No v1 action uses `playback.seek`, so HA reports it as unsupported or unknown.

`NOT_REPORTED` means that a connected source has not provided the value, for example because nothing is playing or a report left the title out. It is a reason only and never an error code.

A device that is off or cannot be reached uses `DEVICE_OFFLINE`. The `power` field tells the two apart.

Every Device View lists all six names. Each link counts independently, so losing ADB or Cast does not affect navigation, and losing the companion affects only playback feedback.

A missing Android TV Remote link gives navigation `NOT_CONFIGURED`. A missing companion gives playback feedback `NOT_CONFIGURED` with unknown support, because HA cannot tell what the device would report. When one link is claimed by two devices, HA marks it `conflict` on both and gives the affected capabilities `BINDING_CONFLICT`.

## When HA recalculates

HA recalculates the affected capabilities after a relevant change to a binding, power, connection, configuration, app, media session or audio route, and when the user asks for a refresh. It does not poll ADB on a schedule or wake a device for maintenance.

## Adding a capability

New names can be added within a major. Use lowercase words separated by dots and underscores, and add the name, kind and needs to the table above. The dashboard ignores names it does not know. An action needs its own capability before any dashboard may send it.
