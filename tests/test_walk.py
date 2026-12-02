"""Drafting, walking and posting comments.

The safety properties under test are the outward-facing ones. Posting is
team-visible and hard to unsend, so the tests assert the *refusals* as hard as
the successes: never N separate comments, never a verdict, never on silence.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.conftest import git

from magoo.findings.models import Finding
from magoo.method.artifacts import render_comments_draft_md
from magoo.report import walk as walk_mod
from magoo.report.diff import DiffAnchor, DiffIndex, DiffLine
from magoo.report.walk import (
    DraftComment,
    build_review_payload,
    deduplicate_body_notes,
    deduplicate_drafts,
    parse_drafts,
    validate_drafts,
    walk,
)
from magoo.targets.base import PullRequestIdentity

DRAFTS = """\
# Drafted comments

## F1 — null deref on the logout path (P1)

**Finding ID:** F1
**Anchor:** `src/auth.py:42`
**Why:** every expired-session logout raises.

**P1:** `user` can be `None` here on the logout path.

```suggestion
    if user is None:
        return
```

## F2 — N+1 query (P2)

**Finding ID:** F2
**Anchor:** `src/api.py:130`

**P2:** this loop re-queries per row.

## F3 — general note

The module would benefit from a docstring somewhere.
"""

DIFF = """\
diff --git a/a.py b/a.py
index 1111111..2222222 100644
--- a/a.py
+++ b/a.py
@@ -1,4 +1,5 @@
 keep one
-remove two
+add two
 keep three
+add four
 keep five
"""


def _resolved(
    *, path: str = "a.py", line: int = 10, end_line: int | None = None, side: str = "RIGHT"
) -> DraftComment:
    return DraftComment(
        path=path,
        line=line,
        end_line=end_line,
        body="x",
        anchor=DiffAnchor(
            path=path,
            line=end_line or line,
            start_line=line if end_line is not None and end_line != line else None,
            side=side,  # type: ignore[arg-type]
        ),
    )


def test_parses_anchors_and_priorities() -> None:
    comments, unanchored = parse_drafts(DRAFTS)

    assert [c.priority for c in comments] == ["P1", "P2"]
    assert comments[0].path == "src/auth.py"
    assert comments[0].line == 42
    assert comments[0].finding_id == "F1"
    assert comments[1].path == "src/api.py"
    assert comments[1].finding_id == "F2"
    assert len(unanchored) == 1


def test_suggestion_blocks_survive_into_the_body() -> None:
    """The one-click fix is the most valuable part of a comment."""
    comments, _ = parse_drafts(DRAFTS)
    assert "```suggestion" in comments[0].body


def test_generated_drafts_preserve_markdown_headings_and_suggestion_contents() -> None:
    first = Finding(
        id="F1",
        priority="P1",
        title="Quoted examples are truncated",
        location="docs/guide.md:3",
        confidence=90,
        evidence="Start of evidence.\n\n## Example heading\nKeep this example.",
        impact="The documentation becomes incomplete.",
        action="Keep the complete Markdown block.",
        side="RIGHT",
        suggestion="## Replacement heading\n\nConfidence: a line of suggested text",
    )
    second = first.model_copy(update={"id": "F2", "suggestion": None})

    drafts, unanchored = parse_drafts(render_comments_draft_md([first, second]))

    assert [draft.finding_id for draft in drafts] == ["F1", "F2"]
    assert not unanchored
    assert "## Example heading\nKeep this example." in drafts[0].body
    assert f"```suggestion\n{first.suggestion}\n```" in drafts[0].body
    assert "Confidence:** 90" not in drafts[0].body


def test_scaffolding_is_stripped_from_the_body() -> None:
    """The author reads the comment without magoo's bookkeeping around it."""
    comments, _ = parse_drafts(DRAFTS)
    assert "Anchor:" not in comments[0].body
    assert "Finding ID:" not in comments[0].body
    assert "Why:" not in comments[0].body


def test_side_hint_is_parsed_as_bookkeeping_not_comment_text() -> None:
    comments, _ = parse_drafts(
        "## F1 (P1)\n\n**Finding ID:** F1\n**Anchor:** `a.py:2`\n**Side:** LEFT\n\nRemoved guard.\n"
    )

    assert comments[0].side_hint == "LEFT"
    assert "Side:" not in comments[0].body


@pytest.mark.parametrize("filename", ["Dockerfile", "docs/Build notes"])
def test_comment_anchors_support_full_repository_filenames(filename: str) -> None:
    drafts, notes = parse_drafts(f"## F1 (P1)\n\n**Anchor:** `{filename}:6-8`\n\nEvidence.\n")

    assert not notes
    assert (drafts[0].path, drafts[0].line, drafts[0].end_line) == (filename, 6, 8)


