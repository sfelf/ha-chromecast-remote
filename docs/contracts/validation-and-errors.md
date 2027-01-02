# Validation, outcomes and retries

[Contracts](../../contracts/v1/README.md) · [Capabilities](capabilities.md) · [Versioning](../versioning.md)

## Where checks happen

| Boundary | Check |
| --- | --- |
| Producer | Send only messages that satisfy the full schema and the producer rules below |
| HA receiver | Find the trusted source, parse strictly, check the version and structure, then check order |
| Dashboard receiver | Check the structure and order of views, and match each result to a pending request |
| Dispatch | Recheck permission, device, generation, power and capability immediately before sending |

A rejected message never changes accepted state or an accepted sequence or revision.

### Strict parsing

HA rejects these before validation, because a schema cannot detect them all:

- Messages longer than 16,384 bytes
- Invalid UTF-8, a byte order mark, malformed JSON or an unpaired surrogate
- Duplicate keys at any depth
- `NaN` or an infinity, including a number too large to represent
- An integer field written with a fraction or an exponent, such as `1.0`

Producers never emit these forms. The dashboard's `JSON.parse` cannot detect duplicate keys or `1.0`, so those cases apply only to HA.

### Order of checks

Report the first failure: parsing, then a reused request ID, then version, then structure, then permission, generation and capability. A report's pairing is checked before its content. A message that fails parsing or structure gives `INVALID_MESSAGE`. An integer `version` other than a supported one gives `UNSUPPORTED_VERSION`. HA sends a Control Result only when it can read a valid request ID from a parsed message. Otherwise it records only a safe diagnostic.

## Identity

- HA gives each registered physical Chromecast a UUID. Renames, address changes, room moves and reconnections keep it. Replacement hardware gets a new one.
- Android TV Remote anchors the association. ADB, Cast, companion and audio links are independent of each other.
- The generation advances when a link points to a different target than it last did, when the association is reassigned or restored, and when a companion is paired, unpaired or replaced. Pairing the same installation again also counts. An older generation gives `STALE_BINDING`.
- Adding the first target for a link, removing it, adding the same target back, connecting and disconnecting do not change the generation. HA remembers the last target of a removed link, so a different one added later still counts as a change.
- Pairing sets the companion link to `connected`. Unpairing, reassigning, restoring or replacing the device ends the pairing and sets the link to `not_configured` until a companion is paired again. A device has one companion and an installation serves one device, so pairing it with another device also ends its earlier pairing.
- HA finds a report's source from the authenticated installation. An unpaired source gives `PERMISSION_DENIED` and a pairing for an older generation gives `STALE_BINDING`. A report has no field for a device, and one that includes it is rejected.
- Each companion installation has its own identity and credentials. Reinstalling needs new pairing, which ends the old association.
- After a move, check audio mappings that depend on the room. After a reset or a restored backup, verify associations again and advance their generations before accepting work.
- Names, addresses, Cast discovery identifiers and internal HA references never select a device.

## Order

| Message | Number | Trusted source | Starts again |
| --- | --- | --- | --- |
| Device View | `revision`, per device | Current subscription | On each new subscription |
| Companion Report | `sequence` | Paired installation and its binding | On new pairing or reassignment. Never on an app restart. |

A receiver accepts only a higher number from the same source. It ignores an equal number as a duplicate and rejects a lower one as late. Gaps are allowed. A late report has no error code because the message itself is valid.

HA assigns `revision` when it captures the state, not when it sends the message. A new subscription begins with a full view of every device. If one of those views is invalid, the dashboard leaves out that device and keeps the others. The dashboard then discards anything from the earlier subscription. Without a current subscription it may keep the last layout, but it blocks every action. The subscription and the report's source are known from the connection and never appear in a message.

## Freshness

`sampled_at_ms` never decides order. HA compares it with its own clock when the report arrives:

| Limit | Value | Reason |
| --- | --- | --- |
| Oldest fresh sample | 60,000 ms | Allows brief delivery retries without showing a badly outdated position |
| Furthest future sample | 5,000 ms | Allows ordinary clock differences |

A sample exactly at a limit is fresh. Outside the limits HA still accepts the report but drops the position, because only the position depends on time.

## Companion Reports in two steps

1. Check the whole message against `#/$defs/core`. A failure rejects the report.
2. Check title, position and duration one at a time, each against its own definition. Drop a field that fails.

Then drop a position that is not fresh, and drop the duration if it is less than the position. While playback is idle, drop all three. An accepted report advances the sequence even when fields were dropped.

A dropped field counts as absent. Each report is a complete snapshot, so never fill a gap from an earlier report or another media session. Features that need a dropped field become unavailable.

Producers must satisfy the full schema. They must also keep the position at or below the duration, which JSON Schema cannot check.

