# HA Chromecast Remote

[![CI](https://img.shields.io/github/actions/workflow/status/sfelf/ha-chromecast-remote/ci.yml?branch=main&label=CI)](https://github.com/sfelf/ha-chromecast-remote/actions/workflows/ci.yml?query=branch%3Amain)
[![Codecov](https://codecov.io/gh/sfelf/ha-chromecast-remote/branch/main/graph/badge.svg)](https://codecov.io/gh/sfelf/ha-chromecast-remote)
[![Release](https://img.shields.io/github/v/release/sfelf/ha-chromecast-remote?label=release)](https://github.com/sfelf/ha-chromecast-remote/releases)
[![License](https://img.shields.io/github/license/sfelf/ha-chromecast-remote?label=license)](LICENSE)

A Home Assistant dashboard remote for Chromecast with Google TV. The goal is to control several TVs from one card without writing a separate set of automations for each room.

**Status — planning and offline prototyping.** This repository starts with the design and acceptance criteria. There is no installable release yet.

## What the remote will do

- Switch TVs without losing the order you set on your browser or phone.
- Navigate with a touchpad or directional pad using Android TV Remote.
- Use optional Android Debug Bridge (ADB) and Google Cast connections for supported actions.
- Show playback details and installed apps when an optional Android companion can report them.
- Route volume to the active output when the destination can be verified.

Each feature depends on the capabilities of the selected TV. Adding a TV with only basic navigation should never require a companion app.

## First milestone

Use three simulated TVs. Rename one TV's entities, remove an optional connection and send a late playback report. The other two TVs must keep their own controls and playback data. The demonstration must run without contacting a real TV or Home Assistant installation.

| Resource | Purpose |
| --- | --- |
| [Architecture](docs/architecture.md) | Component boundaries, data flow and failure handling |
| [Contracts](contracts/v1/README.md) | Message schemas and shared test cases |
| [Development plan](docs/roadmap.md) | The first three workstreams and their integration point |
| [GitHub Issues](https://github.com/sfelf/ha-chromecast-remote/issues) | Current tasks, acceptance criteria and blockers |
| [Contributing](CONTRIBUTING.md) | Development workflow and privacy checks |

This is an independent community project. It is not affiliated with or endorsed by Google or the Open Home Foundation. Please use synthetic examples in all public discussions.

## License

Copyright (C) 2026 HA Chromecast Remote contributors

This project is free software: you can redistribute it and/or modify it under the terms of the GNU Affero General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version (`AGPL-3.0-or-later`). It is distributed without any warranty. See [LICENSE](LICENSE) for details.
