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

### Bootstrap `v0.1.0` once

`bootstrap` tags the synchronized initial version. Run it from a clean checkout
of `main` whose `HEAD` matches the configured push remote's `main`.

```bash
git switch main
git pull --ff-only
uv run python scripts/auto_version.py bootstrap --dry-run
uv run python scripts/auto_version.py bootstrap --push
```

The command requires synchronized `pyproject.toml`, `src/magoo/__init__.py`,
and `uv.lock` versions; requires exactly `0.1.0`; refuses a dirty, detached, or
stale checkout; fetches remote tags; and refuses any existing `v0.1.0` tag. It
creates an annotated tag and pushes only that tag when `--push` is supplied.

Before running it, complete this external checklist:

- Confirm the exact `main` commit has green required CI checks.
- Confirm that the `magoo-pr` distribution name is available on PyPI. A pending
  publisher does not reserve a name; if it is unavailable, stop and make a
  distribution-name decision without renaming the `magoo` import or console
  command by accident.
- Configure PyPI's pending Trusted Publisher for project `magoo-pr`, owner
  `ivanviragine`, repository `magoo-pr`, workflow `publish.yml`, and
  environment `pypi`.
- Configure the GitHub `pypi` environment with a deployment rule that allows
  version tags matching `v*`. The publishing job requests short-lived PyPI
  credentials through GitHub Actions OIDC.
- Check that Actions is enabled and `publish.yml` is available on `main`.

After the tag push, inspect the `Publish to PyPI` workflow. It validates the
exact tag and runs the full quality gate once, builds and smoke-tests the
distributions, publishes to PyPI, and only then calls `release.yml` to create
the GitHub Release notes. `release.yml` is a reusable workflow, not a second
tag-triggered validation run. A failed validation or upload cannot start it.
To retry publishing, rerun the original tag-triggered workflow. To start a new
run for an existing tag, dispatch the workflow at that same tag ref.

```bash
gh workflow run publish.yml --ref v0.1.0 -f tag=v0.1.0
```

After publishing, install `magoo-pr==0.1.0` in a clean environment and run `magoo --version`,
`magoo --help`, and `./scripts/check-package.sh` from the tagged checkout
before enabling automation. GitHub Releases intentionally contain generated
release notes only; PyPI is the sole source of distribution files.

### Enable later Conventional Commit releases

After `v0.1.0` is visible on both GitHub and PyPI, create and install a release
GitHub App with repository Contents write access and Pull requests read
access. Configure the `RELEASE_APP_ID` and `RELEASE_APP_PRIVATE_KEY` secrets
and set the `RELEASE_AUTOMATION_ENABLED` repository variable to `true` when
you want automatic releases. The App token lets version tags trigger the
publish workflow.

`auto-version.yml` derives the highest Conventional Commit bump across PR
titles in the triggering event's Git ancestry since the last release tag, then
atomically pushes one version commit and its annotated tag. This keeps a delayed
run from losing an earlier feature bump or depending on a specific merge
strategy. Operators can also make a later deliberate release locally:

```bash
uv run python scripts/auto_version.py patch --push  # or minor / major
```

That command updates both source version declarations and `uv.lock`, commits
`chore: bump version to vX.Y.Z`, and atomically pushes the branch and its new
tag to the configured push destination. If the remote rejects the push, the
commit and tag remain local for retry. The tagged workflows reject malformed tags or mismatched
source and lock metadata before creating a GitHub Release or requesting
PyPI OIDC credentials.

### Recovery

| Situation | Operator action |
| --- | --- |
| PyPI name unavailable | Stop before tagging and make the distribution-name decision explicitly; preserve the `magoo` import and command unless that decision changes them. |
| Trusted Publisher/OIDC fails | Compare the pending publisher owner, repository, workflow, and environment to the checklist; correct external configuration, then rerun the same immutable tag workflow. |
| Tag or release already exists | Do not replace it. Inspect its commit and workflow runs; the release workflow keeps an existing release and PyPI publishing uses safe duplicate handling. |
| PyPI upload succeeded but GitHub Release is missing | Rerun the failed release-notes job in the same publishing run; it reuses the validated tag. Never rebuild a different commit for the same version. |
