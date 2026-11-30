"""Decoupled GitHub PR comment posting — ``magoo post [RUN]`` and post-run delivery."""

from __future__ import annotations

import hashlib
import json
import shlex
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from magoo import store
from magoo.engine.plan import Plan
from magoo.findings.evidence import FindingError, load_completed_outcome
from magoo.findings.models import Finding, RunOutcome
from magoo.method.artifacts import render_comments_draft_md
from magoo.report import walk as walk_mod
from magoo.report.diff import DiffIndex
from magoo.targets.base import PullRequestIdentity
from magoo.ui.console import console


class PostServiceError(RuntimeError):
    """Posting could not proceed cleanly."""

    def __init__(self, message: str, *, status: str = "failed") -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class PostPlan:
    """Prepared review payload and deterministic digest for confirmation."""

    run_id: int
    identity: PullRequestIdentity | None
    payload: dict[str, object]
    digest: str
    item_count: int
    skipped_count: int
    warnings: list[str]
    markdown: str


def post_digest(payload: dict[str, object], identity: PullRequestIdentity | None) -> str:
    """Digest of the outbound GitHub review payload and its pinned destination."""
    destination = asdict(identity) if identity else None
    if destination and destination["comparison_base_sha"] is None:
        del destination["comparison_base_sha"]
    encoded = json.dumps(
        {"destination": destination, "payload": payload},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:12]


def previous_posts(run: store.RunFolder) -> list[dict[str, Any]]:
    if not run.posts.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in run.posts.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except ValueError:
            continue
    return out


def _record_post(
    run: store.RunFolder, *, identity: PullRequestIdentity, digest: str, count: int
) -> None:
    entry = {
        "at": store.now(),
        "pr": identity.number,
        "base_nwo": identity.base_nwo,
        "hostname": identity.hostname,
        "digest": digest,
        "items": count,
    }
    with run.posts.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def pr_identity_from_run(run: store.RunFolder) -> PullRequestIdentity | None:
    if not run.target_meta.is_file():
        return None
    meta = store.read_json(run.target_meta)
    if not isinstance(meta, dict):
        return None
    pr = meta.get("pull_request")
    if not isinstance(pr, dict):
        return None
    return PullRequestIdentity(
        number=int(pr["number"]),
        base_nwo=str(pr["base_nwo"]),
        reviewed_head_sha=str(pr["reviewed_head_sha"]),
        reviewed_base_sha=str(pr["reviewed_base_sha"]),
        hostname=str(pr.get("hostname") or "github.com"),
        comparison_base_sha=pr.get("comparison_base_sha"),
    )


def _select_findings(outcome: RunOutcome, wanted: list[str] | None) -> list[Finding]:
    eligible = {f.id.upper(): f for f in outcome.findings if f.status == "open"}
    if not wanted:
        return list(eligible.values())
    selected: list[Finding] = []
    seen: set[str] = set()
    for fid in wanted:
        item = eligible.get(fid.strip().upper())
        if item is None:
            raise PostServiceError(f"Finding `{fid}` is not an open, reportable finding.")
        if item.id not in seen:
            seen.add(item.id)
            selected.append(item)
    return selected


def _filter_canonical_drafts(
    drafts: list[walk_mod.DraftComment],
    findings: list[Finding],
) -> list[walk_mod.DraftComment]:
    approved: dict[str, tuple[str, tuple[str, int, int | None]]] = {}
    for finding in findings:
        anchor = walk_mod.parse_anchor(finding.location)
        if anchor is not None:
            approved[finding.id] = (finding.priority, anchor)
    counts = Counter(d.finding_id for d in drafts if d.finding_id is not None)
    kept: list[walk_mod.DraftComment] = []
    for draft in drafts:
        if draft.finding_id is None or counts[draft.finding_id] != 1:
            continue
        canonical = approved.get(draft.finding_id)
        if canonical is None:
            continue
        priority, anchor = canonical
        if (draft.priority, draft.path, draft.line, draft.end_line) != (priority, *anchor):
            continue
        kept.append(draft)
    return kept


