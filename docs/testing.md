# Development checks

Use Git, GNU Make, a POSIX shell, curl, tar and shasum. From a clean checkout run these commands in the repository root. The installer supports Apple Silicon macOS and x86-64 Linux. It creates a new directory and checks the official GitHub release archive SHA-256 digests before extracting the tools.

```sh
tools="$(mktemp -d)/bin"
sh scripts/install-tools.sh "$tools"
export PATH="$tools:$PATH"
make setup
make check
git diff --exit-code -- uv.lock
```

Keep that directory on PATH for the session. On other platforms install [uv 0.14.0](https://github.com/astral-sh/uv/releases/tag/0.14.0) and [Gitleaks 8.30.1](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1) from the upstream releases and verify the published checksums. Setup can download Python and public packages. It syncs the development group into `.venv` with `uv sync --locked`. A missing or outdated lock fails setup. Restore the reviewed files or regenerate the lock intentionally in a dependency PR. Checks use the local environment offline and require no Home Assistant instance, TV or credentials.

## Versions

[Stable Home Assistant Core 2026.12.4](https://github.com/home-assistant/core/tree/2026.12.4) sets the Python minimum at 3.14.2 and pins development to 3.14.10. Review changes to stable Core's `pyproject.toml` and `.python-version` together. Update our minimum, interpreter pin, Ruff and mypy targets, lock and instructions in one PR. Test the pinned interpreter locally and in CI.

Development starts at `0.1.0-dev0`. The lock may normalize the spelling to `0.1.0.dev0`. Immediately after each release open a PR for the next development version before further work. Update project metadata and regenerate the lock together.

## Local commands

Every Make target requires the pinned uv and runs the privacy scan before project discovery. After a clean scan, standalone checks and `make format` use the same locked environment and configuration checks as `make check`. Run `make setup` first. Tests use the locked development dependency `tomli-w` to write disposable copies of the project settings without the critical module list and the Ruff, coverage and pytest settings. They keep only the mypy settings that the type checks need. The copied files are reformatted with Ruff's defaults. They use `tests/guards.py` in place of `tests/conftest.py`, so keep project imports and fixtures out of that module. In all disposable copies, a stand-in replaces Gitleaks unless the test is about scanning. The privacy tests, `make setup` and `make check` always run the real scanner.

- `make format` applies Ruff formatting. Run it only when you intend to edit files.
- `make format-check` checks formatting without edits.
- `make lint` checks Python code with Ruff.
- `make typecheck` passes the Python source and stub files in the Git inventory to strict mypy, including tests and tools.
- `make test` runs pytest offline and requires the schema smoke test to pass. The smoke test accepts an integer and rejects a string using a local Draft 2020-12 schema. Missing, skipped and empty runs fail verification. For focused debugging, run `make verify-environment` first. After it passes, run `.venv/bin/python -m pytest -c pyproject.toml tests/test_environment.py` on the same checkout.

## Application coverage

`make coverage` runs the same required tests once. Type checking and coverage reporting start from the same Git inventory of tracked and non-ignored untracked files. An ignored build product stays out of both input lists until added to Git, even with `git add -f`. Coverage counts application modules that tests never import. Keep tests in `tests/` and development helpers in `scripts/`. Both are excluded from application coverage. Review any new exclusions or source layouts. Without application code, successful tests report **unmeasured** with no application percentage.

At least 90% of all statement and branch opportunities combined must execute. Comparisons use exact counts. Every designated critical module must cover 100% of its branch destinations and statements, so untested code without branches also fails. A critical module also fails if it excludes code from coverage, for example with `# pragma: no cover`, `# pragma: no branch` or a matching custom exclusion or partial-branch pattern. Only `if TYPE_CHECKING:` blocks are allowed, so move `...` stubs to another module or give them a docstring body. Add its exact repository-relative Python path to `tool.foundation.critical` in `pyproject.toml` in the PR introducing isolation, authorization, validation, identity, targeting, privacy or retry decisions in production. Review moves and removals explicitly. Missing modules or incomplete reports fail the check. Restore the inventory or measurement and rerun from clean inputs.

### Published coverage

Set `COVERAGE_XML` to a file path outside the checkout to keep a Cobertura XML copy of the report that the policy evaluated. The file appears only when the coverage check passes with measured application code. An older file at that path is removed first, and a failed export fails the check. Without the variable, no report is kept. Local commands never upload anything.

CI sets the variable and hands the report to a separate `codecov` job, which publishes it to [Codecov](https://codecov.io/gh/sfelf/ha-chromecast-remote). While coverage is unmeasured or `verify` fails, that job is skipped, so the README badge shows `unknown` until application code reaches `main`. Test and tooling coverage is never sent as a substitute.

Codecov is informational. `codecov.yml` keeps its statuses from blocking a pull request, and the job is not a required check. `make check` is the only coverage gate. The two percentages can differ because `make check` counts statements and branch destinations together, while Codecov calculates its own figure.

The repository owner enables the repository in Codecov. The job signs in with a short-lived GitHub identity (OIDC), so there is no upload token to store. Pull requests from forks cannot get that identity, and the action tries an upload without a token instead. An upload that fails does not affect `verify`.

## Contract cases

`make test` also checks the [shared contracts](../contracts/v1/README.md). To run only those tests after `make verify-environment` passes:

```sh
.venv/bin/python -m pytest -c pyproject.toml tests/contracts
```

They use no network, device, real clock or private data. They validate the schemas, compare the guides with them, and replay every case with a small reference model in normal and shuffled order. A failure names only the case, the step and the kind of result. Read the fixture to see the values.

### Device resolver

`make test` also runs the [device resolver](resolver.md) against the Companion Report cases and the scenarios in `scenario/reports/` and `scenario/identity/`. To run only those tests after `make verify-environment` passes:

```sh
.venv/bin/python -m pytest -c pyproject.toml tests/resolver
```

These tests use the published cases and schemas, never the reference model. They skip steps that need the command processor. `SKIPPED` in `tests/resolver/test_cases.py` works out those steps, and `test_scope` lists them.

### Use the cases from another component

1. Read `contracts/v1/cases.json` in place and select the cases whose `consumers` include your component: `ha`, `dashboard` or `companion`.
2. Set your clock to `clock_ms`. Never wait in real time.
3. Resolve each fixture reference inside `contracts/v1/fixtures/`. `messages.json#name` selects one entry of a JSON file. A `.raw` file is exact bytes, so give them to your parser unchanged.
4. Run the case with your own code and compare the results with `expect`. Do not import or port the Python model.
5. Record the contract commit and the case IDs in your pull request.

| Kind | Input | Expected result |
| --- | --- | --- |
| `message` | One JSON message | `schema` says whether the full schema accepts it. `decision` says what a receiver does. |
| `raw` | Exact bytes | `decision` only |
| `scenario` | Ordered steps that start from `initial` | One `expect` object per step |

A producer checks its own output against `schema`. A receiver checks `decision`. A decision is `accepted`, `partial`, `ignored`, `rejected`, `waiting`, `duplicate`, `warned`, `blocked`, `done` or a request outcome. `dropped` lists the optional fields a receiver removed.

In a scenario, `changes` lists every trusted value that changed, by path. `null` means the value was removed or cleared. Anything not listed must stay the same, including every other device. `dispatches`, `results`, `intents` and `view` are the messages or presses the step produces, and a missing entry means none. `connection`, `caller`, `source` and `subscription` are trusted context from the test, never message fields. The state paths describe the case format and do not prescribe how your component stores data.

### States and transitions

| State | Starts with | Result | Cases |
| --- | --- | --- | --- |
| Success | A current, permitted request or a newer valid report | One dispatch and `sent`, or new playback state | `scenario/requests/tap`, `scenario/reports/order` |
| Empty | No devices, no report yet or idle playback | Nothing to act on and no invented data | `scenario/dashboard/empty`, `device-view/companion-silent`, `scenario/reports/playback-ends` |
| Partial | A valid core with an invalid optional field | The field is dropped and dependent features stop | `scenario/reports/negative-duration`, `scenario/identity/partial-details` |
| Failed | A definite failure at or after dispatch | `failed` with a code | `scenario/requests/definite-failure`, `scenario/requests/failed-later` |
| Retryable | A temporary condition | `rejected` or `failed` with `retryable`, and nothing is sent again | `scenario/requests/link-lost-before-dispatch`, `scenario/dashboard/reconnect-sends-nothing` |
| Unknown | Delivery that cannot be determined | `unknown`, never repeated | `scenario/requests/uncertain-delivery`, `scenario/requests/interrupted-long-press` |
| Invalid | Malformed, forbidden or late input | Rejected with accepted state unchanged | `scenario/reports/rejection-keeps-state`, `companion-report/raw-duplicate-key` |

### Add a case

1. Add the message to the contract's `messages.json`, or a `.raw` file for bytes that are not ordinary JSON. Use invented values only. `.gitattributes` keeps the bytes of raw files unchanged.
2. Work out the expected result from the [validation rules](contracts/validation-and-errors.md) and write it by hand. Never copy it from the model's output.
3. Add an entry with a unique ID to `cases.json`. Leave out a consumer only if its standard parser cannot detect the input.
4. Run the tests. If the model disagrees, decide from the rules which one is wrong.

Add a case for every confirmed defect where possible. Keep the ID when a case is corrected, because other components refer to it.

## Privacy

The scanner uses the pinned interpreter and standard library with project, config and environment file discovery disabled. Only setup may download the interpreter. No project virtual environment is required for scanning.

Run `make privacy` before staging. It checks the current worktree, including tracked files (even force-added ignored files) and non-ignored untracked files. It excludes Git history and ignored local state. Stage deletions and remove unsupported links or special files before rerunning. Git reports another clone or worktree inside the checkout as one unreadable entry, which fails as `SCAN_INCOMPLETE`. Only `.claude/worktrees/` is ignored, so keep others outside the checkout. Each eligible file goes to Gitleaks on standard input with full redaction and built-in rules. Up to four files are scanned at once. Gitleaks must report scanning every byte. It skips compressed and many binary formats, so those files fail as `SCAN_INCOMPLETE`. Standard input has no filename, so the built-in rules limited to PHP, Terraform, Kubernetes YAML and NuGet paths do not run. The repository rules cover PKCS #12 filenames instead. Repository-specific rules also check nested filenames, escapes and repeated percent encoding. This cannot detect every possible secret or encoding.

| Result | Action |
| --- | --- |
| `PRIVACY_OK` | Check the staged diff and metadata before pushing. |
| `PROHIBITED_FILE` | Keep credentials, configuration, signing files, backups and captures outside the checkout. Review the file rules in `scripts/check_privacy.py`. |
| `SECRET_DETECTED` | Inspect changes privately and remove the sensitive material. Revoke or rotate any exposed credential first. |
| `SCAN_INCOMPLETE` | Check Git status, permissions, file types, nested clones or worktrees, compressed or binary content and the pinned scanner installation. Retry after correcting the cause. |

Only the clean result succeeds. Never publish raw findings, filenames, paths or reports. Reproduce false positives with invented inputs and review narrow rule changes with regression tests.

## Run all checks

Run `make check` after setup. It checks the pinned uv, privacy, the locked environment, tool configuration, formatting, lint, types and coverage in that order. The coverage run includes the mandatory smoke test, so the suite runs once. Every stage must succeed. No verification target rewrites tracked files.

`SETUP_FAILED` or `ENVIRONMENT_INVALID` signals a version, setup or environment failure. Check tool versions, project metadata and the lockfile privately. Confirm access to public downloads during setup.

`CONFIG_INVALID` can occur during configuration checks or when coverage finishes. Inspect the mypy, Ruff, pytest and coverage settings in `pyproject.toml` privately. pytest options in `addopts` must come from pytest or an installed plugin, not `tests/conftest.py`. Strict mode requires `strict = true` as a TOML boolean. The checks reject configuration warnings even when the tool exits successfully. Configuration diagnostics can include rejected values, so the checks suppress them. Normal source errors remain visible after validation.

All pytest invocations, including the nested Git hook test, use `pyproject.toml` and ignore other pytest configuration files such as `pytest.ini`. Use a finite, nonnegative number of seconds for `faulthandler_timeout`. The configuration check validates that setting before tests run. A test that exceeds the limit is listed after the results as `Timeout` with its closest location in `tests/`. The timeout alone does not fail the run, because pytest lets the test continue.

Measurement and reporting use the file selected by pytest-cov’s `--cov-config` option. The coverage command adds a default `--cov` only when no selection remains in `addopts` or `PYTEST_ADDOPTS` after any `--cov-reset`. An explicit `--cov=app` or `--cov app` keeps its package selection. The Git inventory still determines which application files count. Verify the selected file is readable and the configured source modules are correct. A missing file or a warning about a module that never loaded fails verification before it can report passing coverage. Correct the settings and rerun the same command. A coverage `fail_under` limit applies to pytest-cov’s own measurement. The application result always uses the project thresholds above.

Make runs the suite once and buffers pytest output until the process exits. A test setup or hook error reports the closest location in `tests/` and the exception followed by `TESTS_INCOMPLETE`, even when code it called raised the error. This includes `sys.exit`, `pytest.exit`, `pytest.fail` and `pytest.skip`. Only printable messages present as literals in that test code are included. If pytest itself rejects the shared test code, the location is `tests/` with only the exception type. Check `tests/conftest.py` for a missing plugin, an unknown hook name or an invalid fixture. A run that ends early with a successful or unknown status shows the output so far and also fails with `TESTS_INCOMPLETE`. A crash reports its signal and the same status. The runner never retries a failed test to diagnose it. It suppresses raw tool errors and rejects diagnostics on pytest’s standard error stream even on exit zero. Ordinary assertions remain visible when that stream is clean.

GitHub Actions runs the same setup and check commands on pull requests and pushes to `main`. It also checks for tracked changes. The workflow has read-only contents access, persists no checkout credentials and needs no repository secrets. Only the `codecov` job can request an identity token, so never run repository code in it.

## Dependency maintenance

Dependabot checks the root uv project and GitHub Actions weekly and proposes updates against `main`. Review upstream release notes, source and compatibility. Inspect dependency and lock changes together, including transitive packages. Confirm action revisions belong to the intended release and review changes to permissions, credential handling and network access. Verify clean setup and passing PR checks before owner review and merge.

Dependabot runs its own uv, so `pyproject.toml` sets only a minimum version. `UV_VERSION` in the Makefile enforces the exact release for setup and checks.

Review the installer pins separately. For a uv or Gitleaks update, verify both platforms' release digests against the official repositories. Update the installer, version checks, documentation and any affected lock entries together. Test the installer in a fresh directory. Never disable a check to accept an update.
