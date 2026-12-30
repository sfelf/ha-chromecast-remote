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

Every Make target requires the pinned uv and runs the privacy scan before project discovery. After a clean scan, standalone checks and `make format` use the same locked environment and configuration checks as `make check`. Run `make setup` first. Tests use the locked development dependency `tomli-w` to write disposable copies of the project settings with only the critical module list cleared. In those copies, a stand-in replaces Gitleaks unless the test is about scanning. The privacy tests, `make setup` and `make check` always run the real scanner.

- `make format` applies Ruff formatting. Run it only when you intend to edit files.
- `make format-check` checks formatting without edits.
- `make lint` checks Python code with Ruff.
- `make typecheck` passes the Python source and stub files in the Git inventory to strict mypy, including tests and tools.
- `make test` runs pytest offline and requires the schema smoke test to pass. The smoke test accepts an integer and rejects a string using a local Draft 2020-12 schema. Missing, skipped and empty runs fail verification. For focused debugging, run `make verify-environment` first. After it passes, run `.venv/bin/python -m pytest -c pyproject.toml tests/test_environment.py` on the same checkout.

## Application coverage

`make coverage` runs the same required tests once. Type checking and coverage reporting start from the same Git inventory of tracked and non-ignored untracked files. An ignored build product stays out of both input lists until added to Git, even with `git add -f`. Coverage counts application modules that tests never import. Keep tests in `tests/` and development helpers in `scripts/`. Both are excluded from application coverage. Review any new exclusions or source layouts. Without application code, successful tests report **unmeasured** with no application percentage.

At least 90% of all statement and branch opportunities combined must execute. Comparisons use exact counts. Every designated critical module must cover 100% of its branch destinations and statements, so untested code without branches also fails. Add its exact repository-relative Python path to `tool.foundation.critical` in `pyproject.toml` in the PR introducing isolation, authorization, validation, identity, targeting, privacy or retry decisions in production. Review moves and removals explicitly. The initial list is empty. Missing modules or incomplete reports fail the check. Restore the inventory or measurement and rerun from clean inputs.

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

The checks use pytest-cov’s parsed `--cov-config` option, including values from `addopts`, for measurement and the final report. pytest settings come only from `pyproject.toml`, so the checks ignore files such as `pytest.ini`. Verify the selected file is readable and the configured source modules are correct. A missing file or a warning about a module that never loaded fails verification before it can report passing coverage. Correct the settings and rerun the same command.

Make buffers pytest output until the process exits. A diagnostic on pytest’s standard error stream fails the check and suppresses both streams, even on exit zero. Ordinary assertions remain visible when the diagnostic stream is clean. If pytest stops unexpectedly, the checks run it again without coverage. `TESTS_INCOMPLETE` means it stopped again and follows the full output, which usually points to `tests/conftest.py`, a hook or a crash. `CONFIG_INVALID` means it stopped only with coverage enabled.

GitHub Actions runs the same setup and check commands on pull requests and pushes to `main`. It also checks for tracked changes. The workflow has read-only contents access, persists no checkout credentials and needs no repository secrets.

## Dependency maintenance

Dependabot checks the root uv project and GitHub Actions weekly and proposes updates against `main`. Review upstream release notes, source and compatibility. Inspect dependency and lock changes together, including transitive packages. Confirm action revisions belong to the intended release and review changes to permissions, credential handling and network access. Verify clean setup and passing PR checks before owner review and merge.

Dependabot runs its own uv, so `pyproject.toml` sets only a minimum version. `UV_VERSION` in the Makefile enforces the exact release for setup and checks.

Review the installer pins separately. For a uv or Gitleaks update, verify both platforms' release digests against the official repositories. Update the installer, version checks, documentation and any affected lock entries together. Test the installer in a fresh directory. Never disable a check to accept an update.
