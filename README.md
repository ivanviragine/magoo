# Magoo PR

**Pull request review with independent challenges to proposed findings, powered by Crossby.**

<p align="center">
  <img src="https://raw.githubusercontent.com/ivanviragine/magoo-pr/main/docs/images/magoo-pr.jpeg"
     width="400" alt="Magoo PR mascot inspecting code with a magnifying glass">
</p>

## Review from your coding agent

You’ll need Python 3.11+, Git, and a supported AI CLI signed in to its provider.
For GitHub PRs and posting comments, also sign in with `gh auth login`. From
your Git checkout:

```bash
uv tool install magoo-pr
magoo setup
```

`magoo setup` proposes tools, models, and effort for the built-in recipes and
lets you edit any seat. The bundled Magoo skills can guide you through those
choices in your coding agent. Use `magoo setup --review-defaults` to open
just the recipe editor.

Open or reload the project in your coding agent and ask:

> Use the Magoo skill to review my staged changes. Show me the reviewer plan before running.

The `magoo` skill can review local edits, branches, stashes, or PRs. It previews
the reviewers and which providers receive the code, runs the approved plan,
and reports the findings in your session. Ask it to recheck your fixes or
preview comments before posting to GitHub.

Preview the plan to see which providers receive the diff and what repository
access each reviewer gets. Use a provider allowlist when the code may go only
to particular companies. Review reports and drafts are stored locally and
can include code excerpts. See [Trust and isolation](https://github.com/ivanviragine/magoo-pr/blob/main/docs/trust-and-isolation.md)
before reviewing sensitive code.

Use `$magoo` in Codex, `/magoo` in Claude Code or Antigravity CLI, or name the
skill in your prompt. `magoo-recipe` helps you customize reviewer roles, models,
and provider limits. To install for one host, use `magoo setup --tool codex`
(also `claude`, `antigravity`, `cursor`, or `copilot`). Add `--global` to
install into your account’s skill directories. After upgrading, rerun setup
with `--force` if you want to replace the installed skill files.

## Review in the browser

```bash
magoo ui
```

Paste a PR link or enter its number, choose a recipe, preview the plan, and
start the review. Use **New review** to run another PR in its own tab. Each tab
shows its own progress and can be stopped independently. After a review finishes,
open its report in the workspace or choose **Post to GitHub**. Keep, edit, or
copy drafts, then preview and confirm one GitHub review.
Use **Recipes** to read existing YAML or save a project draft from a template.

## Review from the terminal

To review a PR from the terminal, pass its URL.

```bash
magoo pr https://github.com/OWNER/REPO/pull/123 --post draft
```

`magoo pr` runs the review and prints a findings summary. `--post draft` keeps
the report and draft comments local. Open the full report after the run.

```bash
magoo report last --open
```

The browser report opens the highest-priority blocking finding and keeps the
rest collapsible. Search by finding ID, title, or file, then inspect the reviewed
lines and the final challenge. Copy a finding, code suggestion, or draft comment
to use in your editor or coding agent.

When you’re ready to share findings, run `magoo post last --walk` to keep, edit,
or skip each draft comment and approve the final GitHub review.
[GitHub comment delivery](https://github.com/ivanviragine/magoo-pr/blob/main/docs/comment-delivery.md)

Use `magoo pr 123 --post draft` if the PR is in the current repository. Pass
`-C path/to/repo` to point Magoo at a checkout from another directory.

For a guided setup, run `magoo start`, select **Pull request**, and paste the
link. After choosing a recipe, use **Change global tool / model / effort**
to customize the run before you confirm it.

## What does `magoo check` do?

`magoo check` is an optional preview. It resolves the PR and shows which
recipe, tools, models, and providers Magoo will use. It flags configuration
problems and stops before starting any AI review sessions.

```bash
magoo check pr https://github.com/OWNER/REPO/pull/123 --post draft
```

Use the `magoo pr ... --plan ...` command it prints to require the review
inputs and settings to match the preview.

## How Magoo reviews

Magoo uses Crossby to run Codex, Claude Code, Antigravity CLI, Cursor, Copilot,
or OpenCode. A recipe assigns tools and models to review stages and specialist
lenses, so one PR can get independent perspectives from different providers.
[Crossby](https://github.com/ivanviragine/crossby)

Every review starts with a blind, diff-only baseline and a lens-focused pass.
A fresh challenger tries to refute draft findings, then a second challenge
checks the proposed final report. Magoo reports findings only after receipts
verify that the required stages completed and every candidate was accounted for.
Findings include the location, trigger, impact, and suggested action.
[Trust, isolation, and known limits](https://github.com/ivanviragine/magoo-pr/blob/main/docs/trust-and-isolation.md)

## More ways to use Magoo

Review reports show provider-reported input, output, cache, and total token counts
by tool. Each metric shows how many turns reported it, including failed attempts.
Missing counts are unavailable and reported zeros stay zero. Cache counts retain
the tool's accounting semantics. `report.json` includes these values under
`usage.tokens_by_tool`.

- **Tune a review.** Use `-r quick` for medium-effort turns and concise findings,
  or set `--tool`, `--model`, and `--effort` on the command line.
  [Configuration and recipes](https://github.com/ivanviragine/magoo-pr/blob/main/docs/configuration.md)
- **Review changes before opening a PR.** Run `magoo local` for uncommitted
  changes, `magoo branch <ref>` for a branch, or `magoo stash 'stash@{0}'` for a stash.
- **Follow up on a revision.** Pass `--prior last` to carry findings forward
  and check which fixes are supported by the new code.
  [Artifacts and exit codes](https://github.com/ivanviragine/magoo-pr/blob/main/docs/artifacts-and-exit-codes.md)

## Contributing

Run the tests, Ruff, mypy, and package checks before opening a PR.
[Contribution guide](https://github.com/ivanviragine/magoo-pr/blob/main/CONTRIBUTING.md)

Magoo is MIT licensed.
