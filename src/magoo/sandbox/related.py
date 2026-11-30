"""Immutable snapshots for explicitly selected related repositories."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO

import structlog

from magoo.git.repo import GitError, run_git
from magoo.recipes.related import RelatedRepository

log = structlog.get_logger(__name__)

_BLOB_CHUNK_BYTES = 1024 * 1024
_MAX_LINK_BYTES = 4096


class SnapshotError(RuntimeError):
    """A pinned related repository could not be materialized safely."""


@dataclass(slots=True)
class RelatedSnapshots:
    """Temporary snapshot root with exact-target cleanup."""

    root: Path

    def cleanup(self) -> None:
        if self.root.is_dir():
            _make_owner_writable(self.root)
            shutil.rmtree(self.root)


def materialize(repositories: list[RelatedRepository], *, parent: Path) -> RelatedSnapshots | None:
    """Export pinned commits outside every writable launch root."""
    if not repositories:
        return None
    parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="magoo-related-", dir=parent)).resolve()
    snapshots = RelatedSnapshots(root=root)
    try:
        for repository in repositories:
            snapshot_id = Path(repository.snapshot_id)
            if len(snapshot_id.parts) != 1 or snapshot_id.name == ".." or snapshot_id.is_absolute():
                raise SnapshotError(f"Invalid related snapshot ID: {repository.snapshot_id!r}")
            destination = root / snapshot_id
            destination.mkdir()
            _export(repository, destination)
            _make_read_only(destination)
            repository.snapshot_path = destination
    except Exception:
        snapshots.cleanup()
        raise
    return snapshots


def _export(repository: RelatedRepository, destination: Path) -> None:
    """Write pinned objects directly, without archive attributes or checkout filters."""
    links: list[tuple[Path, str]] = []
    try:
        tree = run_git(
            "ls-tree",
            "-rz",
            "--full-tree",
            repository.revision,
            cwd=repository.source_root,
            text=False,
        ).stdout
        with subprocess.Popen(
            ["git", "cat-file", "--batch"],
            cwd=repository.source_root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as blobs:
            assert blobs.stdin is not None and blobs.stdout is not None
            for record in tree.split(b"\0")[:-1]:
                prefix, raw_path = record.split(b"\t", 1)
                mode, kind, oid = prefix.split()
                path = Path(os.fsdecode(raw_path))
                if path.is_absolute() or not path.parts or ".." in path.parts:
                    raise SnapshotError(f"Invalid tracked path: {path!s}")
                entry = destination / path
                if kind != b"blob" or mode not in {b"100644", b"100755", b"120000"}:
                    _omit(repository, path, f"unsupported Git entry mode {mode.decode('ascii')}")
                    continue

                blobs.stdin.write(oid + b"\n")
                blobs.stdin.flush()
                head = blobs.stdout.readline().split()
                if len(head) != 3 or head[0:2] != [oid, b"blob"]:
                    raise SnapshotError(f"Could not read blob {oid.decode('ascii')} for {path!s}")
                size = int(head[2])
                entry.parent.mkdir(parents=True, exist_ok=True)

                if mode == b"120000":
                    target = _read_link(blobs.stdout, size)
                    if target is None:
                        _omit(
                            repository,
                            path,
                            "link target is empty, too large, or leaves its directory",
                        )
                    else:
                        links.append((entry, target))
                else:
                    with entry.open("xb") as handle:
                        _copy_blob(blobs.stdout, handle, size)
                    if mode == b"100755":
                        entry.chmod(0o755)
                if blobs.stdout.read(1) != b"\n":
                    raise SnapshotError(f"Truncated Git blob for {path!s}")
            blobs.stdin.close()
            if blobs.wait() != 0:
                raise SnapshotError("git cat-file failed")

        # File creation has finished, so no blob can follow a newly created link.
        for entry, target in links:
            entry.symlink_to(target)
    except (GitError, OSError, ValueError, SnapshotError) as exc:
        raise SnapshotError(
            f"Could not snapshot related repository "
            f"{repository.name}@{repository.revision[:12]}: {exc}"
        ) from exc


def _copy_blob(source: IO[bytes], destination: IO[bytes] | None, remaining: int) -> None:
    while remaining:
        chunk = source.read(min(remaining, _BLOB_CHUNK_BYTES))
        if not chunk:
            raise SnapshotError("Truncated Git blob")
        if destination is not None:
            destination.write(chunk)
        remaining -= len(chunk)


def _read_link(source: IO[bytes], size: int) -> str | None:
    if size > _MAX_LINK_BYTES:
        _copy_blob(source, None, size)
        return None
    target = os.fsdecode(source.read(size))
    link = Path(target)
    if not target or "\0" in target or link.is_absolute() or ".." in link.parts:
        return None
    return target


def _omit(repository: RelatedRepository, path: Path, reason: str) -> None:
    log.warning(
        "related.snapshot_omission", repository=repository.display(), path=str(path), reason=reason
    )


def _make_read_only(root: Path) -> None:
    """Defense in depth; the adapter sandbox remains the security boundary."""
    for current, directories, files in os.walk(root):
        current_path = Path(current)
        for name in files:
            path = current_path / name
            if path.is_symlink():
                continue
            mode = path.stat().st_mode
            executable = bool(mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
            path.chmod(0o555 if executable else 0o444)
        for name in directories:
            path = current_path / name
            if not path.is_symlink():
                path.chmod(0o555)
    root.chmod(0o555)


def _make_owner_writable(root: Path) -> None:
    for current, directories, files in os.walk(root):
        current_path = Path(current)
        current_path.chmod(current_path.stat().st_mode | stat.S_IWUSR)
        for name in directories:
            path = current_path / name
            if not path.is_symlink():
                path.chmod(path.stat().st_mode | stat.S_IWUSR)
        for name in files:
            path = current_path / name
            if not path.is_symlink():
                path.chmod(path.stat().st_mode | stat.S_IWUSR)
