# Versioning

[Contracts](../contracts/v1/README.md) · [Architecture](architecture.md)

## Contract versions

Each contract has its own major version, carried in the `version` field. It does not follow application releases. `contracts/vN/` holds the contracts whose major is N, so a later `v2/` contains only those that changed.

| Change | Allowed within a major |
| --- | --- |
| New entry in an `extensions` object | Yes |
| New capability name in a Device View | Yes |
| New action, advertised through its own capability | Yes, if HA offers it only to consumers that support it |
| Removing or renaming a field | No |
| Making a field required | No |
| Changing a type, unit or meaning | No |
| Adding an enumeration value that older consumers cannot handle safely | No |

An action that the current Control Intent schema does not list is still rejected by a receiver that has not been updated. The sender must see the capability first.

## Choosing a version

1. Each peer lists the majors it supports for each contract.
2. Both use the highest major they share for that contract.
3. The capabilities in the Device View decide which features are offered. A shared major alone does not mean a feature is available.

The first proof defines these rules without implementing negotiation.

| Situation | Result |
| --- | --- |
| Older companion | Use the highest shared major. Features that need a newer one stay unavailable. |
| Cached dashboard card | The card keeps using the majors it knows while HA supports them. Otherwise it asks the user to reload or upgrade. |
| No shared version for one contract | Report `UNSUPPORTED_VERSION` and show upgrade guidance. Block only the features that need that contract. For example, a companion without a shared version loses playback details while navigation keeps working. |

A receiver never guesses at a message from an unknown major.

## Support policy

Until the first stable public release, contracts may change without notice. Changes still need a pull request that updates the schemas, cases and guides together.

From the first stable public release:

- Support the current and previous major of each contract.
- Announce a retirement at least 12 months before it takes effect and state the date.

## Application versions

HA and its bundled dashboard card share one semantic version. The Android companion has its own. Immediately after each release, open a pull request that sets the next development version before any further work. See [Development checks](testing.md#versions).
