"""Decoupled GitHub PR comment posting — ``magoo post [RUN]`` and post-run delivery."""

from __future__ import annotations

import hashlib
import json
import shlex
import sys
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from magoo import store
from magoo.engine.plan import Plan
from magoo.findings.evidence import FindingError, load_completed_outcome
from magoo.findings.models import Finding, RunOutcome
from magoo.method.artifacts import (
    DEFAULT_DRAFT_PRIORITIES as DEFAULT_DRAFT_PRIORITIES,
)
from magoo.method.artifacts import (
    render_comments_draft_md,
)
from magoo.report import walk as walk_mod
from magoo.report.diff import DiffIndex
from magoo.report.markdown import render_markdown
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


def _is_duplicate_submission(
    previous: list[dict[str, Any]],
    *,
    identity: PullRequestIdentity,
    digest: str,
    event: walk_mod.ReviewEvent,
) -> bool:
    if event == "COMMENT":
        return any(item.get("digest") == digest for item in previous)
    for item in reversed(previous):
        same_target = (
            item.get("base_nwo"),
            item.get("pr"),
            item.get("hostname", "github.com"),
        ) == (identity.base_nwo, identity.number, identity.hostname)
        if same_target and item.get("event") in {"APPROVE", "REQUEST_CHANGES"}:
            return item.get("digest") == digest
    return False


