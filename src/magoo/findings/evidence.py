"""Evidence verification for --prior runs plus persistent author notes and dismissals."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from magoo import store
from magoo.findings.models import AuthorNote, Dismissal, Finding, HistoryEntry, RunOutcome

MIN_EVIDENCE_CHARS = 12
SNAPSHOT_VERSION = 1
_QUOTE_MARKS = " \t\n\"'`\u201c\u201d\u2018\u2019\u2026."


class FindingError(RuntimeError):
    """A finding could not be found or updated."""


def normalise(text: str) -> str:
    """Collapse whitespace runs so indentation/line-wrap differences don't break checks."""
    return " ".join(text.split())


def check_evidence(
    kind: str,
    text: str,
    *,
    current: str,
    prior: str | None,
) -> tuple[bool, str | None]:
    """Verify a reviewer's ``resolved`` proof word-for-word against the saved corpora.

    - ``quote`` must appear in ``current`` and MUST NOT appear in ``prior``.
    - ``deletion`` must appear in ``prior`` and MUST NOT appear in ``current``.
    """
    if prior is None:
        return False, "the earlier run's code snapshot is unavailable"
    wanted = normalise(text.strip(_QUOTE_MARKS))
    if len(wanted) < MIN_EVIDENCE_CHARS:
        return False, f"evidence is shorter than {MIN_EVIDENCE_CHARS} characters"
    now_text, before_text = normalise(current), normalise(prior)
    if now_text == before_text:
        return False, "the reviewed diff and touched files did not change"
    if kind == "quote":
        if wanted not in now_text:
            return False, "the quoted text does not appear in the revised diff or touched files"
        if wanted in before_text:
            return False, "the quoted text was already present in the earlier run"
        return True, None
    if kind == "deletion":
        if wanted not in before_text:
            return False, "the text cited as deleted was not present in the earlier run"
        if wanted in now_text:
            return False, "the text cited as deleted is still present"
        return True, None
    return False, f"`{kind}` is not a valid evidence kind (expected `quote` or `deletion`)"


def material_files(run: store.RunFolder) -> dict[str, str | None]:
    """Load verified file contents or absence. Missing entries have unknown contents."""
    try:
        mapping = store.read_json(run.touched_files)
    except store.StoreError:
        return {}
    if not isinstance(mapping, dict) or mapping.get("version") != SNAPSHOT_VERSION:
        return {}
    files = mapping.get("files")
    if not isinstance(files, dict):
        return {}
    return {key: body for key, body in files.items() if isinstance(body, str) or body is None}


def load_completed_outcome(run: store.RunFolder) -> RunOutcome:
    """Read the findings of a completed review with verifiable passing receipts."""
    from magoo.engine.plan import Plan
    from magoo.engine.receipts import RunReceipts

    try:
        if run.read_state().get("status") == "done":
            receipts = RunReceipts.model_validate(store.read_json(run.receipts))
            plan = Plan.model_validate(store.read_json(run.plan))
            if receipts.overall_passed:
                if plan.requires_full_phases:
                    receipts.evaluate(plan=plan)
                if receipts.overall_passed:
                    return load_outcome(run)
    except (store.StoreError, ValueError) as exc:
        raise FindingError(f"Run {run.id} has unreadable review artifacts: {exc}") from None
    raise FindingError(f"Run {run.id} did not complete with passing receipts.")


def load_outcome(run: store.RunFolder) -> RunOutcome:
    """Load ``findings.json`` and replay any author notes or dismissals from ``author.jsonl``."""
    if not run.findings_json.is_file():
        state = run.read_state()
        reason = state.get("reason") or f"status is {state.get('status', 'unknown')}"
        raise FindingError(f"Run {run.id} has no findings: {reason}.")
    outcome = RunOutcome.model_validate(store.read_json(run.findings_json))
    records = [
        *outcome.findings,
        *outcome.raw_findings,
        *(item.finding for item in outcome.held_back),
    ]
    by_id: dict[str, list[Finding]] = {}
    for finding in records:
        by_id.setdefault(finding.id.upper(), []).append(finding)
    for entry in _author_entries(run.author):
        fid = str(entry.get("finding", "")).upper()
        for finding in by_id.get(fid, []):
            if entry.get("kind") == "dismiss":
                finding.status = "dismissed"
                finding.dismissal = Dismissal(note=str(entry["text"]), at=str(entry["at"]))
                finding.history.append(
                    HistoryEntry(run=run.id, status="dismissed", note="dismissed by author")
                )
            elif entry.get("kind") == "note":
                finding.notes.append(AuthorNote(text=str(entry["text"]), at=str(entry["at"])))
    return outcome


def _author_entries(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and "text" in entry and "at" in entry:
            entries.append(entry)
    return entries


def _append_author(run: store.RunFolder, entry: dict[str, Any]) -> None:
    run.author.parent.mkdir(parents=True, exist_ok=True)
    with run.author.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def add_note(run: store.RunFolder, finding_id: str, text: str) -> Finding:
    """Record an author note on a finding (a claim, verified on the next ``--prior`` run)."""
    if not text.strip():
        raise FindingError("A note requires non-empty text.")
    outcome = load_outcome(run)
    try:
        finding = outcome.get(finding_id)
    except KeyError as exc:
        raise FindingError(str(exc)) from None
    _append_author(
        run,
        {"kind": "note", "finding": finding.id, "text": text.strip(), "at": store.now()},
    )
    return load_outcome(run).get(finding.id)


def dismiss_finding(run: store.RunFolder, finding_id: str, note: str) -> Finding:
    """Dismiss an open finding with an author reason; stays dismissed on ``--prior`` runs."""
    if not note.strip():
        raise FindingError("Dismissing a finding requires a reason (`--note`).")
    outcome = load_outcome(run)
    try:
        finding = outcome.get(finding_id)
    except KeyError as exc:
        raise FindingError(str(exc)) from None
    if finding.status != "open":
        raise FindingError(
            f"{finding.id} is already {finding.status}; only open findings can be dismissed."
        )
    _append_author(
        run,
        {"kind": "dismiss", "finding": finding.id, "text": note.strip(), "at": store.now()},
    )
    return load_outcome(run).get(finding.id)
