"""Target resolution — and the isolation guarantee for the risky ones.

``local`` and ``stash`` are where a naive implementation destroys work. Both are
tested by capturing the source repo's complete observable state before and after
and requiring byte equality — the same assertion used for worktrees, applied to
the targets that actually touch uncommitted data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tests.conftest import git
from tests.test_isolation import repo_state

from magoo.engine.pipeline import _materialize_meta
from magoo.engine.plan import capture_target_material
from magoo.git.repo import GitError
from magoo.sandbox.worktree import create_detached_worktree
from magoo.targets import branch as branch_target
from magoo.targets import local as local_target
from magoo.targets import stash as stash_target

# --- branch --------------------------------------------------------------


def test_branch_resolves_against_the_detected_base(repo_with_branch: Path) -> None:
    target = branch_target.resolve(repo_with_branch, "feature")

    assert target.kind == "branch"
    assert target.base == "main"
    assert target.patch is None, "committed changes need no patch"
    assert "util.py" in target.files
    assert "def div" in target.diff
    assert target.trusted_source.revision == git("rev-parse", "main", cwd=repo_with_branch).strip()


@pytest.mark.parametrize("has_local_default", [False, True])
def test_branch_uses_remote_default_ref_instead_of_local_branch(
    repo_with_branch: Path, has_local_default: bool
) -> None:
    repo = repo_with_branch
    remote_ref = "refs/remotes/origin/release"
    git("update-ref", remote_ref, "main", cwd=repo)
    git("symbolic-ref", "refs/remotes/origin/HEAD", remote_ref, cwd=repo)
    if has_local_default:
        git("branch", "release", "feature", cwd=repo)

    target = branch_target.resolve(repo, "feature")

    assert target.base == remote_ref
    assert target.trusted_source.revision == git("rev-parse", "main", cwd=repo).strip()
    assert target.files == ["app.py", "util.py"]


def test_invalid_remote_default_falls_back_to_local_main(repo_with_branch: Path) -> None:
    git(
        "symbolic-ref",
        "refs/remotes/origin/HEAD",
        "refs/remotes/origin/missing",
        cwd=repo_with_branch,
    )
    assert branch_target.resolve(repo_with_branch, "feature").base == "main"


def test_branch_pins_the_fork_point(repo_with_branch: Path) -> None:
    """Base is pinned to a sha so a moving branch can't change the diff mid-review."""
    target = branch_target.resolve(repo_with_branch, "feature")
    before = target.diff

    # Advance main after resolution; the captured diff must not shift.
    (repo_with_branch / "unrelated.py").write_text("x = 1\n", encoding="utf-8")
    git("add", "-A", cwd=repo_with_branch)
    git("commit", "-qm", "unrelated work on main", cwd=repo_with_branch)

    assert branch_target.resolve(repo_with_branch, "feature").diff == before


def test_branch_pins_head_before_the_sandbox_is_created(repo_with_branch: Path) -> None:
    """A resolved target must not follow a branch that advances during a review."""
    target = branch_target.resolve(repo_with_branch, "feature")
    original_head = git("rev-parse", "feature", cwd=repo_with_branch).strip()

    git("checkout", "-q", "feature", cwd=repo_with_branch)
    (repo_with_branch / "after_resolution.py").write_text("NEW = True\n", encoding="utf-8")
    git("add", "-A", cwd=repo_with_branch)
    git("commit", "-qm", "advance feature after target resolution", cwd=repo_with_branch)
    git("checkout", "-q", "main", cwd=repo_with_branch)

    assert target.checkout_ref == original_head
    assert "after_resolution.py" not in target.files
    assert "after_resolution.py" not in target.diff


def test_branch_diff_forces_standard_prefixes(repo_with_branch: Path) -> None:
    """Ambient diff.noprefix must not corrupt paths used for review anchors."""
    git("config", "diff.noprefix", "true", cwd=repo_with_branch)

    target = branch_target.resolve(repo_with_branch, "feature")

    assert "diff --git a/util.py b/util.py" in target.diff


def test_unknown_branch_raises(repo_with_branch: Path) -> None:
    with pytest.raises(GitError, match="Branch not found"):
        branch_target.resolve(repo_with_branch, "nope")


def test_unknown_base_raises(repo_with_branch: Path) -> None:
    with pytest.raises(GitError, match="Base ref not found"):
        branch_target.resolve(repo_with_branch, "feature", base="nope")


# --- local ---------------------------------------------------------------


def test_local_captures_staged_unstaged_and_untracked(repo: Path) -> None:
    (repo / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "staged.py").write_text("STAGED = 1\n", encoding="utf-8")
    git("add", "staged.py", cwd=repo)
    (repo / "brand_new.py").write_text("def fresh():\n    return 1\n", encoding="utf-8")

    target = local_target.resolve(repo)
    assert target.trusted_source.revision == git("rev-parse", "HEAD", cwd=repo).strip()

    assert "app.py" in target.files, "unstaged change missing"
    assert "staged.py" in target.files, "staged change missing"
    assert "brand_new.py" in target.files, "untracked file missing"
    assert "def fresh" in target.diff, "new file's content must reach the baseline pass"
    assert target.patch is not None


