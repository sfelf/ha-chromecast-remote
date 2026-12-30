# Contributing to HA Chromecast Remote

Follow the [development and testing guide](docs/testing.md) to install the pinned tools and run the same checks as CI.

## Plan and review

- Track each change in a GitHub issue with a clear outcome, limits, acceptance checks and direct prerequisites.
- Use GitHub's native **Blocked by** relationships. Update the issue body and relationships together when sequencing changes. Verify both before starting dependent work.
- Branch from the current default branch. Keep changes scoped to the issue. Include validation commands, results and known limitations in the pull request.
- Agree on shared interface changes before updating a producer or consumer. Include tests for missing, conflicting, stale and unknown values as well as valid data.
- Review the staged diff, filenames, author and committer before pushing. Use an appropriate GitHub no-reply email for public work.

## Merging into `main`

A GitHub ruleset protects the default branch. Its bypass list is empty, so the rules also apply to the repository owner.

- Changes reach `main` only through a pull request. Squash is the only merge method.
- The `verify` job in [ci.yml](.github/workflows/ci.yml) must pass on the latest commit. Only a result from GitHub Actions counts.
- The branch must be up to date with `main`. After another pull request merges, update your branch and wait for `verify` to pass again.
- All review threads must be resolved.
- Force-pushes to `main` and its deletion are blocked.

The ruleset prevents accidents and requires no approvals. Review and merging by the repository owner is a convention that it does not enforce.

Renaming or splitting `verify` requires a matching ruleset update by the repository owner. Pull requests stay blocked while a required check does not report. Coordinate the update with the pull request that changes the job.

Never let `verify` be skipped, because GitHub treats a skipped job as passing. Do not give it a condition that can be false. If it needs other jobs, run it with `if: ${{ always() }}` and make it fail unless every one of them succeeded.

## Privacy applies everywhere

Every commit, branch name, issue, pull request, review, comment, attachment and build log is public. Use entirely synthetic fixtures and examples.

Never share credentials, pairing data, tokens, private addresses, local paths, installation identifiers, personal names from device data, real search text, viewing history, screenshots of personal dashboards, raw logs or configuration exports. Keep signing material and production backups outside the checkout.

Reproduce problems in a disposable environment. Describe the steps, expected behavior and observed result using invented labels. Inspect generated files and metadata as carefully as source. If something sensitive appears during review, refer only to the location and category. Do not quote it.

Do not post sensitive security reports in public issues. Use a private reporting channel if available. If a credential was exposed, revoke or rotate it promptly.

## License

By submitting a contribution, you agree to license it under `AGPL-3.0-or-later`, the same license as the project. See [LICENSE](LICENSE).
