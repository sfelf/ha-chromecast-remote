# Contracts, version 1

[Architecture](../../docs/architecture.md) · [Versioning](../../docs/versioning.md) · [Capabilities](../../docs/contracts/capabilities.md) · [Validation and errors](../../docs/contracts/validation-and-errors.md) · [Running the cases](../../docs/testing.md#contract-cases)

Home Assistant (HA), the dashboard and the Android companion exchange four messages. This folder defines them and gives every consumer the same synthetic evidence to test against.

| Contract | Direction | Purpose |
| --- | --- | --- |
| [Device View](schemas/device-view.schema.json) | HA → dashboard | The full current view of one physical Chromecast |
| [Control Intent](schemas/control-intent.schema.json) | Dashboard → HA | One navigation press for one device |
| [Control Result](schemas/control-result.schema.json) | HA → dashboard | What happened to one request |
| [Companion Report](schemas/companion-report.schema.json) | Android → HA | A complete playback snapshot |

## Files

- `schemas/` holds one self-contained schema per contract.
- `cases.json` lists every shared case. Start there.
- `fixtures/` holds the messages, malformed bytes and scenarios that the cases use.

Read these files in place. Do not copy them into another component. The Python code in `tests/contracts/` includes a small reference model that checks the cases themselves. It is not a validator for production, so never import or port it. Test your own code against `cases.json`.

## Conventions

- Fields are required unless listed as optional. An absent optional field means the value is unknown or does not apply. `null` is allowed only for a capability's `supported` value.
- Names state the unit. `_ms` is whole milliseconds of Unix time and `_seconds` is a number of seconds that may have a fraction.
- Integers stop at 2^53 - 1 so JavaScript can read them exactly.
- Identifiers are lowercase UUIDs.
- `extensions` is the only place for unknown data. Receivers ignore entries they do not know. Control Intent has no extension area because a command must contain nothing unexpected. New capability names are also allowed in a Device View.

## Examples

A long press on Select:

```json control-intent valid
{
  "version": 1,
  "device_id": "00000000-0000-4000-8000-000000000001",
  "generation": 4,
  "request_id": "00000000-0000-4000-8000-0000000000a1",
  "action": "select",
  "arguments": {"press": "long"}
}
```

The matching result. Navigation usually stops at `sent` because nothing confirms the effect:

```json control-result valid
{
  "version": 1,
  "request_id": "00000000-0000-4000-8000-0000000000a1",
  "outcome": "sent",
  "retryable": false
}
```

A playback snapshot:

```json companion-report valid
{
  "version": 1,
  "kind": "playback",
  "sequence": 103,
  "sampled_at_ms": 1893456000000,
  "playback": {
    "state": "playing",
    "session_id": "session-1",
    "title": "Example Film",
    "position_seconds": 61.5,
    "duration_seconds": 5400
  }
}
```

This report fails the schema, so a producer must never send it. A receiver still keeps the title and drops only the duration. See [partial acceptance](../../docs/contracts/validation-and-errors.md#companion-reports-in-two-steps).

```json companion-report invalid
{
  "version": 1,
  "kind": "playback",
  "sequence": 104,
  "sampled_at_ms": 1893456001000,
  "playback": {
    "state": "playing",
    "session_id": "session-1",
    "title": "Example Film",
    "duration_seconds": -1
  }
}
```

## Validator support

The schemas use [JSON Schema Draft 2020-12](https://json-schema.org/draft/2020-12) and refer only to their own `$defs`, so no validator needs a network connection or a reference resolver.

| Runtime | Validator | Status |
| --- | --- | --- |
| Python | `jsonschema` 4.26.0 | Tested here |
| JavaScript | [Ajv](https://ajv.js.org/json-schema.html), using its `ajv/dist/2020` class | Documented support for the draft. Not tested. |
| JVM | [networknt json-schema-validator](https://github.com/networknt/json-schema-validator) | Documented support for the draft. Not tested. Version 3 needs Java 17 and version 2 supports Java 8. |

The first JavaScript and JVM consumers must run the shared cases and report any difference. Validators do not all agree, so the schemas follow these limits:

- Regular expressions use explicit character ranges, never `\d` or `\w`. In Python `\d` also accepts digits from other scripts.
- A pattern ends with `$` only when the length is fixed. In Python `$` also matches before a final newline.
- Nothing depends on `format`, because validators do not enforce it by default.
- JSON Schema counts `1.0` as an integer and cannot detect duplicate keys. HA's parser rejects both before validation.