def test_unanchored_notes_are_not_discarded() -> None:
    """A whole-file concern still has to reach the author, just not inline."""
    _, unanchored = parse_drafts(DRAFTS)
    assert "docstring" in unanchored[0]


def test_non_interactive_walk_keeps_everything_up_to_the_cap() -> None:
    comments, unanchored = parse_drafts(DRAFTS)
    result = walk(comments, unanchored, interactive=False, max_comments=10)

    assert len(result.kept) == 2
    assert len(result.unanchored) == 1
    assert result.kept_count == 3
    assert result.skipped == 0


def test_cap_is_enforced_and_the_remainder_counted() -> None:
    comments, unanchored = parse_drafts(DRAFTS)
    result = walk(comments, unanchored, interactive=False, max_comments=1)

    assert len(result.kept) == 1
    assert result.unanchored == []
    assert result.skipped == 2, "the cap must include inline and body-only items"


def test_non_interactive_cap_is_shared_with_body_only_items() -> None:
    result = walk(
        [DraftComment(path="a.py", line=1, body="inline")],
        ["first body note", "second body note"],
        interactive=False,
        max_comments=2,
    )

    assert len(result.kept) == 1
    assert result.unanchored == ["first body note"]
    assert result.kept_count == 2
    assert result.skipped == 1


def test_interactive_walk_requires_a_decision_for_body_only_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    choices = iter(["k", "s"])
    monkeypatch.setattr(walk_mod, "_ask", lambda *a, **k: next(choices))

    result = walk(
        [DraftComment(path="a.py", line=1, body="inline")],
        ["invalid anchor fallback"],
        interactive=True,
        max_comments=10,
    )

    assert len(result.kept) == 1
    assert result.unanchored == []
    assert result.skipped == 1


def test_interactive_walk_can_edit_a_body_only_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    choices = iter(["e", "k"])
    monkeypatch.setattr(walk_mod, "_ask", lambda *a, **k: next(choices))
    monkeypatch.setattr(
        walk_mod,
        "_edit_note",
        lambda _note: walk_mod.BodyNote(body="edited fallback"),
    )

    result = walk([], ["original fallback"], interactive=True, max_comments=10)

    assert result.unanchored == ["edited fallback"]
    assert result.kept_count == 1


def test_payload_is_one_review_not_many_comments() -> None:
    """N separate comments means N notifications and no shared thread."""
    _, unanchored = parse_drafts(DRAFTS)
    payload = build_review_payload(
        [_resolved(line=42), _resolved(path="src/api.py", line=130)],
        unanchored,
        "summary",
        commit_id="abc123",
    )

    assert isinstance(payload["comments"], list)
    assert len(payload["comments"]) == 2
    assert payload["commit_id"] == "abc123"


def test_payload_defaults_to_comment_and_supports_explicit_actions() -> None:
    """Comment is the default; Approve and Request changes require explicit selection."""
    default = build_review_payload([], [], "summary", commit_id="abc123")
    assert default["event"] == "COMMENT"

    clean_approve = build_review_payload([], [], "", commit_id="abc123", event="APPROVE")
    assert clean_approve == {
        "event": "APPROVE",
        "commit_id": "abc123",
        "body": "",
        "comments": [],
    }

    approve_with_comments = build_review_payload(
        [_resolved(line=42)], [], "", commit_id="abc123", event="APPROVE"
    )
    assert approve_with_comments["event"] == "APPROVE"
    assert approve_with_comments["body"] == ""
    assert len(approve_with_comments["comments"]) == 1  # type: ignore[arg-type]

    req = build_review_payload(
        [_resolved(line=42)], [], "", commit_id="abc123", event="REQUEST_CHANGES"
    )
    assert req["event"] == "REQUEST_CHANGES"
    assert req["body"] == "See the inline review comments."

    with pytest.raises(ValueError, match="Unsupported GitHub review action"):
        build_review_payload([], [], "", commit_id="abc123", event="MERGE")  # type: ignore[arg-type]


def test_unanchored_notes_ride_in_the_review_body() -> None:
    _, unanchored = parse_drafts(DRAFTS)
    payload = build_review_payload([], unanchored, "summary", commit_id="abc123")

    body = str(payload["body"])
    assert body.startswith("summary\n\n---\n\n")
    assert "docstring" in body
    assert "<!-- magoo:body-note:v1:" in body

    payload = build_review_payload([], unanchored, "  ", commit_id="abc123")
    assert payload["body"] == body.removeprefix("summary\n\n---\n\n")


