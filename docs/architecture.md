# Architecture

[Project overview](../README.md) · [Development plan](roadmap.md)

## One association per TV

The Home Assistant integration connects one Android TV Remote entry to its optional ADB and Cast entries. Keep the registry bindings inside Home Assistant. A name or address can suggest a match during setup. It cannot authorize an action or repair a missing link.

| Component | Responsibility |
| --- | --- |
| Home Assistant integration | Resolve bindings, check permissions, determine available features and dispatch validated actions |
| Dashboard card | Show the selected TV, manage gestures and browser preferences, and send typed requests |
| Optional Android companion | Report eligible playback and launcher changes with the user's permission |
| Native integrations | Provide the actual control and feedback paths |

Keep one runtime per TV. Store optional feature choices separately from the native links. A feature can lose its source without invalidating independent controls. Detach listeners and timers when a binding changes or an entry unloads.

## Three interfaces

1. **View.** Home Assistant returns a versioned view containing a public TV key, binding generation, link status, power state and available capabilities. Optional fields carry only the data needed by the UI. A successful link check alone does not establish that a command will work.
2. **Intent.** The card supplies a TV key, generation, request ID, allowed action and bounded arguments. Home Assistant checks the caller's permissions and resolves the current destination again before dispatch. Reject arbitrary service names, commands and caller-provided endpoints.
3. **Observation.** An authorized provider supplies a version, kind, monotonic sequence and typed payload. The receiver binds the source to a TV independently of the payload. Reject stale, malformed and conflicting reports without advancing the accepted sequence. The first prototype uses an in-memory provider.

## Operational rules

| Condition | Expected result |
| --- | --- |
| No links or loading | Show setup guidance without an actionable target |
| Native connection only | Keep supported navigation and power controls |
| Optional source missing | Disable only the affected features |
| Duplicate binding or missing anchor | Block affected commands and require a verified resolution |
| Power or binding generation changes | Cancel pending edits, holds and stale requests |
| Unconfirmed action | Report uncertainty and avoid replaying typing, deletion or seeking |
| Output changes during volume adjustment | Stop the adjustment and determine a fresh route |
| Reconnection or late startup | Run bounded event-driven checks while awake. Never wake for maintenance |

Use separate command and feedback destinations for external audio when needed. Only offer infrared profile mapping for a selected infrared route. Prefer verified local volume when headphones are active. Never transfer the previous output's level to a new destination.

## Names

The project is called HA Chromecast Remote, and its repository and planned Marketplace listing keep that name. The parts below use brand-neutral names.

| Item | Name |
| --- | --- |
| Integration domain and `custom_components/` folder | `multi_tv_remote` |
| Dashboard card type | `custom:multi-tv-remote-card` |
| Companion display name | `Multi TV Remote Companion` |
| Android application ID | `io.github.sfelf.multitvremote` |

Chromecast is a Google trademark. [Google Play's policy](https://support.google.com/googleplay/android-developer/answer/9888072) tells developers not to use another party's brand names without permission, so the companion avoids it. The integration and card names are a precaution. HACS and the Marketplace do not require them. After a release, a new domain or card type would break existing setups and dashboards, and Android would treat a new application ID as a different app.

## Distribution goals

Use one source repository and release the Home Assistant integration with a tested card bundle. Version the optional Android application independently. A real pairing flow, installation process, supported versions and distribution channels require later verification. The first proof excludes real credentials, device permissions and network transport.
