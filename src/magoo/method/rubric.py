"""Canonical review-skill v1.15 rubrics: challenge, reconcile, classification, gotchas."""

from __future__ import annotations

GOTCHAS_TEXT = """\
## Gotchas

- **Trust the code over the PR description.** Descriptions drift, lie, or lag.
- **A green diff is not a reviewed diff.** Read full functions and both sides of a
  call, not just the highlighted lines.
- **Don't turn pre-existing debt into this PR's work.** Report it only when this PR
  worsens it, makes merging unsafe, or the user explicitly asked for debt review.
- **Verify before asserting.** Never report a bug you couldn't trace to a concrete
  failure. "This looks risky" without a path is a question, not a finding.
- **Deleted code is a change too.** Review removed lines and their callers, not just
  additions — a deletion can strand callers or drop a guard.
- **A quiet review is a good review.** Empty sections are a success — omit them. Don't
  manufacture nits, observations, or watch items.
- **Possibility isn't probability.** Don't flag "X could be `None` / the list could be
  empty / the config could be missing" without a real path that produces it. If the
  only way to hit it is a state that would already have broken the system (dominance),
  or it's not introduced or worsened by this PR, drop it. Establish this by digging.
- **A missing test is not automatically a finding.** Report a test gap only when the PR
  changes risky behavior, existing coverage would miss a realistic regression, and a
  focused test is the appropriate mitigation.
- **Priority is stable; release context is not.** A hotfix can justify only an
  explicit, user-approved risk acceptance with an owner and follow-up; it never
  silently lowers a P0/P1.
- **Reportability comes before completeness.** A true but irrelevant, unactionable,
  duplicate, or pre-existing concern is not a useful review finding."""

CHALLENGE_RUBRIC = """\
## Adversarial Challenge Rubric (Phase 5)

Your sole job is to attack every candidate finding. Do not trust the candidates; do not
rubber-stamp them and do not discard them casually — **verify each one in the real code**:

- **Refute first.** What would have to be true for this to be a real bug? Is it actually
  true in the codebase? Construct the concrete input/state/call sequence that triggers it.
  No demonstrable path → `unconfirmed`, never `confirmed`.
- **Re-check false positives:** existing guards elsewhere, framework behavior, a caller
  that already handles the case.
- **Plausibility, not just possibility.** "It's typed `Optional`, so it could be `None`"
  is not a bug. Find the invariant — what does a real caller/path produce? Establish this
  by opening and reading code, not asserting.
- **Dominance.** If the failure can only happen after something more fundamental has
  already broken, it adds no distinct risk — mark `dropped`.
- **Specificity.** Does this change introduce or worsen it, or is it systemic/pre-existing?
  Pre-existing and not worsened → mark `dropped`.
- **Reportability gate.** Confirm only if real, attributable, meaningful, actionable, and
  distinct. A plausible-but-wrong finding costs the author trust and time — kill it here."""

RECONCILE_RUBRIC = """\
## Reconciliation Rubric (Phase 7)

Compare the two independent witnesses — the sealed blind baseline (`B*`) and the confirmed
method findings (`F*`):

- **In both** → high confidence; link the baseline ID(s) and finding ID(s) and keep.
- **Baseline only** → an instinct the structured method missed. Open the real code now and
  investigate it with full Phase 5 rigor (plausibility, dominance, specificity, reportability).
  Set `promoted: true` ONLY if it survives full refutation; otherwise set `promoted: false`
  with the reason.
- **Method only** → a finding instinct didn't flag. Sanity-check that it is not an
  over-thought artifact of the process; set `kept: true` or `kept: false` with the reason.

Every baseline item (`B*`) and every confirmed method finding (`F*`) MUST be explicitly
addressed by ID — never silently omit one."""

CLASSIFICATION_RUBRIC = """\
## Reportability Gate & Classification Rubric (Phase 8)

### Reportability gate (apply before priority)
Report an item only when all five are true:
1. **Real** — evidence and a concrete triggering path establish the problem.
2. **Attributable** — this change introduced or materially worsened it.
3. **Meaningful** — its expected impact is worth the author's attention now.
4. **Actionable** — a specific fix, decision, or release check exists.
5. **Distinct** — it is not duplicate or dominated by a more fundamental finding.

Drop the item if any condition fails. Pre-existing debt not worsened by the change,
generic style advice, policy asides, and watch items belong in `dropped`.

### Priority (action required — never reweighted by hotfix urgency)
- **P0 — block merge.** Proven PR-introduced security, data-loss, contract, or
  production-breaking risk. Do not merge without a fix.
- **P1 — fix before merge.** Confirmed PR-introduced regression on a realistic path with
  material impact.
- **P2 — follow-up, not blocking.** Confirmed bounded defect with a concrete deferred action.
- **P3 — nit / maintainability.** Local readability or style suggestion (included in JSON if
  genuine; Magoo's reporting filter decides whether to surface P3).

### Severity (optional internal diagnostic)
`Blocker` | `Major` | `Minor` | `Nit` (weighs impact x plausibility).

### Release checks (not defects)
Report a release check only when code inspection cannot establish a necessary verification
or decision for this release (must name action, owner, and why it matters)."""