def test_body_only_notes_are_deduplicated_against_review_bodies() -> None:
    note = "**P1 `a.py:2`** — Body."
    marked_body = str(build_review_payload([], [note], "summary", commit_id="abc")["body"])
    legacy_body = (
        "summary\n\n---\n\n**Additional notes** (no single line to anchor to):\n\n"
        "- **P2 `b.py:3`** — Legacy."
    )

    kept, duplicate_count = deduplicate_body_notes(
        [note, "**P2 `b.py:3`** — Legacy.", "new"],
        [marked_body, legacy_body],
    )

    assert kept == ["new"]
    assert duplicate_count == 2


def test_single_line_comment_payload_shape() -> None:
    payload = _resolved().to_payload()

    assert payload == {"path": "a.py", "line": 10, "side": "RIGHT", "body": "x"}


def test_multiline_comment_uses_a_start_line() -> None:
    payload = _resolved(line=10, end_line=14).to_payload()

    assert payload["start_line"] == 10
    assert payload["line"] == 14
    assert payload["side"] == "RIGHT"


def test_unvalidated_comment_cannot_become_a_payload() -> None:
    with pytest.raises(ValueError, match="not validated"):
        DraftComment(path="a.py", line=10, body="x").to_payload()


def test_diff_validation_derives_added_context_and_removed_sides() -> None:
    drafts = [
        DraftComment(path="a.py", line=1, body="context"),
        DraftComment(path="a.py", line=4, body="added"),
        DraftComment(path="a.py", line=2, body="removed", side_hint="LEFT"),
        DraftComment(path="a.py", line=2, body="replacement", side_hint="RIGHT"),
        DraftComment(path="a.py", line=2, body="ambiguous replacement"),
    ]

    valid, invalid = validate_drafts(drafts, DIFF)

    assert [(draft.line, draft.anchor.side) for draft in valid if draft.anchor] == [
        (1, "RIGHT"),
        (4, "RIGHT"),
        (2, "LEFT"),
        (2, "RIGHT"),
    ]
    assert len(invalid) == 1
    assert "a.py:2" in invalid[0]


def test_deleted_line_uses_left_when_the_coordinate_is_unambiguous() -> None:
    diff = """\
diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -1,3 +1,2 @@
 one
 two
-three
"""
    valid, invalid = validate_drafts([DraftComment(path="a.py", line=3, body="removed")], diff)

    assert invalid == []
    assert valid[0].to_payload()["side"] == "LEFT"
    index = DiffIndex.parse(diff, include_text=True)
    excerpt = index.excerpt("a.py", 3, None, None)
    assert excerpt is not None
    anchor, lines = excerpt
    assert anchor.side == "LEFT"
    assert lines[-1] == DiffLine(3, "LEFT", "-three")
    assert DiffIndex.parse(DIFF, include_text=True).excerpt("a.py", 2, None, None) is None


def test_multiline_anchor_must_stay_on_one_side_and_in_one_hunk() -> None:
    valid, invalid = validate_drafts(
        [
            DraftComment(path="a.py", line=3, end_line=5, body="right range"),
            DraftComment(path="a.py", line=2, end_line=3, body="ambiguous replacement"),
        ],
        DIFF,
    )

    assert len(valid) == 1
    assert valid[0].to_payload() == {
        "path": "a.py",
        "start_line": 3,
        "start_side": "RIGHT",
        "line": 5,
        "side": "RIGHT",
        "body": "right range",
    }
    assert len(invalid) == 1


def test_diff_validation_decodes_git_c_quoted_utf8_paths() -> None:
    diff = """\
diff --git "a/\\303\\251.py" "b/\\303\\251.py"
--- "a/\\303\\251.py"
+++ "b/\\303\\251.py"
@@ -1 +1 @@
-old
+new
"""

    valid, invalid = validate_drafts(
        [DraftComment(path="é.py", line=1, body="unicode", side_hint="RIGHT")], diff
    )

    assert invalid == []
    assert valid[0].to_payload()["path"] == "é.py"


