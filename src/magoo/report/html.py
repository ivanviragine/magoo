"""Self-contained report.html, report.md, and report.json generation."""

from __future__ import annotations

import html
from typing import Any

from magoo import store
from magoo.engine import routes
from magoo.engine.plan import Plan
from magoo.engine.receipts import RunReceipts
from magoo.findings.models import Finding, RunOutcome

_STYLE = """
body{font:15px/1.5 system-ui,-apple-system,sans-serif;max-width:62rem;margin:2rem auto;
padding:0 1rem;color:#1a1a1a;background:#fff}
h1{font-size:1.35rem;margin-bottom:.25rem} h2{font-size:1.05rem;margin-top:1.8rem}
.meta{color:#555;margin:.15rem 0;font-size:.93rem}
.badge{display:inline-block;font-size:.78rem;font-weight:600;border-radius:4px;
padding:.1rem .45rem;margin-right:.3rem}
.p0{background:#fdecea;color:#b71c1c} .p1{background:#fff0e0;color:#b45309}
.p2{background:#fff8db;color:#854d0e} .p3{background:#f1f5f9;color:#475569}
.ok{background:#e3f4e6;color:#1b5e20} .warn{background:#fff3d6;color:#7a4f00}
.fail{background:#fdecea;color:#b71c1c} .resolved{background:#e3f4e6;color:#1b5e20}
.dismissed{background:#eee;color:#444} .open{background:#e1ecfb;color:#0d47a1}
table{border-collapse:collapse;width:100%;margin:.6rem 0;font-size:.9rem}
th,td{border:1px solid #ddd;padding:.35rem .55rem;text-align:left}
th{background:#f8fafc}
details{border:1px solid #ddd;border-radius:6px;margin:.45rem 0;padding:.45rem .75rem}
details details{background:#fafafa} summary{cursor:pointer}
.who{color:#555;font-size:.85rem}
pre{white-space:pre-wrap;word-break:break-word;font:13px/1.45 ui-monospace,monospace;
background:#f8fafc;padding:.5rem;border-radius:4px;margin:.4rem 0}
@media (prefers-color-scheme:dark){
  body{background:#16181c;color:#e6e6e6} .meta,.who{color:#aaa}
  th{background:#1f232b} th,td,details{border-color:#3a3d44}
  details details,pre{background:#1d2026}
}
"""

_SCRIPT = """<script>
document.querySelectorAll('details.turn').forEach(function (el) {
  el.addEventListener('toggle', function () {
    var pre = el.querySelector('pre');
    var src = document.getElementById(el.dataset.turn);
    if (el.open && src && !pre.textContent) { pre.textContent = src.content.textContent; }
  });
});
</script>"""


def _esc(value: Any) -> str:
    return html.escape(str(value))


def build_report_data(
    run: store.RunFolder,
    plan: Plan,
    receipts: RunReceipts,
    outcome: RunOutcome,
) -> dict[str, Any]:
    """Build canonical report dictionary saved to ``report.json``."""
    from magoo.engine.pipeline import session_usage_summary

    usage = session_usage_summary(run)
    return {
        "run": run.id,
        "recipe": plan.recipe,
        "recipe_source": plan.recipe_source,
        "prior": plan.prior,
        "target": plan.target.model_dump(mode="json"),
        "companies": [routes.display(c) for c in plan.companies],
        "usage": usage,
        "receipts": receipts.model_dump(mode="json"),
        "counts": outcome.counts(),
        "status": outcome.status,
        "findings": [f.model_dump(mode="json") for f in outcome.findings],
        "held_back": [h.model_dump(mode="json") for h in outcome.held_back],
        "release_checks": outcome.release_checks,
        "dropped": outcome.dropped,
        "disagreements": [d.model_dump(mode="json") for d in outcome.disagreements],
        "html": str(run.report_html),
        "run_dir": str(run.path),
    }