def review_items(
    drafts: list[walk_mod.DraftComment], findings: list[Finding], index: DiffIndex
) -> list[walk_mod.DraftComment | walk_mod.BodyNote]:
    """Build offline review items using the canonical findings and reviewed diff."""
    drafts_by_id = {d.finding_id: d for d in _filter_canonical_drafts(drafts, findings)}
    items: list[walk_mod.DraftComment | walk_mod.BodyNote] = []
    for finding in findings:
        draft = drafts_by_id.get(finding.id)
        if draft is not None:
            items.append(walk_mod.resolve_draft(draft, index))
        else:
            items.append(
                walk_mod.BodyNote(
                    body=f"**{finding.priority} {finding.id} `{finding.location}`** — "
                    f"{finding.title}. {finding.evidence} **Action:** {finding.action}"
                )
            )
    return items


def _summary_for(run_id: int, plan: Plan, outcome: RunOutcome) -> str:
    counts = outcome.counts()
    line = " · ".join(f"{p}: {counts[p]}" for p in ("P0", "P1", "P2", "P3") if counts[p])
    blocking = counts["P0"] + counts["P1"]
    verdict = (
        "Nothing blocking merge." if not blocking else f"{blocking} item(s) to fix before merge."
    )
    return f"**magoo review** (run #{run_id}, recipe `{plan.recipe}`) — {verdict}" + (
        f"\n\n{line}" if line else ""
    )


def _render_markdown_preview(payload: dict[str, object]) -> str:
    parts = [str(payload.get("body", "")).strip()]
    comments = payload.get("comments")
    if isinstance(comments, list):
        for item in comments:
            if not isinstance(item, dict):
                continue
            path = item.get("path", "")
            line = item.get("line", "")
            side = item.get("side", "RIGHT")
            parts.append(f"#### `{path}:{line}` ({side})\n\n{item.get('body', '')}")
    return "\n\n".join(p for p in parts if p) + "\n"