@pytest.mark.parametrize(
    ("old_name", "new_name"),
    [
        ("my file.py", "my file.py"),
        ("old folder/a.py", "new folder/a.py"),
        ('old "name".py', 'new "name".py'),
        ("dir b/space name.py", "dir b/space name.py"),
    ],
)
def test_inline_payload_preserves_full_paths_in_real_git_diffs(
    repo: Path, old_name: str, new_name: str
) -> None:
    old_path, new_path = repo / old_name, repo / new_name
    old_path.parent.mkdir(parents=True, exist_ok=True)
    content = "".join(f"unchanged line {i}\n" for i in range(1, 17))
    old_path.write_text(content)
    git("add", "--", old_name, cwd=repo)
    git("commit", "-qm", "add file", cwd=repo)

    if old_path != new_path:
        new_path.parent.mkdir(parents=True, exist_ok=True)
        git("mv", "--", old_name, new_name, cwd=repo)
    new_path.write_text(content.replace("unchanged line 8\n", "new content\n"))
    git("add", "--", new_name, cwd=repo)
    diff = git("diff", "--cached", "--default-prefix", "--find-renames", cwd=repo)
    if old_name != new_name:
        assert "rename from " in diff

    drafts = [
        DraftComment(path=old_name, line=8, side_hint="LEFT", body="old line"),
        DraftComment(path=new_name, line=8, side_hint="RIGHT", body="new line"),
        DraftComment(path=new_name, line=100, body="outside the hunk"),
    ]
    resolved, notes = validate_drafts(drafts, diff)
    payload = build_review_payload(resolved, notes, "Summary", commit_id="reviewed-commit")

    assert payload["comments"] == [
        {"path": new_name, "line": 8, "side": "LEFT", "body": "old line"},
        {"path": new_name, "line": 8, "side": "RIGHT", "body": "new line"},
    ]
    assert "outside the hunk" in str(payload["body"])


def test_existing_equivalent_comment_is_deduplicated_deterministically() -> None:
    existing = [{"path": "a.py", "line": 10, "side": "RIGHT", "body": "x  \r\n"}]

    kept, duplicate_count = deduplicate_drafts([_resolved()], existing)

    assert kept == []
    assert duplicate_count == 1


def test_deduplication_keeps_same_text_at_a_different_anchor() -> None:
    kept, duplicate_count = deduplicate_drafts(
        [_resolved()],
        [{"path": "a.py", "line": 11, "side": "RIGHT", "body": "x"}],
    )

    assert len(kept) == 1
    assert duplicate_count == 0


def test_deduplication_ignores_outdated_comment_coordinates() -> None:
    existing = [
        {
            "path": "a.py",
            "line": None,
            "original_line": 10,
            "side": "RIGHT",
            "body": "x",
        }
    ]

    kept, duplicate_count = deduplicate_drafts([_resolved()], existing)

    assert len(kept) == 1
    assert duplicate_count == 0


def test_delivery_snapshot_reads_current_head_and_all_comment_pages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    responses = iter(
        [
            [[{"id": 1, "body": "first"}], [{"id": 2, "body": "second"}]],
            [[{"id": 10, "body": "review one"}], [{"id": 11, "body": "review two"}]],
            {"head": {"sha": "abc123"}, "base": {"sha": "base123"}},
        ]
    )
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> SimpleNamespace:
        commands.append(command)
        return SimpleNamespace(returncode=0, stdout=json.dumps(next(responses)), stderr="")

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(walk_mod.subprocess, "run", fake_run)

    snapshot = walk_mod.fetch_delivery_snapshot(
        tmp_path,
        PullRequestIdentity(
            number=7,
            base_nwo="acme/base",
            reviewed_head_sha="abc123",
            reviewed_base_sha="base123",
            hostname="git.acme.test",
        ),
    )

    assert snapshot.current_head_sha == "abc123"
    assert snapshot.current_base_sha == "base123"
    assert [comment["id"] for comment in snapshot.review_comments] == [1, 2]
    assert snapshot.review_bodies == ["review one", "review two"]
    assert "repos/acme/base/pulls/7/comments?per_page=100" in commands[0]
    assert "repos/acme/base/pulls/7/reviews?per_page=100" in commands[1]
    assert "repos/acme/base/pulls/7" in commands[2]
    assert all(command[1:3] == ["api", "--hostname"] for command in commands)
    assert all(command[3] == "git.acme.test" for command in commands)


def test_post_rechecks_the_head_after_an_interactive_walk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> SimpleNamespace:
        commands.append(command)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"head": {"sha": "advanced-head"}, "base": {"sha": "reviewed-base"}}),
            stderr="",
        )

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(walk_mod.subprocess, "run", fake_run)
    identity = PullRequestIdentity(
        7, "acme/base", "reviewed-head", "reviewed-base", "git.acme.test"
    )

    with pytest.raises(walk_mod.StalePullRequestError, match="advanced"):
        walk_mod.post_review(
            tmp_path,
            identity,
            build_review_payload([], ["note"], "summary", commit_id="reviewed-head"),
        )

    assert len(commands) == 1
    assert "--method" not in commands[0]
    assert commands[0][1:4] == ["api", "--hostname", "git.acme.test"]