def test_local_snapshots_untracked_contents_at_resolution(repo: Path) -> None:
    """Sandbox materialization must not re-read a mutable source-tree path."""
    untracked = repo / "brand_new.py"
    untracked.write_text("VALUE = 'captured'\n", encoding="utf-8")

    target = local_target.resolve(repo)
    untracked.write_text("VALUE = 'changed after resolution'\n", encoding="utf-8")

    assert "captured" in target.diff
    assert "changed after resolution" not in target.diff
    assert target.untracked[0].data == b"VALUE = 'captured'\n"


def test_local_discloses_an_untracked_file_over_the_capture_limit(repo: Path) -> None:
    """A bounded capture must be visible; a partial review must not look complete."""
    large = repo / "generated.bin"
    large.write_bytes(b"x" * (2 * 1024 * 1024 + 1))

    target = local_target.resolve(repo)

    assert target.omissions
    assert target.omissions[0].relative_path == large.relative_to(repo)
    assert "capture limit" in target.omissions[0].reason
    assert "MAGOO REVIEW INPUT OMITTED" in target.diff
    assert "generated.bin" in target.diff
    assert not target.is_empty()


def test_local_does_not_follow_an_untracked_symlink_outside_the_repo(
    repo: Path, tmp_path: Path
) -> None:
    """Following it could put arbitrary local data in a review prompt and diff."""
    secret = tmp_path / "outside-the-repo.txt"
    secret.write_text("do not expose this\n", encoding="utf-8")
    (repo / "leak").symlink_to(secret)

    target = local_target.resolve(repo)

    assert target.untracked == []
    assert target.omissions[0].relative_path == Path("leak")
    assert "symbolic links" in target.omissions[0].reason
    assert "do not expose this" not in target.diff


def test_local_leaves_the_working_tree_untouched(repo: Path) -> None:
    """The whole point: no stash, no checkout, nothing moved."""
    (repo / "app.py").write_text("# edited\n", encoding="utf-8")
    (repo / "staged.py").write_text("# staged\n", encoding="utf-8")
    git("add", "staged.py", cwd=repo)
    (repo / "untracked.py").write_text("# untracked\n", encoding="utf-8")

    before = repo_state(repo)
    local_target.resolve(repo)

    assert repo_state(repo) == before
    assert git("stash", "list", cwd=repo) == "", "resolving a local target must never stash"


def test_local_staged_only_ignores_unstaged_and_untracked(repo: Path) -> None:
    (repo / "app.py").write_text("# unstaged\n", encoding="utf-8")
    (repo / "staged.py").write_text("# staged\n", encoding="utf-8")
    git("add", "staged.py", cwd=repo)
    (repo / "untracked.py").write_text("# untracked\n", encoding="utf-8")

    target = local_target.resolve(repo, staged_only=True)

    assert target.files == ["staged.py"]
    assert target.untracked == []


def test_local_on_a_clean_tree_is_empty(repo: Path) -> None:
    assert local_target.resolve(repo).is_empty()


def test_local_skips_ignored_untracked_files(repo: Path) -> None:
    (repo / ".gitignore").write_text("secrets.env\n", encoding="utf-8")
    git("add", ".gitignore", cwd=repo)
    git("commit", "-qm", "ignore secrets", cwd=repo)
    (repo / "secrets.env").write_text("TOKEN=hunter2\n", encoding="utf-8")

    target = local_target.resolve(repo)

    assert "secrets.env" not in target.files
    assert "hunter2" not in target.diff, "an ignored file must never reach the reviewer"


def test_local_discloses_skipped_vendored_directories(repo: Path) -> None:
    vendored = repo / "node_modules" / "left-pad"
    vendored.mkdir(parents=True)
    (vendored / "index.js").write_text("module.exports = 1;\n", encoding="utf-8")

    target = local_target.resolve(repo)
    assert not target.is_empty()
    assert not target.untracked
    assert [str(omission.relative_path) for omission in target.omissions] == [
        "node_modules/left-pad/index.js"
    ]
    assert "excluded from capture" in target.diff
    assert "module.exports" not in target.diff


def test_local_discloses_untracked_nested_git_repository(repo: Path) -> None:
    nested = repo / "nested"
    nested.mkdir()
    git("init", "-q", cwd=nested)
    (nested / "private.txt").write_text("untracked nested content\n", encoding="utf-8")

    target = local_target.resolve(repo)

    assert not target.is_empty()
    assert target.untracked == []
    assert target.files == ["nested"]
    assert [(item.relative_path, item.reason) for item in target.omissions] == [
        (Path("nested"), "not a regular file")
    ]
    assert "nested: not a regular file" in target.diff
    assert "untracked nested content" not in target.diff
    assert local_target.resolve(repo, staged_only=True).is_empty()