A title keeps its exact characters, including accents, punctuation and text such as `%0A`. A title that contains control characters is invalid and dropped.

| Limit | Value | Reason |
| --- | --- | --- |
| Title and device name | 512 characters | Longer than ordinary titles |
| Media session ID | 128 characters | Room for a UUID with a prefix |
| `extensions` | 16 entries, names up to 64 characters | Bounded together with the message size |
| Position and duration | 31,536,000 seconds | One year, which covers long live streams |

## Outcomes

| Outcome | Meaning | Codes | `retryable` |
| --- | --- | --- | --- |
| `rejected` | Stopped before dispatch | Any except `DELIVERY_UNKNOWN` and `EXECUTION_FAILED` | See the code table |
| `sent` | Dispatched without confirmation | None | `false` |
| `confirmed` | The effect was observed | None | `false` |
| `failed` | Definitely did not take effect | `DEVICE_OFFLINE`, `MEDIA_CHANGED` or `EXECUTION_FAILED` | See the code table |
| `unknown` | It may or may not have taken effect | `DELIVERY_UNKNOWN` | `false` |

A request gets one result, or `sent` followed by at most one of `confirmed`, `failed` and `unknown`. Navigation normally stops at `sent`. The dashboard ignores a result with no pending request, a `rejected` result after `sent` and any result after a final one. It never claims an effect that was not observed.

An interrupted long press is `unknown`, because the key may have been pressed.

## Codes

| Code | Used when | `retryable` | Response |
| --- | --- | --- | --- |
| `NOT_CONFIGURED` | A required link is not set up | `false` | Persistent repair guidance |
| `DEVICE_OFFLINE` | The device is off or cannot be reached | `true` or `false` | Contextual warning |
| `UNSUPPORTED` | The device does not support the action, or support is unknown | `false` | Contextual warning |
| `UNSUPPORTED_VERSION` | The peers share no version | `false` | Persistent repair guidance |
| `STALE_BINDING` | The generation is not current | `true` or `false` | Silent recovery |
| `PERMISSION_DENIED` | The caller may not control the device, or the device is not registered | `false` | Contextual warning |
| `DELIVERY_UNKNOWN` | Delivery may have happened | `false` | Contextual warning |
| `MEDIA_CHANGED` | The media session changed first | `true` or `false` | Silent recovery |
| `INVALID_MESSAGE` | The message is malformed or not allowed | `false` | Contextual warning |
| `BINDING_CONFLICT` | Two devices claim the same link | `false` | Persistent repair guidance |
| `REQUEST_CONFLICT` | A request ID was reused with different content | `false` | Contextual warning |
| `EXECUTION_FAILED` | The device definitely refused the action | `true` or `false` | Contextual warning |

An unregistered device gives the same code as a forbidden one, so a caller cannot use it to find out which devices exist. Silent recovery means refreshing the view. It never means sending the command again. Display text is chosen by the dashboard and can be translated. Messages carry only the code.

## Requests and duplicates

- A request ID is unique within one authenticated connection. HA remembers it, including for a rejected request, until more than 10 minutes have passed since its last result.
- A duplicate is identical when every JSON value and type matches. Key order and whitespace do not matter, but `1`, `1.0` and `true` are different.
- An identical duplicate gets the latest result. If the first copy is still waiting, the duplicate waits for the same result. HA dispatches once.
- The same ID with different content is rejected with `REQUEST_CONFLICT`. The first request is not affected. This result repeats the shared ID, so the dashboard shows a warning and never treats it as the outcome of the first request.
- Closing the connection cancels work that was not dispatched and ends the scope of its IDs.
- A change of target, generation or power cancels pending requests, edits and holds. Holding a direction sends separate taps, so changing the selection simply stops them.

## Retries

`retryable` is `true` when HA expects that trying again could work. For v1 navigation, that is every code whose table entry allows it. A retry is always a new action with a new request ID.

| Operation | Rule |
| --- | --- |
| Navigation, typing, Backspace, seeks, volume steps, mute and power toggles | Never repeat an uncertain command |
| Old commands after a reconnection | Never send them again |
| Discovery and connection checks | Retry a limited number of times |
| Reports and catalogs | Retry with the same sequence and content, so a duplicate has no effect |
| App launch | Retry only after checking which app is in the foreground |
| Absolute volume | Retry only with the current audio route and feedback |
| Volume after the audio route changes | Cancel the adjustment. The new route never inherits the earlier level. |

Only navigation exists in v1. The other rows set safety rules for later actions.

## Diagnostics

Diagnostics are single printable lines that contain only safe codes, contract versions, operation types, timings and counts. They never include identifiers, addresses, names, titles, credentials or message content, even after decoding or redaction. The same applies to serialized errors, debug output and test failures. Code that decodes a value to inspect it must leave the original value unchanged.