def test_post_rechecks_the_base_after_an_interactive_walk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> SimpleNamespace:
        commands.append(command)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {"head": {"sha": "reviewed-head"}, "base": {"sha": "retargeted-base"}}
            ),
            stderr="",
        )

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(walk_mod.subprocess, "run", fake_run)
    identity = PullRequestIdentity(
        7, "acme/base", "reviewed-head", "reviewed-base", "git.acme.test"
    )

    with pytest.raises(walk_mod.StalePullRequestError, match="reviewed base"):
        walk_mod.post_review(
            tmp_path,
            identity,
            build_review_payload([], ["note"], "summary", commit_id="reviewed-head"),
        )

    assert len(commands) == 1
    assert "--method" not in commands[0]


def test_post_uses_the_base_repository_endpoint_and_pinned_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []
    sent_payload: dict[str, object] = {}

    def fake_run(command: list[str], **_kwargs: object) -> SimpleNamespace:
        commands.append(command)
        if "--method" not in command:
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {"head": {"sha": "reviewed-head"}, "base": {"sha": "reviewed-base"}}
                ),
                stderr="",
            )
        assert command[command.index("--input") + 1] == "-"
        sent_payload.update(json.loads(str(_kwargs["input"])))
        return SimpleNamespace(returncode=0, stdout="{}", stderr="")

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(walk_mod.subprocess, "run", fake_run)
    identity = PullRequestIdentity(
        7, "acme/base", "reviewed-head", "reviewed-base", "git.acme.test"
    )
    payload = build_review_payload([], ["note"], "summary", commit_id="reviewed-head")

    walk_mod.post_review(tmp_path, identity, payload)

    assert "repos/acme/base/pulls/7/reviews" in commands[1]
    assert all(command[1:4] == ["api", "--hostname", "git.acme.test"] for command in commands)
    assert sent_payload["commit_id"] == "reviewed-head"


@pytest.mark.parametrize(
    ("http_status", "error"),
    [
        ("HTTP/2.0 422 Unprocessable Entity", walk_mod.PostError),
        ("HTTP/2.0 500 Internal Server Error", walk_mod.UnconfirmedPostError),
        ("", walk_mod.UnconfirmedPostError),
        ("HTTP/2.0 201 Created", None),
    ],
)
def test_post_handles_http_rejections_and_unconfirmed_submissions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    http_status: str,
    error: type[walk_mod.PostError] | None,
) -> None:
    def fake_run(command: list[str], **_kwargs: object) -> SimpleNamespace:
        if "--method" in command:
            assert "--include" in command
            return SimpleNamespace(returncode=1, stdout=http_status, stderr="simulated error")
        return SimpleNamespace(
            returncode=0,
            stdout='{"head":{"sha":"head"},"base":{"sha":"base"}}',
            stderr="",
        )

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(walk_mod.subprocess, "run", fake_run)
    identity = PullRequestIdentity(7, "acme/base", "head", "base")
    args = (tmp_path, identity, build_review_payload([], ["note"], "summary", commit_id="head"))
    if error is None:
        walk_mod.post_review(*args)
    else:
        with pytest.raises(error) as caught:
            walk_mod.post_review(*args)
        assert type(caught.value) is error
        if error is walk_mod.UnconfirmedPostError:
            assert "Check the pull request before retrying." in str(caught.value)


def test_empty_drafts_parse_to_nothing() -> None:
    comments, unanchored = parse_drafts("")
    assert comments == []
    assert unanchored == []


# --- Edit: the walk actually offers what its own docstring promises --------


def test_edit_falls_back_when_no_editor_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EDITOR", raising=False)
    monkeypatch.delenv("VISUAL", raising=False)
    draft = DraftComment(path="a.py", line=1, body="original")

    edited = walk_mod._edit(draft)

    assert edited.body == "original"