def execute_post(
    run: store.RunFolder,
    *,
    repo_root: Path,
    finding_ids: list[str] | None = None,
    walk_interactive: bool = False,
    markdown_only: bool = False,
    confirm_digest: str | None = None,
    auto: bool = False,
    max_comments: int | None = None,
    dig_fn: Any = None,
) -> dict[str, Any]:
    """Preview, optionally walk, and post a completed run's findings as ONE batched PR review."""
    plan = Plan.model_validate(store.read_json(run.plan))
    try:
        outcome = load_completed_outcome(run)
    except FindingError as exc:
        raise PostServiceError(str(exc)) from None

    selected = _select_findings(outcome, finding_ids)
    saved_cap = int(plan.reporting.get("max_comments") or 10)
    cap = max_comments or saved_cap
    if not selected:
        return {
            "run": run.id,
            "posted": False,
            "status": "no_findings",
            "items": 0,
            "message": "No open findings to post.",
        }

    # Use existing comments-draft.md when no subset requested; regenerate cleanly if subset given.
    has_saved_drafts = not finding_ids and run.comments_draft_md.is_file()
    if has_saved_drafts:
        draft_text = run.comments_draft_md.read_text(encoding="utf-8")
    else:
        draft_text = render_comments_draft_md(selected, max_comments=cap)

    raw_drafts, _raw_unanchored = walk_mod.parse_drafts(draft_text)
    if has_saved_drafts and cap > saved_cap:
        saved_ids = walk_mod.draft_finding_ids(draft_text)
        additional = [f for f in selected if f.id.upper() not in saved_ids]
        supplement = render_comments_draft_md(additional, max_comments=cap)
        extra_drafts, _ = walk_mod.parse_drafts(supplement)
        raw_drafts.extend(extra_drafts)
    findings_by_id = {f.id: f for f in selected}
    diff_text = run.diff.read_text(encoding="utf-8") if run.diff.is_file() else ""
    items = review_items(raw_drafts, selected, DiffIndex.parse(diff_text))

    identity = pr_identity_from_run(run)
    warnings: list[str] = []
    for prev in previous_posts(run):
        warnings.append(
            f"Run #{run.id} was already posted to {prev.get('base_nwo')}#{prev.get('pr')} "
            f"on {str(prev.get('at', ''))[:10]} ({prev.get('digest')})."
        )

    if markdown_only:
        preview = walk_mod.walk_items(items, interactive=False, max_comments=cap)
        payload = walk_mod.build_review_payload(
            preview.kept,
            preview.unanchored,
            _summary_for(run.id, plan, outcome),
            commit_id=identity.reviewed_head_sha if identity else "local",
        )
        return {
            "run": run.id,
            "posted": False,
            "status": "preview",
            "digest": post_digest(payload, identity),
            "items": preview.kept_count,
            "warnings": warnings,
            "markdown": _render_markdown_preview(payload),
        }

    if identity is None:
        raise PostServiceError(
            f"Run #{run.id} reviewed a `{plan.target.kind}` target, which has no GitHub PR. "
            "Use `magoo post --markdown` to print formatted comments."
        )

    if identity.comparison_base_sha is not None:
        raise PostServiceError(
            "This run used a different comparison base. "
            "Run a fresh review against the PR's own base to post on GitHub."
        )

    try:
        snapshot = walk_mod.fetch_delivery_snapshot(repo_root, identity)
        walk_mod.require_reviewed_snapshot(
            identity, snapshot.current_head_sha, snapshot.current_base_sha
        )
    except walk_mod.PostError as exc:
        raise PostServiceError(str(exc)) from None

    valid_drafts, dup_inline = walk_mod.deduplicate_drafts(
        [item for item in items if isinstance(item, walk_mod.DraftComment)],
        snapshot.review_comments,
    )
    unanchored, dup_body = walk_mod.deduplicate_body_notes(
        [item.body for item in items if isinstance(item, walk_mod.BodyNote)], snapshot.review_bodies
    )
    if dup_inline + dup_body:
        console.info(f"{dup_inline + dup_body} item(s) already exist on the PR and were skipped.")
    inline_ids = {id(draft) for draft in valid_drafts}
    note_bodies = set(unanchored)
    items = [
        item
        for item in items
        if (
            id(item) in inline_ids
            if isinstance(item, walk_mod.DraftComment)
            else item.body in note_bodies
        )
    ]
    if not items:
        return {
            "run": run.id,
            "posted": False,
            "items": 0,
            "status": "duplicate",
            "message": "No new comments remain after deduplication.",
        }

    def _elaborate(fid: str) -> str:
        item = findings_by_id.get(fid)
        if item is None:
            return "No additional details recorded."
        return (
            f"{item.id} ({item.priority}, confidence {item.confidence})\n"
            f"Raised by: {', '.join(item.raised_by)}\n"
            f"Evidence: {item.evidence}\n"
            f"Impact: {item.impact}\n"
            f"Action: {item.action}\n"
            f"Challenge: {item.challenge_summary or '(none)'}"
        )

    interactive = walk_interactive and sys.stdin.isatty()
    walk_res = walk_mod.walk_items(
        items,
        interactive=interactive,
        max_comments=cap,
        elaborate_fn=_elaborate,
        dig_fn=dig_fn,
    )
    if not walk_res.kept and not walk_res.unanchored:
        return {
            "run": run.id,
            "posted": False,
            "status": "cancelled" if walk_res.cancelled else "no_comments",
            "items": 0,
            "message": "Posting cancelled." if walk_res.cancelled else "No comments kept.",
        }

    # Re-check live PR head/base and deduplicate again after an interactive walk.
    try:
        latest = walk_mod.fetch_delivery_snapshot(repo_root, identity)
        walk_mod.require_reviewed_snapshot(
            identity, latest.current_head_sha, latest.current_base_sha
        )
    except walk_mod.PostError as exc:
        raise PostServiceError(str(exc)) from None

    walk_res.kept, _ = walk_mod.deduplicate_drafts(walk_res.kept, latest.review_comments)
    walk_res.unanchored, _ = walk_mod.deduplicate_body_notes(
        walk_res.unanchored, latest.review_bodies
    )
    if not walk_res.kept and not walk_res.unanchored:
        return {
            "run": run.id,
            "posted": False,
            "items": 0,
            "status": "duplicate",
            "message": "No new comments remain after final deduplication.",
        }

    payload = walk_mod.build_review_payload(
        walk_res.kept,
        walk_res.unanchored,
        _summary_for(run.id, plan, outcome),
        commit_id=identity.reviewed_head_sha,
    )
    digest = post_digest(payload, identity)
    payload_path = run.path / "review-payload.json"
    store.write_json(payload_path, payload)
    destination = f"https://{identity.hostname}/{identity.base_nwo}/pull/{identity.number}"
    md_preview = f"Review for {destination}\n\n{_render_markdown_preview(payload)}"

    # Explicit confirmation boundary (simple & safe):
    # - `--auto` posts unattended (CI).
    # - `--confirm <digest>` posts non-interactively ONLY if digest matches exact payload!
    # - Interactive TTY prompts [y/N] after showing preview + digest.
    # - Non-TTY without matching `--confirm` or `--auto` refuses and prints digest.
    approved = False
    if auto:
        approved = True
    elif confirm_digest is not None:
        if confirm_digest.strip() != digest:
            raise PostServiceError(
                f"Confirmation digest mismatch: got `{confirm_digest}`, expected `{digest}`. "
                "Preview the review again before confirming."
            )
        approved = True
    elif sys.stdin.isatty():
        for w in warnings:
            console.warn(w)
        console.untrusted(md_preview)
        noun = "item" if walk_res.kept_count == 1 else "items"
        try:
            ans = (
                input(
                    f"  Post {walk_res.kept_count} {noun} to {identity.base_nwo}#{identity.number} "
                    f"(digest {digest})? [y/N]: "
                )
                .strip()
                .lower()
            )
        except (EOFError, KeyboardInterrupt):
            ans = "n"
        approved = ans in {"y", "yes"}
    else:
        command = ["magoo", "post", str(run.id), "-C", str(repo_root)]
        for fid in finding_ids or []:
            command.extend(("--finding", fid))
        if max_comments is not None:
            command.extend(("--max-comments", str(max_comments)))
        command.extend(("--confirm", digest))
        return {
            "run": run.id,
            "posted": False,
            "needs_confirmation": True,
            "status": "needs_confirmation",
            "digest": digest,
            "items": walk_res.kept_count,
            "warnings": warnings,
            "payload_path": str(payload_path),
            "markdown": md_preview,
            "destination": destination,
            "confirm_command": shlex.join(command),
        }

    if not approved:
        return {
            "run": run.id,
            "posted": False,
            "digest": digest,
            "items": walk_res.kept_count,
            "payload_path": str(payload_path),
            "status": "cancelled",
            "message": "Posting cancelled.",
        }

    audit_error = None
    try:
        with store.run_lock(run, "post"):
            if any(item.get("digest") == digest for item in previous_posts(run)):
                return {
                    "run": run.id,
                    "posted": False,
                    "items": 0,
                    "status": "duplicate",
                    "message": "Review already posted.",
                }
            walk_mod.post_review(repo_root, identity, payload)
            try:
                _record_post(run, identity=identity, digest=digest, count=walk_res.kept_count)
            except OSError as exc:
                audit_error = str(exc)
    except walk_mod.UnconfirmedPostError as exc:
        raise PostServiceError(str(exc), status="unconfirmed") from None
    except walk_mod.PostError as exc:
        raise PostServiceError(str(exc)) from None

    if audit_error is not None:
        console.warn(
            f"GitHub accepted the review. Could not save the local post audit: {audit_error}"
        )
    return {
        "run": run.id,
        "posted": True,
        "status": "posted",
        "audit_error": audit_error,
        "digest": digest,
        "items": walk_res.kept_count,
        "skipped": walk_res.skipped,
        "pr": f"{identity.base_nwo}#{identity.number}",
    }
