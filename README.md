# Magoo PR

**Adversarial code review across AI tools and models, powered by Crossby.**

<img src="https://raw.githubusercontent.com/ivanviragine/magoo-pr/main/docs/images/magoo-pr.jpeg"
     width="400" alt="Magoo PR mascot inspecting code with a magnifying glass">

Magoo PR uses Crossby to run independent review passes with Claude Code,
Codex, Antigravity CLI, and other supported tools. Mix tools and models in
the same review by assigning them to different lenses and stages.
[Crossby](https://github.com/ivanviragine/crossby)

Each review starts with a blind, diff-only baseline and lens-focused reviewers.
A fresh challenger tries to refute their drafts. After reconciliation,
a **second challenge checks the proposed report**, including findings promoted
from the baseline. Magoo PR produces a report only when receipts verify that
the required turns completed and every candidate was accounted for.

- **Get evidence you can act on.** Findings include the location, trigger,
  impact, and suggested action. The report records why candidates were dropped
  and what still needs verification before release.
- **Choose who sees the code.** Assign tools, models, and effort by stage or
  review lens. Preview the provider companies and set an allowlist before any
  model runs.
- **Verify the next revision.** Compare with `--prior last` to keep finding IDs
  across reviews and check claimed fixes against the saved and current code.
- **Control what lands on GitHub.** Start with local drafts. When you choose to
  post, Magoo checks the PR revision and inline anchors, skips equivalent
  comments, and submits a single review.

## Get started

```bash
uv tool install magoo-pr
magoo tools
magoo local -r quick
magoo report last --open
```

You need Python 3.11+, Git, and at least one headless AI CLI supported by Crossby
(Claude Code, Codex, Antigravity CLI, Cursor, Copilot, or OpenCode) with provider
authentication. Magoo PR installs Crossby as a dependency. GitHub PR reviews and
posting also require an authenticated `gh` CLI.

`magoo local` captures uncommitted changes in a disposable worktree and leaves
your checkout, index, branch, and stash alone. Each recipe runs the full review
sequence. `quick` uses medium effort and a concise reporting policy.

| Target | Command |
| --- | --- |
| Uncommitted changes | `magoo local` or `magoo local --staged` |
| A branch against a base | `magoo branch feat/retry-backoff --base main` |
| A GitHub pull request | `magoo pr 2469` or `magoo pr https://github.com/OWNER/REPO/pull/2469` |
| A stashed change | `magoo stash 'stash@{0}'` |
| Guided launcher | `magoo start` |

`magoo start` accepts a PR number or GitHub link, then lets you choose the
tool, model, and effort after selecting a recipe. Run from a Git checkout or
point to one with `-C`.

## Preview and tune a review

```bash
magoo check pr 2469 -r deep --post never
magoo explain -r deep --stage final-challenge
```

`check` lists the resolved seats, provider routes, and backend restrictions
without starting a model. Run the command it prints with `--plan` to require the
review to match the preview. `deep` runs four specialist reviewer seats across
Codex, Claude, and Antigravity CLI. Use `standard` for a single reviewer covering
all nine lenses, `paranoid` for high-impact changes, or `ci` for concise P0/P1
reporting.

You can assign a different model to Phase 9 without writing YAML.

```bash
magoo check pr 2469 -r standard --tool claude \
  --seat security:claude:claude-opus-5.5:high \
  --seat correctness,concurrency:codex:gpt-6.2:xhigh \
  --final-challenge-tool codex --final-challenge-model gpt-6.2 \
  --final-challenge-effort high --providers openai,anthropic --post never
```

Use `magoo recipe new my-team --from deep --user` to save a reusable recipe,
`magoo recipe new my-team --interactive --user` to build one, or
`magoo pr --help` for the per-run options. [Configuration and recipes](docs/configuration.md)

## Work with the results

```bash
magoo runs
magoo report last --open
magoo resume 3
magoo local --prior last
magoo post last --walk
```

Markdown, HTML, JSON, and receipt artifacts live under
`~/.magoo/projects/<repo>-<hash>/runs/<N>/` by default. For CI or a coding agent,
run a target command with `--json` and use the exit code and receipt status.
`magoo setup` installs the bundled review and recipe skills for supported
coding agents. Add `--global` to install them for your user account.
[Artifacts and exit codes](docs/artifacts-and-exit-codes.md) ·
[GitHub comment delivery](docs/comment-delivery.md)

The receipts verify that the required review stages completed, the baseline
seal held, and assigned lenses and candidates were accounted for. Evidence
quality still depends on the models and the material they could inspect.
Magoo asks Crossby to enforce read-only turns and reports the blind baseline's
isolation status for the selected backend.
[Trust, isolation, and known limits](docs/trust-and-isolation.md)

## Contributing

Run the tests, Ruff, mypy, and package checks before opening a PR.
[Contribution guide](CONTRIBUTING.md)

Magoo is MIT licensed.
