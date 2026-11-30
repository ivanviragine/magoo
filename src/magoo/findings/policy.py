"""Deterministic Python reporting filter and CI exit-code mapping."""

from __future__ import annotations

from collections.abc import Sequence

from magoo.findings.models import Finding, HeldBackFinding, RunOutcome
from magoo.recipes.models import PRIORITY_ORDER, ReportingPolicy

EXIT_CLEAN = 0
EXIT_P1 = 1
EXIT_P0 = 2
EXIT_HARNESS_ERROR = 3
EXIT_GATE_FAILED = 4
EXIT_DELIVERY_FAILED = 5


def finding_sort_key(finding: Finding) -> tuple[int, str, str, str, str, str, str]:
    """Stable ordering independent of model output order (P0 first)."""
    return (
        finding.rank,
        finding.title.casefold(),
        finding.location.casefold(),
        finding.evidence.casefold(),
        finding.action.casefold(),
        finding.id.casefold(),
        finding.id,
    )


def apply_policy(
    raw_findings: Sequence[Finding],
    reporting: ReportingPolicy,
) -> tuple[list[Finding], list[HeldBackFinding]]:
    """Filter new open findings by min_priority, confidence, and max_findings.

    Earlier (carried-over) findings that are resolved or dismissed stay in the
    reported list for full auditability. P0 findings are never dropped by
    ``max_findings``.
    """
    preserved: list[Finding] = []
    candidates: list[Finding] = []
    held_back: list[HeldBackFinding] = []
    minimum_rank = PRIORITY_ORDER[reporting.min_priority]

    for finding in sorted(raw_findings, key=finding_sort_key):
        if finding.status in {"refuted", "unconfirmed"}:
            continue
        if finding.status != "open":
            preserved.append(finding)
            continue
        reasons: list[str] = []
        if finding.rank > minimum_rank:
            reasons.append(f"priority {finding.priority} is below {reporting.min_priority}")
        if finding.confidence < reporting.confidence:
            reasons.append(f"confidence {finding.confidence} is below {reporting.confidence}")
        if reasons:
            held_back.append(HeldBackFinding(finding=finding, reason="; ".join(reasons)))
        else:
            candidates.append(finding)

    candidates = sorted(candidates, key=finding_sort_key)
    if reporting.max_findings:
        p0 = [item for item in candidates if item.priority == "P0"]
        rest = [item for item in candidates if item.priority != "P0"]
        slots = max(reporting.max_findings - len(p0), 0)
        kept = [*p0, *rest[:slots]]
        for dropped in rest[slots:]:
            held_back.append(
                HeldBackFinding(
                    finding=dropped,
                    reason=(
                        f"maximum findings cap ({reporting.max_findings}); "
                        "P0 findings are never dropped by the cap"
                    ),
                )
            )
    else:
        kept = candidates

    return [*kept, *preserved], held_back


def exit_code_for(*, receipts_passed: bool, outcome: RunOutcome | None) -> int:
    """Map run outcome + receipts onto deterministic CI exit codes."""
    if not receipts_passed:
        return EXIT_GATE_FAILED
    if outcome is None:
        return EXIT_HARNESS_ERROR
    counts = outcome.counts()
    if counts["P0"]:
        return EXIT_P0
    if counts["P1"]:
        return EXIT_P1
    return EXIT_CLEAN