## Field policies

"Never" means the value stays out of diagnostics. "Safe" means it may appear.

| Contract | Field | Source and trust | Runtime use | Validation | Diagnostics |
| --- | --- | --- | --- | --- | --- |
| `device-view` | `version` | HA | Choose the schema | Supported major | Safe |
| `device-view` | `device_id` | HA registry | Select a device | UUID | Never |
| `device-view` | `generation` | HA | Sent back in intents | Counter | Never |
| `device-view` | `revision` | HA | Order views | Higher within the subscription | Never |
| `device-view` | `name` | User or HA | Display only | Text limit | Never |
| `device-view` | `links` | HA | Show setup state | All five links | Never |
| `device-view` | `links.remote` | HA registry | Anchor for control | Link state | Safe |
| `device-view` | `links.adb` | HA registry | Optional features | Link state | Safe |
| `device-view` | `links.cast` | HA registry | Optional features | Link state | Safe |
| `device-view` | `links.companion` | HA pairing | Playback feedback | Link state | Safe |
| `device-view` | `links.audio` | HA registry | Audio route | Link state | Safe |
| `device-view` | `power` | Device through HA | Availability | Listed value | Safe |
| `device-view` | `capabilities` | HA | Show controls | Names and combinations | Never |
| `device-view` | `capabilities.*.supported` | HA | Show or hide a control | Valid combination | Safe |
| `device-view` | `capabilities.*.available` | HA | Enable a control | Valid combination | Safe |
| `device-view` | `capabilities.*.reason` | HA | Explain a control | Listed code | Safe |
| `device-view` | `playback` | Companion through HA | Show playback | Valid combination | Never |
| `device-view` | `playback.state` | Companion through HA | Show playback | Listed value | Safe |
| `device-view` | `playback.session_id` | Companion through HA | Separate media sessions | Token limit | Never |
| `device-view` | `playback.title` | Companion through HA | Display only | Text limit | Never |
| `device-view` | `playback.position_seconds` | Companion through HA | Show progress | Range | Never |
| `device-view` | `playback.duration_seconds` | Companion through HA | Show progress | Range | Never |
| `device-view` | `playback.sampled_at_ms` | Companion through HA | Advance the position | Counter | Never |
| `device-view` | `extensions` | HA | None in v1 | Entry limit | Never |
| `control-intent` | `version` | Dashboard, untrusted | Choose the schema | Supported major | Safe |
| `control-intent` | `device_id` | Dashboard, untrusted | Look up the device after the permission check | UUID | Never |
| `control-intent` | `generation` | Dashboard, untrusted | Detect stale work | Equal to the current one | Never |
| `control-intent` | `request_id` | Dashboard, untrusted | Match results and find duplicates | UUID | Never |
| `control-intent` | `action` | Dashboard, untrusted | Choose the key | Allowlist | Safe |
| `control-intent` | `arguments` | Dashboard, untrusted | Hold typed arguments | No extra fields | Never |
| `control-intent` | `arguments.press` | Dashboard, untrusted | Tap or long press | Allowlist | Safe |
| `control-result` | `version` | HA | Choose the schema | Supported major | Safe |
| `control-result` | `request_id` | HA, from the request | Find the pending request | UUID | Never |
| `control-result` | `outcome` | HA | Show what happened | Valid combination | Safe |
| `control-result` | `code` | HA | Choose the response | Valid combination | Safe |
| `control-result` | `retryable` | HA | Offer another try | Valid combination | Safe |
| `control-result` | `extensions` | HA | None in v1 | Entry limit | Never |
| `companion-report` | `version` | Companion, authenticated | Choose the schema | Supported major | Safe |
| `companion-report` | `kind` | Companion, authenticated | Choose the payload | Listed value | Safe |
| `companion-report` | `sequence` | Companion, authenticated | Order reports | Higher for the source and binding | Never |
| `companion-report` | `sampled_at_ms` | Companion clock, not trusted for order | Judge freshness | Counter and time limits | Never |
| `companion-report` | `playback` | Companion, authenticated | Update the bound device | Core definition | Never |
| `companion-report` | `playback.state` | Companion, authenticated | Show playback | Listed value | Safe |
| `companion-report` | `playback.session_id` | Companion, authenticated | Separate media sessions | Token limit | Never |
| `companion-report` | `playback.title` | Media app, untrusted text | Display only | Text limit, dropped if invalid | Never |
| `companion-report` | `playback.position_seconds` | Media app | Show progress | Range and freshness, dropped if invalid | Never |
| `companion-report` | `playback.duration_seconds` | Media app | Show progress | Range and position, dropped if invalid | Never |
| `companion-report` | `extensions` | Companion, authenticated | None in v1 | Entry limit | Never |