def render_markdown(data: dict[str, Any]) -> str:
    """Render concise Markdown report saved to ``report.md``."""
    target = data["target"]
    counts = data["counts"]
    blocking = counts.get("P0", 0) + counts.get("P1", 0)
    bottom = (
        "Nothing to change to merge."
        if blocking == 0 and sum(counts.values()) == 0
        else f"{blocking} item(s) to fix before merge."
        if blocking
        else f"{sum(counts.values())} non-blocking finding(s)."
    )
    count_str = " · ".join(f"{p}: {counts.get(p, 0)}" for p in ("P0", "P1", "P2", "P3"))
    lines = [
        f"# Magoo Run #{data['run']} — {target['kind']}: {target['label']}",
        "",
        f"- **Recipe:** `{data['recipe']}` ({data['recipe_source']})",
        f"- **Bottom line:** {bottom} ({count_str})",
        f"- **Receipts:** {'PASSED' if data['receipts']['overall_passed'] else 'FAILED'} "
        f"(firewall: {data['receipts']['firewall_status']})",
        f"- **HTML report:** `{data['html']}`",
        "",
    ]
    for finding in data["findings"]:
        lines.append(
            f"## {finding['id']} [{finding['priority']}] ({finding['status']}) — {finding['title']}"
        )
        lines.append(
            f"- Location: `{finding['location']}` · Confidence: {finding['confidence']} "
            f"· Raised by: {', '.join(finding['raised_by'])}"
        )
        lines.append(f"- Evidence: {finding['evidence']}")
        lines.append(f"- Impact: {finding['impact']}")
        lines.append(f"- Action: {finding['action']}")
        lines.append("")
    if data["release_checks"]:
        lines.append("## Release checks")
        lines.extend(f"- {c}" for c in data["release_checks"])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_html(
    run: store.RunFolder,
    plan: Plan,
    receipts: RunReceipts,
    outcome: RunOutcome,
    data: dict[str, Any],
) -> str:
    """Render self-contained HTML report with receipts table, findings, turns, and artifacts."""
    counts = outcome.counts()
    blocking = counts["P0"] + counts["P1"]
    bottom = (
        "Nothing to change to merge."
        if blocking == 0 and sum(counts.values()) == 0
        else f"{blocking} item(s) to fix before merge."
        if blocking
        else f"{sum(counts.values())} non-blocking finding(s)."
    )
    receipt_cls = "ok" if receipts.overall_passed else "fail"
    receipt_label = "Receipts verified" if receipts.overall_passed else "Receipts FAILED"
    usage = data["usage"]
    cost_note = (
        f" · ${usage['reported_cost_usd']:.2f} ({', '.join(usage['cost_reported_by'])})"
        if usage.get("reported_cost_usd") is not None
        else ""
    )

    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        f"<title>Magoo Run #{run.id} — {_esc(plan.target.label)}</title>",
        f"<style>{_STYLE}</style></head><body>",
        f"<h1>Magoo Run #{run.id} · {_esc(plan.target.kind)}: {_esc(plan.target.label)}</h1>",
        f"<p class='meta'><span class='badge {receipt_cls}'>{receipt_label}</span>"
        f"<span class='badge {'ok' if receipts.firewall_status == 'confirmed' else 'warn'}'>"
        f"firewall: {_esc(receipts.firewall_status)}</span>"
        f"Recipe: <b>{_esc(plan.recipe)}</b> · {_esc(bottom)}</p>",
        f"<p class='meta'>P0: {counts['P0']} · P1: {counts['P1']} · P2: {counts['P2']} · "
        f"P3: {counts['P3']} · {usage['count']} sessions · {usage['session_seconds']}s model time"
        f"{_esc(cost_note)}</p>",
        f"<p class='meta'>Companies on route: {_esc(', '.join(data['companies']) or 'none')}</p>",
    ]

    if receipts.reasons:
        for reason in receipts.reasons:
            parts.append(f"<p class='badge fail'>! {_esc(reason)}</p>")
    for warn in receipts.warnings:
        parts.append(f"<p class='badge warn'>! {_esc(warn)}</p>")

    # Receipts table.
    parts.append(
        "<h2>Stage Receipts</h2><table><thead><tr>"
        "<th>Stage / Seat</th><th>Status</th><th>Tool / Model</th>"
        "<th>Tool Steps</th><th>Duration</th><th>Details</th></tr></thead><tbody>"
    )
    b = receipts.baseline
    b_detail = (
        f"SHA {b.sha256[:12]} · {len(b.concern_ids)} concern(s)"
        if b.status == "confirmed"
        else (b.error or "disabled by recipe")
    )
    parts.append(
        _receipt_row(
            "baseline", b.status, f"{b.tool} / {b.model}", b.tool_steps, b.duration_s, b_detail
        )
    )
    for rev in receipts.reviewers:
        detail = f"lenses: {', '.join(rev.lenses_covered)} · {len(rev.draft_ids)} draft(s)"
        if rev.error:
            detail = rev.error
        parts.append(
            _receipt_row(
                rev.seat_id,
                rev.status,
                f"{rev.tool} / {rev.model}",
                rev.tool_steps,
                rev.duration_s,
                detail,
            )
        )
    ch = receipts.challenger
    ch_detail = (
        f"confirmed {len(ch.confirmed_ids)} / {len(ch.input_ids)}"
        if ch.status == "confirmed"
        else (ch.error or ch.status)
    )
    parts.append(
        _receipt_row(
            "challenger",
            ch.status,
            f"{ch.tool} / {ch.model}",
            ch.tool_steps,
            ch.duration_s,
            ch_detail,
        )
    )
    rec = receipts.reconciler
    rec_detail = (
        f"seal intact={rec.baseline_seal_intact} · promoted {len(rec.promoted_ids)}"
        if rec.status == "confirmed"
        else (rec.error or rec.status)
    )
    parts.append(
        _receipt_row(
            "reconciler",
            rec.status,
            f"{rec.tool} / {rec.model}",
            rec.tool_steps,
            rec.duration_s,
            rec_detail,
        )
    )
    final = receipts.final_challenge
    if final is not None:
        parts.append(
            _receipt_row(
                "final challenge",
                final.status,
                f"{final.tool} / {final.model}",
                final.tool_steps,
                final.duration_s,
                final.error or f"{len(final.verdicts)} verdict(s) · {final.summary}",
            )
        )
    parts.append("</tbody></table>")

    # Findings.
    turn_texts = store.turns(run)
    parts.append("<h2>Findings</h2>")
    if not outcome.findings:
        parts.append("<p>No reportable findings.</p>")
    for finding in outcome.findings:
        parts.append(_render_finding_html(finding, run.id, turn_texts))

    if outcome.release_checks:
        parts.append("<h2>Release Checks</h2><ul>")
        parts.extend(f"<li>{_esc(c)}</li>" for c in outcome.release_checks)
        parts.append("</ul>")

    if outcome.disagreements:
        parts.append("<h2>Open Disagreements</h2>")
        for item in outcome.disagreements:
            inner = "".join(
                f"<p><b>{_esc(p.participant)}:</b> {_esc(p.position)}</p>" for p in item.positions
            )
            parts.append(f"<details open><summary>{_esc(item.topic)}</summary>{inner}</details>")

    if outcome.held_back:
        parts.append("<h2>Held Back by Reporting Policy</h2><ul>")
        for hb in outcome.held_back:
            parts.append(
                f"<li><b>{_esc(hb.finding.priority)}</b> {_esc(hb.finding.title)} "
                f"<code>{_esc(hb.finding.location)}</code> — {_esc(hb.reason)}</li>"
            )
        parts.append("</ul>")

    # Collapsible stage artifacts.
    parts.append("<h2>Phase Artifacts</h2>")
    for label, path in (
        ("baseline-review.md", run.baseline_md),
        ("context.md", run.context_md),
        ("comprehension.md", run.comprehension_md),
        ("deep-review.md", run.deep_review_md),
        ("findings-draft.md", run.findings_draft_md),
        ("challenge.md", run.challenge_md),
        ("findings-final.md", run.findings_final_md),
        ("reconciliation.md", run.reconciliation_md),
        ("classification.md", run.classification_md),
        ("final-challenge.md", run.final_challenge_md),
    ):
        if path.is_file():
            content = path.read_text(encoding="utf-8", errors="replace")
            parts.append(
                f"<details><summary>{_esc(label)}</summary><pre>{_esc(content)}</pre></details>"
            )

    for turn_id, tdata in sorted(turn_texts.items()):
        parts.append(
            f"<template id='turn-{run.id}-{_esc(turn_id)}'>{_esc(tdata.get('text', ''))}</template>"
        )
    parts.append(_SCRIPT)
    parts.append("</body></html>")
    return "\n".join(parts)