@pytest.mark.parametrize("kind", ["local", "staged", "stash"])
def test_transport_patch_materializes_original_bytes(repo: Path, tmp_path: Path, kind: str) -> None:
    git("config", "diff.noprefix", "true", cwd=repo)
    git("config", "core.autocrlf", "false", cwd=repo)
    (repo / "original.txt").write_bytes(b"before\r\ncontext\r\n")
    git("add", "original.txt", cwd=repo)
    git("commit", "-qm", "add CRLF file", cwd=repo)
    data = {
        "original.txt": b"after\r\ncontext\r\n",
        "nested/created.txt": b"new\r\n",
        "nested/binary.dat": b"\xff\x00\r\n",
    }
    (repo / "nested").mkdir()
    for name, content in data.items():
        (repo / name).write_bytes(content)
    if kind in {"staged", "stash"}:
        git("add", "-A", cwd=repo)
    else:
        git("add", "nested", cwd=repo)
    if kind == "stash":
        git("stash", "push", "-m", "byte-preserving review", cwd=repo)
        target = stash_target.resolve(repo)
    else:
        target = local_target.resolve(repo, staged_only=kind == "staged")
    before = repo_state(repo)

    assert "diff --git a/original.txt b/original.txt" in target.diff
    checkout = create_detached_worktree(repo, tmp_path / "worktree", target.checkout_ref)
    _materialize_meta(capture_target_material(target), checkout)

    for name, content in data.items():
        assert (checkout / name).read_bytes() == content
    assert repo_state(repo) == before
    assert git("config", "diff.noprefix", cwd=repo).strip() == "true"


# --- stash ---------------------------------------------------------------


@pytest.fixture
def repo_with_stash(repo: Path) -> Path:
    (repo / "app.py").write_text("def add(a, b):\n    return a * b\n", encoding="utf-8")
    git("stash", "push", "-m", "wip: multiply", cwd=repo)
    return repo


def test_stash_resolves_without_disturbing_the_stack(repo_with_stash: Path) -> None:
    before = repo_state(repo_with_stash)
    stash_before = git("stash", "list", cwd=repo_with_stash)

    target = stash_target.resolve(repo_with_stash, "stash@{0}")

    assert "return a * b" in target.diff
    assert "app.py" in target.files
    assert repo_state(repo_with_stash) == before
    assert git("stash", "list", cwd=repo_with_stash) == stash_before


def test_stash_accepts_a_bare_index(repo_with_stash: Path) -> None:
    assert stash_target.resolve(repo_with_stash, "0").label == "stash@{0}"


def test_stash_bases_on_its_own_parent(repo_with_stash: Path) -> None:
    """Reviewing a stash against current HEAD would fold in unrelated drift."""
    parent = git("rev-parse", "stash@{0}^", cwd=repo_with_stash).strip()
    target = stash_target.resolve(repo_with_stash, "stash@{0}")
    assert target.checkout_ref == parent
    assert target.trusted_source.revision == parent


def test_missing_stash_lists_what_is_available(repo_with_stash: Path) -> None:
    with pytest.raises(GitError, match="Stash not found"):
        stash_target.resolve(repo_with_stash, "stash@{7}")


def test_garbage_stash_ref_is_rejected(repo_with_stash: Path) -> None:
    with pytest.raises(GitError, match="Not a stash reference"):
        stash_target.resolve(repo_with_stash, "HEAD~1")


def test_empty_stash_list_says_so(repo: Path) -> None:
    with pytest.raises(GitError, match="stash list is empty"):
        stash_target.resolve(repo, "stash@{0}")


def test_stash_includes_untracked_files(repo: Path) -> None:
    """`git stash show -p` omits -u files unless asked; a real bug this caught."""
    (repo / "a.txt").write_text("modified\n", encoding="utf-8")
    (repo / "new_module.py").write_text("def fresh():\n    return 1\n", encoding="utf-8")
    git("stash", "push", "-u", "-m", "wip: includes a new file", cwd=repo)

    target = stash_target.resolve(repo, "stash@{0}")

    assert "new_module.py" in target.files
    assert "def fresh" in target.diff


def test_stash_without_untracked_files_is_unaffected(repo_with_stash: Path) -> None:
    """--include-untracked must be a no-op when the stash has nothing untracked."""
    target = stash_target.resolve(repo_with_stash, "stash@{0}")
    assert target.files == ["app.py"]


def test_stash_contents_stay_pinned_when_stack_changes(
    repo_with_stash: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_git = stash_target.git.run_git
    parent = git("rev-parse", "stash@{0}^", cwd=repo_with_stash).strip()
    moved = False

    def run_while_stash_moves(*args: str, **kwargs: Any) -> Any:
        nonlocal moved
        if args[:2] == ("stash", "show") and not moved:
            moved = True
            (repo_with_stash / "README.md").write_text("# new stash\n", encoding="utf-8")
            git("stash", "push", "-m", "new stash", cwd=repo_with_stash)
        return run_git(*args, **kwargs)

    monkeypatch.setattr(stash_target.git, "run_git", run_while_stash_moves)
    target = stash_target.resolve(repo_with_stash)

    assert moved
    assert target.label == "stash@{0}"
    assert target.files == ["app.py"]
    assert "return a * b" in target.diff
    assert "wip: multiply" in target.intent
    assert target.checkout_ref == parent
    assert "stash@{0}: On main: new stash" in git("stash", "list", cwd=repo_with_stash)