def test_edit_applies_the_editors_output(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    script = tmp_path / "fake_editor.py"
    script.write_text(
        "import sys, pathlib\npathlib.Path(sys.argv[1]).write_text('edited body\\n')\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("EDITOR", f"{sys.executable} {script}")
    draft = DraftComment(path="a.py", line=1, body="original", priority="P1", end_line=3)

    edited = walk_mod._edit(draft)

    assert edited.body == "edited body"
    assert edited.path == "a.py"
    assert edited.line == 1
    assert edited.priority == "P1"
    assert edited.end_line == 3


def test_edit_keeps_the_original_when_the_editor_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = tmp_path / "failing_editor.py"
    script.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
    monkeypatch.setenv("EDITOR", f"{sys.executable} {script}")
    draft = DraftComment(path="a.py", line=1, body="original")

    edited = walk_mod._edit(draft)

    assert edited.body == "original"


def test_edit_keeps_the_original_when_the_result_is_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = tmp_path / "empty_editor.py"
    script.write_text(
        "import sys, pathlib\npathlib.Path(sys.argv[1]).write_text('')\n", encoding="utf-8"
    )
    monkeypatch.setenv("EDITOR", f"{sys.executable} {script}")
    draft = DraftComment(path="a.py", line=1, body="original")

    edited = walk_mod._edit(draft)

    assert edited.body == "original"


def test_interactive_walk_edit_then_keep_carries_the_edited_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The loop must re-display after an edit and keep the EDITED content, not the original."""
    draft = DraftComment(path="a.py", line=1, body="original")
    choices = iter(["e", "k"])
    monkeypatch.setattr(walk_mod, "_ask", lambda *a, **k: next(choices))
    monkeypatch.setattr(
        walk_mod,
        "_edit",
        lambda d: DraftComment(
            path=d.path, line=d.line, body="edited", priority=d.priority, end_line=d.end_line
        ),
    )

    result = walk_mod.walk([draft], [], interactive=True, max_comments=10)

    assert len(result.kept) == 1
    assert result.kept[0].body == "edited"


def test_interactive_walk_edit_then_skip_discards_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draft = DraftComment(path="a.py", line=1, body="original")
    choices = iter(["e", "s"])
    monkeypatch.setattr(walk_mod, "_ask", lambda *a, **k: next(choices))
    monkeypatch.setattr(walk_mod, "_edit", lambda d: d)

    result = walk_mod.walk([draft], [], interactive=True, max_comments=10)

    assert result.kept == []
    assert result.skipped == 1


def test_interactive_walk_can_edit_more_than_once(monkeypatch: pytest.MonkeyPatch) -> None:
    draft = DraftComment(path="a.py", line=1, body="original")
    choices = iter(["e", "e", "k"])
    edit_calls = []

    def fake_edit(d: DraftComment) -> DraftComment:
        edit_calls.append(d.body)
        return DraftComment(path=d.path, line=d.line, body=d.body + "+", priority=d.priority)

    monkeypatch.setattr(walk_mod, "_ask", lambda *a, **k: next(choices))
    monkeypatch.setattr(walk_mod, "_edit", fake_edit)

    result = walk_mod.walk([draft], [], interactive=True, max_comments=10)

    assert result.kept[0].body == "original++"
    assert edit_calls == ["original", "original+"]


def test_fetch_delivery_snapshot_reads_paginated_review_threads_and_filters_unsafe_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page1 = {
        "data": {
            "repository": {
                "pullRequest": {
                    "reviewThreads": {
                        "pageInfo": {"hasNextPage": True, "endCursor": "cur-1"},
                        "nodes": [
                            {
                                "id": "PRRT_open",
                                "isResolved": False,
                                "isOutdated": False,
                                "path": "app.py",
                                "line": 8,
                                "originalLine": 8,
                                "comments": {
                                    "nodes": [
                                        {
                                            "databaseId": 101,
                                            "url": "https://git.acme.test/acme/base/pull/7#discussion_r101",
                                            "body": "Watch out for division by zero here.",
                                            "author": {"login": "alice"},
                                        }
                                    ]
                                },
                            }
                        ],
                    }
                }
            }
        }
    }
    page2 = {
        "data": {
            "repository": {
                "pullRequest": {
                    "reviewThreads": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [
                            {
                                "id": "PRRT_old",
                                "isResolved": True,
                                "isOutdated": True,
                                "path": "app.py",
                                "line": None,
                                "originalLine": 6,
                                "comments": {
                                    "nodes": [
                                        {
                                            "databaseId": 102,
                                            "url": "javascript:alert(1)",
                                            "body": "Earlier zero-div concern.",
                                            "author": {"login": "bob"},
                                        }
                                    ]
                                },
                            }
                        ],
                    }
                }
            }
        }
    }
    responses = iter(
        [[], [], {"head": {"sha": "abc123"}, "base": {"sha": "base123"}}, page1, page2]
    )
    commands: list[list[str]] = []
    inputs: list[str | None] = []

    def fake_run(command: list[str], **kwargs: object) -> SimpleNamespace:
        commands.append(command)
        raw_in = kwargs.get("input")
        inputs.append(raw_in if isinstance(raw_in, str) else None)
        return SimpleNamespace(returncode=0, stdout=json.dumps(next(responses)), stderr="")

    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/gh")
    monkeypatch.setattr(walk_mod.subprocess, "run", fake_run)
    monkeypatch.setattr(walk_mod.fetch_review_threads.__globals__["subprocess"], "run", fake_run)

    snapshot = walk_mod.fetch_delivery_snapshot(
        tmp_path,
        PullRequestIdentity(7, "acme/base", "abc123", "base123", "git.acme.test"),
    )
    assert len(snapshot.review_threads) == 2
    first, second = snapshot.review_threads
    assert first.thread_id == "PRRT_open"
    assert first.state_label == "open"
    assert first.url == "https://git.acme.test/acme/base/pull/7#discussion_r101"
    assert second.thread_id == "PRRT_old"
    assert second.state_label == "resolved, outdated"
    assert second.is_historical is True
    assert second.effective_line == 6
    assert second.url == ""
    assert "--input" in commands[-1]
    assert inputs[-1] is not None
    assert json.loads(inputs[-1])["variables"]["after"] == "cur-1"


def test_interactive_walk_displays_thread_overlaps_and_allows_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from magoo.report.threads import ReviewThread, ThreadOverlap

    thread = ReviewThread(
        thread_id="PRRT_1",
        url="https://github.com/acme/demo/pull/7#discussion_r1",
        path="app.py",
        line=8,
        original_line=8,
        is_resolved=True,
        is_outdated=False,
        author="teammate",
        excerpt="Zero denominator crashes div().",
    )
    overlap = ThreadOverlap(
        finding_id="F1",
        thread=thread,
        reason="Same zero-denominator guard issue in div().",
        source="semantic",
        context_note="Historical thread — verify before skipping.",
    )
    draft = DraftComment(path="app.py", line=6, body="Please guard b == 0.", finding_id="F1")
    seen_opts: list[tuple[str, ...]] = []

    def fake_ask(_q: str, opts: tuple[str, ...], default: str = "k") -> str:
        seen_opts.append(opts)
        return "r"

    monkeypatch.setattr(walk_mod, "_ask", fake_ask)
    result = walk_mod.walk_items(
        [draft],
        interactive=True,
        max_comments=5,
        overlaps={"F1": [overlap]},
    )
    assert "r" in seen_opts[0]
    assert result.kept == []
    assert len(result.replies) == 1
    assert result.replies[0].thread_id == "PRRT_1"
    assert result.replies[0].body == "Please guard b == 0."


def test_post_thread_replies_submits_graphql_and_guards_partial_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from magoo.report.threads import ThreadReply

    identity = PullRequestIdentity(7, "acme/base", "head-1", "base-1", "github.com")
    r1 = ThreadReply(
        "F1", "PRRT_1", "https://github.com/acme/base/pull/7#r1", "open", "a.py", 1, "@alice fix"
    )
    r2 = ThreadReply(
        "F2", "PRRT_2", "https://github.com/acme/base/pull/7#r2", "open", "a.py", 2, "two"
    )
    monkeypatch.setattr(shutil, "which", lambda _name: "/usr/bin/gh")

    reply_ok = {"data": {"addPullRequestReviewThreadReply": {"comment": {"id": "c1"}}}}
    calls = iter(
        [
            SimpleNamespace(
                returncode=0,
                stdout=json.dumps({"head": {"sha": "head-1"}, "base": {"sha": "base-1"}}),
                stderr="",
            ),
            SimpleNamespace(returncode=0, stdout=json.dumps(reply_ok), stderr=""),
            SimpleNamespace(returncode=1, stdout="", stderr="HTTP 422 Unprocessable Entity"),
        ]
    )
    reply_commands: list[tuple[list[str], str | None]] = []

    def fake_reply_run(command: list[str], **kwargs: object) -> SimpleNamespace:
        raw_in = kwargs.get("input")
        reply_commands.append((command, raw_in if isinstance(raw_in, str) else None))
        return next(calls)

    monkeypatch.setattr(walk_mod.subprocess, "run", fake_reply_run)
    monkeypatch.setattr(
        walk_mod.post_thread_reply.__globals__["subprocess"],
        "run",
        fake_reply_run,
    )

    with pytest.raises(walk_mod.UnconfirmedPostError, match="Posted 1 thread reply"):
        walk_mod.post_thread_replies(tmp_path, identity, [r1, r2])
    # Leading '@' body is passed via JSON stdin rather than -F @filename.
    cmd1, body1 = reply_commands[1]
    assert "--input" in cmd1 and "-F" not in cmd1
    assert body1 is not None
    assert json.loads(body1)["variables"]["body"] == "@alice fix"


def test_interactive_walk_discuss_accepts_proposed_draft_or_applies_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from magoo.engine.pipeline import FindingDiscussion
    from magoo.method.schemas import DigOutput

    draft = DraftComment(path="app.py", line=6, body="Old draft.", priority="P1", finding_id="F1")
    disc_edit = FindingDiscussion(
        discussion_id="t9",
        run_id=1,
        finding_id="F1",
        inspected_revision="abc1234567890",
        question="Does caller guard?",
        turn_id="t9",
        seat_id="challenger",
        tool="claude",
        model="sonnet",
        current_priority="P1",
        current_status="open",
        output=DigOutput(
            verdict="confirmed",
            priority="P1",
            challenge="Still reachable.",
            plausibility="Yes.",
            dominance="Standalone.",
            specificity="Introduced.",
            rationale="Clarify trigger.",
            proposed_draft="Revised clearer draft.",
        ),
        evidence_verified=True,
        evidence_errors=[],
        at="2026-01-01T00:00:00Z",
    )
    answers = iter(["d", "a", "k"])
    monkeypatch.setattr(walk_mod, "_ask", lambda *a, **k: next(answers))
    monkeypatch.setattr(walk_mod, "_ask_line", lambda _p: "Does caller guard?")

    res_edit = walk_mod.walk_items(
        [draft],
        interactive=True,
        max_comments=5,
        discuss_fn=lambda fid, q, body: disc_edit,
    )
    assert len(res_edit.kept) == 1
    assert res_edit.kept[0].body == "Revised clearer draft."

    # Applying an official drop revision skips the finding from delivery.
    disc_drop = FindingDiscussion(
        discussion_id="t10",
        run_id=1,
        finding_id="F1",
        inspected_revision="abc1234567890",
        question="Guarded?",
        turn_id="t10",
        seat_id="challenger",
        tool="claude",
        model="sonnet",
        current_priority="P1",
        current_status="open",
        output=DigOutput(
            verdict="drop",
            priority=None,
            challenge="Guarded upstream.",
            plausibility="Unreachable.",
            dominance="N/A",
            specificity="N/A",
            rationale="Drop finding.",
        ),
        evidence_verified=True,
        evidence_errors=[],
        at="2026-01-01T00:00:00Z",
    )
    applied_calls: list[tuple[str, str]] = []
    answers2 = iter(["d", "v"])
    monkeypatch.setattr(walk_mod, "_ask", lambda *a, **k: next(answers2))

    res_drop = walk_mod.walk_items(
        [draft],
        interactive=True,
        max_comments=5,
        discuss_fn=lambda fid, q, body: disc_drop,
        apply_revision_fn=lambda fid, did: (
            applied_calls.append((fid, did))
            or {"revision_id": "rev-t10-1", "status": "refuted", "priority": "P1"}
        ),
    )
    assert applied_calls == [("F1", "t10")]
    assert res_drop.kept == []
    assert res_drop.skipped == 1

    # Reconciles already-kept and upcoming items when a revision's gate alters other findings.
    d1 = DraftComment(path="a.py", line=1, body="One", priority="P1", finding_id="F1")
    d2 = DraftComment(path="a.py", line=2, body="Two", priority="P1", finding_id="F2")
    d3 = DraftComment(path="a.py", line=3, body="Three", priority="P1", finding_id="F3")
    disc_f2 = FindingDiscussion(
        discussion_id="t11",
        run_id=1,
        finding_id="F2",
        inspected_revision="abc1234567890",
        question="Drop F2?",
        turn_id="t11",
        seat_id="challenger",
        tool="claude",
        model="sonnet",
        current_priority="P1",
        current_status="open",
        output=DigOutput(
            verdict="drop",
            priority=None,
            challenge="Guarded.",
            plausibility="Unreachable.",
            dominance="N/A",
            specificity="N/A",
            rationale="Drop F2.",
        ),
        evidence_verified=True,
        evidence_errors=[],
        at="2026-01-01T00:00:00Z",
    )
    # Keep F1, then discuss F2 + apply revision (gate refutes F1 & F2, reprioritizes F3 -> P2),
    # then keep F3.
    seq = iter(["k", "d", "v", "k"])
    monkeypatch.setattr(walk_mod, "_ask", lambda *a, **k: next(seq))
    live_state = {
        "F3": SimpleNamespace(id="F3", priority="P2", status="open"),
    }
    res_reconciled = walk_mod.walk_items(
        [d1, d2, d3],
        interactive=True,
        max_comments=5,
        discuss_fn=lambda fid, q, body: disc_f2,
        apply_revision_fn=lambda fid, did: {
            "revision_id": "rev-t11-1",
            "status": "refuted",
            "priority": "P1",
        },
        live_findings_fn=lambda: live_state,
    )
    assert [d.finding_id for d in res_reconciled.kept] == ["F3"]
    assert res_reconciled.kept[0].priority == "P2"