def _record_post(
    run: store.RunFolder,
    *,
    identity: PullRequestIdentity,
    digest: str,
    count: int,
    event: walk_mod.ReviewEvent = "COMMENT",
) -> None:
    entry = {
        "at": store.now(),
        "pr": identity.number,
        "base_nwo": identity.base_nwo,
        "hostname": identity.hostname,
        "commit_id": identity.reviewed_head_sha,
        "event": event,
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


_ALL_PRIORITIES: tuple[str, ...] = ("P0", "P1", "P2", "P3")
_WITH_P2_PRIORITIES: tuple[str, ...] = ("P0", "P1", "P2")


def _select_findings(
    outcome: RunOutcome,
    wanted: list[str] | None,
    *,
    include_p2: bool = False,
) -> list[Finding]:
    eligible = {f.id.upper(): f for f in outcome.findings if f.status == "open"}
    if wanted is None:
        allowed = _WITH_P2_PRIORITIES if include_p2 else DEFAULT_DRAFT_PRIORITIES
        return [item for item in eligible.values() if item.priority in allowed]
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


def _review_preview_parts(payload: dict[str, object]) -> list[str]:
    parts = [str(payload.get("body", ""))]
    comments = payload.get("comments")
    if isinstance(comments, list):
        for item in comments:
            if not isinstance(item, dict):
                continue
            path = item.get("path", "")
            line = item.get("line", "")
            side = item.get("side", "RIGHT")
            parts.append(f"#### `{path}:{line}` ({side})\n\n{item.get('body', '')}")
    return [part for part in parts if part]


def prepared_drafts(
    run: store.RunFolder,
    findings: list[Finding],
    *,
    cap: int,
    saved_cap: int,
    use_saved: bool,
    supplement_unsaved: bool = False,
    expected_diff_sha256: str | None = None,
) -> list[walk_mod.DraftComment | walk_mod.BodyNote]:
    """Read the saved drafts or regenerate the selected subset for review."""
    has_saved_drafts = use_saved and run.comments_draft_md.is_file()
    draft_text = (
        run.comments_draft_md.read_text(encoding="utf-8")
        if has_saved_drafts
        else render_comments_draft_md(findings, max_comments=cap, priorities=_ALL_PRIORITIES)
    )
    raw_drafts, _ = walk_mod.parse_drafts(draft_text)
    if has_saved_drafts and (supplement_unsaved or cap > saved_cap):
        saved_ids = walk_mod.draft_finding_ids(draft_text)
        additional = [f for f in findings if f.id.upper() not in saved_ids]
        extra_drafts, _ = walk_mod.parse_drafts(
            render_comments_draft_md(additional, max_comments=cap, priorities=_ALL_PRIORITIES)
        )
        raw_drafts.extend(extra_drafts)
    diff = run.diff.read_text(encoding="utf-8") if run.diff.is_file() else ""
    if expected_diff_sha256 is not None and store.sha256(diff.encode()) != expected_diff_sha256:
        raise PostServiceError("The saved diff differs from the reviewed snapshot.")
    return review_items(raw_drafts, findings, DiffIndex.parse(diff))


def _check_browser_destination(plan: Plan, identity: PullRequestIdentity | None) -> None:
    if identity is None:
        raise PostServiceError("This run has no GitHub pull request.")
    planned = plan.target.pull_request
    if planned is not None:
        actual = asdict(identity)
        if any(actual.get(key) != value for key, value in planned.items()):
            raise PostServiceError("The saved PR destination differs from the review plan.")


def load_draft_review(
    run: store.RunFolder,
) -> tuple[int, list[tuple[Finding, walk_mod.DraftComment | walk_mod.BodyNote]]]:
    """List editable drafts for a completed PR review, using the delivery path's anchors."""
    plan = Plan.model_validate(store.read_json(run.plan))
    outcome = load_completed_outcome(run)
    _check_browser_destination(plan, pr_identity_from_run(run))
    cap = int(plan.reporting.get("max_comments") or 10)
    findings = [f for f in outcome.findings if f.status == "open"]
    drafts = prepared_drafts(
        run,
        findings,
        cap=max(cap, len(findings)),
        saved_cap=cap,
        use_saved=True,
        supplement_unsaved=True,
        expected_diff_sha256=plan.target.diff_sha256,
    )
    return cap, list(zip(findings, drafts, strict=True))


def _build_preview_markdown(
    *,
    destination: str,
    commit_id: str,
    event: walk_mod.ReviewEvent,
    preview_parts: list[str],
) -> str:
    action = walk_mod.review_event_label(event)
    header = (
        f"Review for {destination}\n\n"
        f"**Action:** {action} (`{event}`) · **Reviewed commit:** `{commit_id}`"
    )
    parts = [header, *preview_parts]
    if not preview_parts:
        parts.append("_(No inline comments or review body.)_")
    return "\n\n".join(parts) + "\n"


def execute_post(
    run: store.RunFolder,
    *,
    repo_root: Path,
    finding_ids: list[str] | None = None,
    include_p2: bool = False,
    walk_interactive: bool = False,
    markdown_only: bool = False,
    confirm_digest: str | None = None,
    auto: bool = False,
    max_comments: int | None = None,
    dig_fn: Any = None,
    edited_bodies: dict[str, str] | None = None,
    review_body: str = "",
    preview_only: bool = False,
    event: str = "COMMENT",
) -> dict[str, Any]:
    """Preview, optionally walk, and post a completed run's findings as ONE batched PR review."""
    try:
        review_event = walk_mod.normalize_review_event(event)
    except ValueError as exc:
        raise PostServiceError(str(exc)) from None
    if auto and review_event != "COMMENT":
        raise PostServiceError(
            "Unattended delivery (--auto) only supports the Comment review action. "
            "Preview and explicitly confirm Approve or Request changes."
        )

    plan = Plan.model_validate(store.read_json(run.plan))
    try:
        outcome = load_completed_outcome(run)
    except FindingError as exc:
        raise PostServiceError(str(exc)) from None

    selected = _select_findings(outcome, finding_ids, include_p2=include_p2)
    saved_cap = int(plan.reporting.get("max_comments") or 10)
    cap = max_comments or saved_cap
    allows_empty_items = review_event == "APPROVE" or (
        review_event == "REQUEST_CHANGES" and bool(review_body.strip())
    )
    if not selected and not allows_empty_items:
        if edited_bodies is not None:
            if review_event == "REQUEST_CHANGES":
                raise PostServiceError(
                    "Requesting changes requires at least one finding or a main review comment."
                )
            raise PostServiceError("Select at least one open finding to post.")
        if review_event == "REQUEST_CHANGES":
            raise PostServiceError(
                "Requesting changes requires at least one finding or a review comment (`--body`)."
            )
        has_optional_p2 = (
            finding_ids is None
            and not include_p2
            and any(f.status == "open" and f.priority == "P2" for f in outcome.findings)
        )
        message = (
            "No open P0/P1 findings to post. Pass --include-p2 or --finding <ID> to include "
            "P2 findings."
            if has_optional_p2
            else "No open findings to post."
        )
        return {
            "run": run.id,
            "posted": False,
            "status": "no_findings",
            "items": 0,
            "event": review_event,
            "message": message,
        }

    findings_by_id = {f.id: f for f in selected}
    items = (
        prepared_drafts(
            run,
            selected,
            cap=cap,
            saved_cap=saved_cap,
            use_saved=finding_ids is None or edited_bodies is not None,
            supplement_unsaved=include_p2 or edited_bodies is not None,
            expected_diff_sha256=plan.target.diff_sha256 if edited_bodies is not None else None,
        )
        if selected
        else []
    )
    if edited_bodies is not None:
        if set(edited_bodies) != set(findings_by_id):
            raise PostServiceError("Select the exact open findings to include.")
        if len(edited_bodies) > cap or any(not body.strip() for body in edited_bodies.values()):
            raise PostServiceError(f"Select up to {cap} findings with nonempty comments.")
        if not preview_only and confirm_digest is None:
            raise PostServiceError("Preview the edited review before posting.")
        items = [
            replace(item, body=edited_bodies[finding.id])
            for finding, item in zip(selected, items, strict=True)
        ]

    identity = pr_identity_from_run(run)
    if edited_bodies is not None:
        _check_browser_destination(plan, identity)
    warnings: list[str] = []
    for prev in previous_posts(run):
        prev_event = f" {prev['event']}" if prev.get("event") else ""
        warnings.append(
            f"Run #{run.id} was already posted{prev_event} to {prev.get('base_nwo')}#"
            f"{prev.get('pr')} on {str(prev.get('at', ''))[:10]} ({prev.get('digest')})."
        )

    if markdown_only:
        preview = walk_mod.walk_items(items, interactive=False, max_comments=cap)
        payload = walk_mod.build_review_payload(
            preview.kept,
            preview.unanchored,
            review_body,
            commit_id=identity.reviewed_head_sha if identity else "local",
            event=review_event,
        )
        preview_parts = _review_preview_parts(payload)
        return {
            "run": run.id,
            "posted": False,
            "status": "preview",
            "event": review_event,
            "action_label": walk_mod.review_event_label(review_event),
            "digest": post_digest(payload, identity),
            "items": preview.kept_count,
            "warnings": warnings,
            "markdown": "\n\n".join(preview_parts) + "\n" if preview_parts else "",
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

    had_items = bool(items)
    allows_deduped_verdict = allows_empty_items or (review_event == "REQUEST_CHANGES" and had_items)
    if had_items:
        valid_drafts, dup_inline = walk_mod.deduplicate_drafts(
            [item for item in items if isinstance(item, walk_mod.DraftComment)],
            snapshot.review_comments,
        )
        unanchored, dup_body = walk_mod.deduplicate_body_notes(
            [item.body for item in items if isinstance(item, walk_mod.BodyNote)],
            snapshot.review_bodies,
        )
        if dup_inline + dup_body:
            console.info(
                f"{dup_inline + dup_body} item(s) already exist on the PR and were skipped."
            )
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
        if not items and not allows_deduped_verdict:
            return {
                "run": run.id,
                "posted": False,
                "items": 0,
                "event": review_event,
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
    walk_res = (
        walk_mod.walk_items(
            items,
            interactive=interactive,
            max_comments=cap,
            elaborate_fn=_elaborate,
            dig_fn=dig_fn,
        )
        if items
        else walk_mod.WalkResult()
    )
    if walk_res.cancelled:
        return {
            "run": run.id,
            "posted": False,
            "status": "cancelled",
            "items": 0,
            "event": review_event,
            "message": "Posting cancelled.",
        }
    deduped_all = had_items and not items
    if (
        not walk_res.kept
        and not walk_res.unanchored
        and not (allows_empty_items or (review_event == "REQUEST_CHANGES" and deduped_all))
    ):
        return {
            "run": run.id,
            "posted": False,
            "status": "no_comments",
            "items": 0,
            "event": review_event,
            "message": "No comments kept.",
        }

    # Re-check live PR head/base and deduplicate again after an interactive walk.
    try:
        latest = walk_mod.fetch_delivery_snapshot(repo_root, identity)
        walk_mod.require_reviewed_snapshot(
            identity, latest.current_head_sha, latest.current_base_sha
        )
    except walk_mod.PostError as exc:
        raise PostServiceError(str(exc)) from None

    had_kept = bool(walk_res.kept or walk_res.unanchored)
    walk_res.kept, _ = walk_mod.deduplicate_drafts(walk_res.kept, latest.review_comments)
    walk_res.unanchored, _ = walk_mod.deduplicate_body_notes(
        walk_res.unanchored, latest.review_bodies
    )
    deduped_verdict = deduped_all or (had_kept and not walk_res.kept and not walk_res.unanchored)
    if had_kept and not walk_res.kept and not walk_res.unanchored and not allows_deduped_verdict:
        return {
            "run": run.id,
            "posted": False,
            "items": 0,
            "event": review_event,
            "status": "duplicate",
            "message": "No new comments remain after final deduplication.",
        }

    destination = f"https://{identity.hostname}/{identity.base_nwo}/pull/{identity.number}"
    payload_path = run.path / "review-payload.json"

    def _assemble(
        active_event: walk_mod.ReviewEvent,
    ) -> tuple[dict[str, object], str, list[str], str]:
        effective_body = review_body
        if (
            active_event == "REQUEST_CHANGES"
            and not effective_body.strip()
            and not walk_res.kept
            and not walk_res.unanchored
            and deduped_verdict
        ):
            effective_body = "Requesting changes based on the existing review comments."
        built = walk_mod.build_review_payload(
            walk_res.kept,
            walk_res.unanchored,
            effective_body,
            commit_id=identity.reviewed_head_sha,
            event=active_event,
        )
        built_digest = post_digest(built, identity)
        store.write_json(payload_path, built)
        parts = _review_preview_parts(built)
        markdown = _build_preview_markdown(
            destination=destination,
            commit_id=identity.reviewed_head_sha,
            event=active_event,
            preview_parts=parts,
        )
        return built, built_digest, parts, markdown

    payload, digest, preview_parts, md_preview = _assemble(review_event)

    tty_confirm = not auto and confirm_digest is None and sys.stdin.isatty()
    if preview_only or (not auto and confirm_digest is None and not tty_confirm):
        confirmation: dict[str, Any] = {
            "run": run.id,
            "posted": False,
            "needs_confirmation": True,
            "status": "needs_confirmation",
            "event": review_event,
            "action_label": walk_mod.review_event_label(review_event),
            "commit_id": identity.reviewed_head_sha,
            "digest": digest,
            "items": walk_res.kept_count,
            "warnings": warnings,
            "payload_path": str(payload_path),
            "markdown": md_preview,
            "destination": destination,
        }
        if preview_only:
            confirmation["html"] = "".join(render_markdown(part) for part in preview_parts)
        else:
            command = ["magoo", "post", str(run.id), "-C", str(repo_root)]
            if include_p2 and finding_ids is None:
                command.append("--include-p2")
            for fid in finding_ids or []:
                command.extend(("--finding", fid))
            if max_comments is not None:
                command.extend(("--max-comments", str(max_comments)))
            if review_event != "COMMENT":
                command.extend(("--event", walk_mod.review_event_cli_value(review_event)))
            if review_body:
                command.extend(("--body", review_body))
            command.extend(("--confirm", digest))
            confirmation["confirm_command"] = shlex.join(command)
        return confirmation

    approved = auto
    if not auto and confirm_digest is not None:
        if confirm_digest.strip() != digest:
            raise PostServiceError(
                f"Confirmation digest mismatch: got `{confirm_digest}`, expected `{digest}`. "
                "Preview the review again before confirming."
            )
        approved = True
    elif tty_confirm:
        for w in warnings:
            console.warn(w)
        while True:
            console.untrusted(md_preview)
            noun = "item" if walk_res.kept_count == 1 else "items"
            action_label = walk_mod.review_event_label(review_event)
            try:
                ans = (
                    input(
                        f"  Post {action_label} review ({walk_res.kept_count} {noun}) to "
                        f"{identity.base_nwo}#{identity.number} "
                        f"(digest {digest})? [y/N/c=comment/a=approve/r=request-changes]: "
                    )
                    .strip()
                    .lower()
                )
            except (EOFError, KeyboardInterrupt):
                ans = "n"
            if ans in {"y", "yes"}:
                approved = True
                break
            if ans in {"c", "a", "r"}:
                choices: dict[str, walk_mod.ReviewEvent] = {
                    "c": "COMMENT",
                    "a": "APPROVE",
                    "r": "REQUEST_CHANGES",
                }
                chosen = choices[ans]
                if chosen != review_event:
                    has_content = bool(walk_res.kept or walk_res.unanchored or review_body.strip())
                    if chosen == "COMMENT" and not has_content:
                        console.warn(
                            "Comment reviews require at least one finding or a review comment."
                        )
                        continue
                    if chosen == "REQUEST_CHANGES" and not has_content and not deduped_verdict:
                        console.warn(
                            "Request changes requires at least one finding or a review comment."
                        )
                        continue
                    review_event = chosen
                    payload, digest, preview_parts, md_preview = _assemble(review_event)
                continue
            approved = False
            break

    if not approved:
        return {
            "run": run.id,
            "posted": False,
            "event": review_event,
            "digest": digest,
            "items": walk_res.kept_count,
            "payload_path": str(payload_path),
            "status": "cancelled",
            "message": "Posting cancelled.",
        }

    audit_error = None
    try:
        with store.run_lock(run, "post"):
            if _is_duplicate_submission(
                previous_posts(run), identity=identity, digest=digest, event=review_event
            ):
                return {
                    "run": run.id,
                    "posted": False,
                    "items": 0,
                    "event": review_event,
                    "status": "duplicate",
                    "message": "Review already posted.",
                }
            walk_mod.post_review(repo_root, identity, payload)
            try:
                _record_post(
                    run,
                    identity=identity,
                    digest=digest,
                    count=walk_res.kept_count,
                    event=review_event,
                )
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
        "event": review_event,
        "action_label": walk_mod.review_event_label(review_event),
        "audit_error": audit_error,
        "digest": digest,
        "items": walk_res.kept_count,
        "skipped": walk_res.skipped,
        "pr": f"{identity.base_nwo}#{identity.number}",
    }
