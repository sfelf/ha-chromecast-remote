# Contributing to HA Chromecast Remote

Follow the [development and testing guide](docs/testing.md) to install the pinned tools and run the same checks as CI.

## Plan and review

- Track each change in a GitHub issue with a clear outcome, limits, acceptance checks and direct prerequisites.
- Use GitHub's native **Blocked by** relationships. Update the issue body and relationships together when sequencing changes. Verify both before starting dependent work.
- Branch from the current default branch. Keep changes scoped to the issue. Include validation commands, results and known limitations in the pull request.
- Agree on shared interface changes before updating a producer or consumer. Include tests for missing, conflicting, stale and unknown values as well as valid data.
- Review the staged diff, filenames, author and committer before pushing. Use an appropriate GitHub no-reply email for public work.

## Privacy applies everywhere

Every commit, branch name, issue, pull request, review, comment, attachment and build log is public. Use entirely synthetic fixtures and examples.

Never share credentials, pairing data, tokens, private addresses, local paths, installation identifiers, personal names from device data, real search text, viewing history, screenshots of personal dashboards, raw logs or configuration exports. Keep signing material and production backups outside the checkout.

Reproduce problems in a disposable environment. Describe the steps, expected behavior and observed result using invented labels. Inspect generated files and metadata as carefully as source. If something sensitive appears during review, refer only to the location and category. Do not quote it.

Do not post sensitive security reports in public issues. Use a private reporting channel if available. If a credential was exposed, revoke or rotate it promptly.
