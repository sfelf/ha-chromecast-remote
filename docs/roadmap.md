# Development plan

[Overview](../README.md) · [Issue tracker](https://github.com/sfelf/ha-chromecast-remote/issues)

The first cycle proves that a new TV can join the remote without room-specific code. All tests use invented devices, synthetic media and a controlled clock.

| ID | Deliverable | Direct prerequisites |
| --- | --- | --- |
| [F0](https://github.com/sfelf/ha-chromecast-remote/issues/10) | Establish the locked Python environment and automated checks | None |
| [C0](https://github.com/sfelf/ha-chromecast-remote/issues/1) | Define shared contract fixtures and expected outcomes | F0 |
| [A1](https://github.com/sfelf/ha-chromecast-remote/issues/2) | Resolve independent TV capabilities and playback state | C0 |
| [A1b](https://github.com/sfelf/ha-chromecast-remote/issues/13) | Validate and dispatch simulated control intents and return correlated results | C0 |
| B1 | Produce portable Android playback reports | C0 |
| C1 | Establish isolated verification and selector regression tests | C0 |
| [A2](https://github.com/sfelf/ha-chromecast-remote/issues/5) | Demonstrate dynamic selection with three simulated TVs | A1, A1b |
| B2 | Exercise report delivery, restart and unpairing in memory | B1 |
| C2 | Verify cross-runtime compatibility and isolation | A2, B2, C1 |

GitHub Issues record the work. Each issue states its direct prerequisites and uses GitHub's **Blocked by** relationship. An open prerequisite blocks its dependent issue. Branches A, B and C can progress independently once C0 is accepted. Recheck the linked issues before starting work.

Start C0 from the F0 revision reviewed and merged into `main` by the repository owner after the checks pass. Record the merged revision and rerun the [development checks](testing.md) after any intervening toolchain changes.

A1 and A1b can proceed in parallel after C0. A2 connects A1's device resolver to A1b's command processor once both are accepted.

## Ownership

- **A** owns the integration, card and their tests.
- **B** owns the companion and its tests.
- **C** coordinates the shared examples, isolated environment and combined checks. Changes to a shared format need producer and consumer coverage together.

The combined proof must show that a valid update reaches exactly one TV, rejected reports preserve the last accepted state, and renaming or removing a link cannot redirect an action. The result should include reproducible test commands and any remaining gaps.

## Later work

After the proof, evaluate real Home Assistant onboarding, per-TV app and audio providers, event-driven recovery, secure companion enrollment and packaging. Validate clean installation, upgrades and rollback before proposing a public release.
