# Contributing to Magoo PR

## Development setup

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), and Git. PR-target
tests use local Git remotes.

```bash
git clone https://github.com/ivanviragine/magoo-pr.git
cd magoo
uv sync --all-extras --locked
```

## Checks

| Command | Purpose |
| --- | --- |
| `./scripts/test.sh` | Full test suite |
| `./scripts/check.sh` | Ruff lint/format check and mypy |
| `./scripts/check.sh --lint` | Ruff lint/format check only |
| `./scripts/check.sh --types` | Mypy only |
| `./scripts/fmt.sh` | Apply Ruff fixes and formatting |
| `./scripts/check-package.sh` | Build, inspect, and clean-install wheel and sdist |
| `./scripts/check-all.sh` | Full tests and static checks |

Install the optional local hook with `uv run pre-commit install`. It runs Ruff,
basic file checks, and mypy before a commit.

## Pull requests

Use Conventional Commit titles. `feat:` and `update:` imply a minor release;
`fix:`, `docs:`, `refactor:`, `chore:`, `test:`, `ci:`, and similar maintenance
types imply a patch release; a `!` after the type denotes a major release.

Keep the CLI layer thin: command modules parse Typer input and delegate to
targets, session orchestration, delivery, or reporting modules. Preserve the
review contract—source working trees must remain untouched, and any target
snapshot or safety relaxation must be explicit and test-covered. Repository
configuration must come from the target's pinned trusted Git tree, and a
related repository must never reach an adapter as a writable trusted directory.

## Releases

The first public release uses a manually pushed tag. Later releases can use
Conventional Commit automation. Create release tags from a verified `main`
checkout.

### Cut a release

Release automation is opt-in. For a manual release, run
`uv run python scripts/auto_version.py patch` without `--push` on a release
branch. Choose `minor` for a compatible feature and record compatibility
changes in the release notes. The script creates a local tag. Push just the
branch with `git push --no-follow-tags -u origin HEAD` and review it in a PR.

After the PR merges and required CI succeeds, check out the exact merged
commit. Verify the version with
`uv run python scripts/release_preflight.py --tag vX.Y.Z` and confirm that
`git ls-remote origin refs/tags/vX.Y.Z` returns no ref. Update the
unpublished local tag on the verified merged commit, then push just that tag.

```bash
git tag -a -f vX.Y.Z -m "Magoo PR vX.Y.Z"
git push origin refs/tags/vX.Y.Z
```

For a published version that needs correction, cut a new version.

`publish.yml` checks the tagged source, runs the quality gate, smoke-tests
the distributions, and uploads with PyPI Trusted Publishing. It creates
GitHub release notes after the upload. PyPI holds the distributions. The
publisher is `ivanviragine/magoo-pr`, `publish.yml`, environment `pypi`,
restricted to version tags.

```bash
uv tool run --from magoo-pr==X.Y.Z magoo --version
```

To opt into automatic Conventional Commit releases, install a GitHub App with
repository Contents write and Pull requests read. Configure the release App
secrets, set `RELEASE_AUTOMATION_ENABLED` to `true`, and grant only that app
an exception to the main-branch rule for its version commit. The workflow
derives the bump from merged PRs and pushes the version commit and tag
atomically.

### Recovery

| Situation | Operator action |
| --- | --- |
| PyPI name unavailable | Stop before tagging and make the distribution-name decision explicitly; preserve the `magoo` import and command unless that decision changes them. |
| Trusted Publisher/OIDC fails | Compare the pending publisher owner, repository, workflow, and environment to the checklist; correct external configuration, then rerun the same immutable tag workflow. |
| Tag or release already exists | Do not replace it. Inspect its commit and workflow runs; the release workflow keeps an existing release and PyPI publishing uses safe duplicate handling. |
| PyPI upload succeeded but GitHub Release is missing | Rerun the failed release-notes job in the same publishing run; it reuses the validated tag. Never rebuild a different commit for the same version. |