def _receipt_row(
    name: str,
    status: str,
    model_str: str,
    tool_steps: int | None,
    duration_s: float,
    detail: str,
) -> str:
    cls = "ok" if status == "confirmed" else "warn" if status == "skipped" else "fail"
    steps = "n/a" if tool_steps is None else ("0 (unread)" if tool_steps == 0 else str(tool_steps))
    return (
        f"<tr><td><b>{_esc(name)}</b></td>"
        f"<td><span class='badge {cls}'>{_esc(status)}</span></td>"
        f"<td>{_esc(model_str.strip(' /') or '—')}</td>"
        f"<td>{_esc(steps)}</td>"
        f"<td>{duration_s:.1f}s</td>"
        f"<td>{_esc(detail)}</td></tr>"
    )


def _render_finding_html(
    finding: Finding,
    run_id: int,
    turn_texts: dict[str, dict[str, Any]],
) -> str:
    p_cls = finding.priority.lower()
    st_cls = finding.status
    who = ", ".join(finding.raised_by)
    fams = ", ".join(routes.display(f) for f in finding.families)
    body = [
        f"<p><b>Location:</b> <code>{_esc(finding.location)}</code> · "
        f"<b>Confidence:</b> {finding.confidence} · "
        f"<b>Introduced:</b> {_esc(finding.introduced)}</p>",
        f"<p><b>Evidence:</b> {_esc(finding.evidence)}</p>",
        f"<p><b>Impact:</b> {_esc(finding.impact)}</p>",
        f"<p><b>Action:</b> {_esc(finding.action)}</p>",
    ]
    if finding.challenge_summary:
        body.append(f"<p><b>Challenge:</b> {_esc(finding.challenge_summary)}</p>")
    if finding.suggestion:
        body.append(f"<pre>{_esc(finding.suggestion)}</pre>")
    if finding.resolved_evidence:
        ev = finding.resolved_evidence
        body.append(
            f"<p><b>Resolved ({_esc(ev.kind)} verified in run {ev.run}):</b></p>"
            f"<pre>{_esc(ev.text)}</pre>"
        )
    if finding.dismissal:
        body.append(f"<p><b>Dismissed:</b> {_esc(finding.dismissal.note)}</p>")
    for note in finding.notes:
        body.append(f"<p class='who'>Author note ({_esc(note.at)}): {_esc(note.text)}</p>")
    for remark in finding.remarks:
        body.append(f"<p class='who'>Note: {_esc(remark)}</p>")
    for ref in finding.turns:
        if ref.run == run_id and ref.turn in turn_texts:
            key = f"turn-{ref.run}-{_esc(ref.turn)}"
            body.append(
                f"<details class='turn' data-turn='{key}'>"
                f"<summary>Source turn {_esc(ref.turn)} ({_esc(ref.participant)})</summary>"
                "<pre></pre></details>"
            )
    return (
        f"<details><summary>"
        f"<span class='badge {p_cls}'>{_esc(finding.priority)}</span>"
        f"<span class='badge {st_cls}'>{_esc(finding.status)}</span>"
        f"<b>{_esc(finding.id)}</b> {_esc(finding.title)} "
        f"<span class='who'>{_esc(who)}{' · ' + _esc(fams) if fams else ''}</span>"
        f"</summary>{''.join(body)}</details>"
    )


def write_reports(
    run: store.RunFolder,
    plan: Plan,
    receipts: RunReceipts,
    outcome: RunOutcome,
) -> dict[str, Any]:
    """Write ``report.json``, ``report.md``, and ``report.html`` into ``run``."""
    data = build_report_data(run, plan, receipts, outcome)
    store.write_json(run.report_json, data)
    run.report_md.write_text(render_markdown(data), encoding="utf-8")
    run.report_html.write_text(render_html(run, plan, receipts, outcome, data), encoding="utf-8")
    return data
