"""Canonical review lenses from review-skill v1.15."""

from __future__ import annotations

from collections.abc import Sequence

LENSES: tuple[str, ...] = (
    "correctness",
    "error-handling",
    "concurrency",
    "security",
    "data-contracts",
    "interfaces",
    "performance",
    "tests",
    "config-rollout",
)

LENS_DEFINITIONS: dict[str, tuple[str, str]] = {
    "correctness": (
        "Correctness",
        """\
- Off-by-one, boundary, and empty-collection cases. What happens on 0, 1, and many?
- Null / None / undefined and optional fields that the code assumes are present.
- Comparison operators — `<` vs `<=`, `==` vs `is`, truthiness vs explicit checks.
- Does the change actually do what the PR claims? Trace one full happy path by hand.""",
    ),
    "error-handling": (
        "Error handling & failure modes",
        """\
- Every external call (network, DB, filesystem, subprocess) can fail — is it handled?
- Swallowed exceptions, bare `except`, errors logged but not surfaced.
- Partial failure: does the operation leave state half-written? Is it idempotent /
  retry-safe where it needs to be?
- Error messages that leak internals (stack traces, secrets, PII).""",
    ),
    "concurrency": (
        "Concurrency & ordering",
        """\
- Shared mutable state touched from multiple paths → races.
- Async/await correctness: unawaited coroutines, blocking calls on the event loop.
- Ordering assumptions between operations that aren't actually guaranteed.""",
    ),
    "security": (
        "Security",
        """\
- Untrusted input reaching a query, shell, path, deserializer, or template
  (injection). Are queries parameterized?
- AuthZ/AuthN checks present on every new endpoint or privileged path.
- Secrets in code, logs, or committed config.
- SSRF, path traversal, unsafe redirects on any URL/path built from input.""",
    ),
    "data-contracts": (
        "Data & contracts",
        """\
- Schema/migration changes: backward compatible? Safe to roll back? Applied in the
  right order relative to code?
- API/response shape changes that break existing callers or clients.
- Semantics of values (units, sign, currency, timezone, enum meaning) preserved
  across the change.""",
    ),
    "interfaces": (
        "Interfaces & blast radius",
        """\
- Changed shared function/type → check every caller, not just the diff.
- Cross-service or cross-repo contracts kept in sync (request/response, event
  payloads, feature flags).
- Deleted/renamed symbols: are all references updated? Any stranded callers?""",
    ),
    "performance": (
        "Resource & performance",
        """\
- N+1 queries, unbounded loops/collections, work done per-item that should be batched.
- Leaks: files, connections, subscriptions, timers not closed.
- New hot-path cost, added latency, or synchronous work that should be async.""",
    ),
    "tests": (
        "Tests & observability",
        """\
- Where the PR changes risky behavior, is it covered by a test that would actually
  fail if it regressed? A missing test alone is not a finding; establish the realistic
  regression and why a focused test is the right mitigation.
- Do tests assert behavior, or just that code runs? Any tests weakened/deleted to
  make the change pass?
- Logging/metrics/tracing adequate to debug this in production.""",
    ),
    "config-rollout": (
        "Config, flags & rollout",
        """\
- New config/env/secret documented and present in every environment it must run in.
- Feature flags default to a safe value; the off-path still works.
- Change is deployable and reversible without a coordinated multi-step dance (or
  that dance is documented).""",
    ),
}


def lens_heading(slug: str) -> str:
    """Return the human-facing heading for a canonical lens slug."""
    return LENS_DEFINITIONS[slug][0]


def normalize_lens(value: str) -> str | None:
    """Resolve a lens slug or heading (case-insensitive) to its canonical slug."""
    cleaned = value.strip().lower()
    if cleaned in LENS_DEFINITIONS:
        return cleaned
    for slug, (heading, _) in LENS_DEFINITIONS.items():
        if heading.lower() == cleaned:
            return slug
    return None


def render_lenses(lenses: Sequence[str], *, weighted: Sequence[str] = ()) -> str:
    """Render the assigned lenses, highlighting any weighted lenses."""
    weighted_set = set(weighted)
    parts: list[str] = []
    for slug in lenses:
        heading, bullets = LENS_DEFINITIONS[slug]
        tag = " (WEIGHTED — dig deeper here)" if slug in weighted_set else ""
        parts.append(f"### `{slug}` — {heading}{tag}\n{bullets}")
    return "\n\n".join(parts)
