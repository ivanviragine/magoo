"""Resolve drafted source locations against the exact diff Magoo reviewed."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import Literal

DiffSide = Literal["LEFT", "RIGHT"]

_HUNK = re.compile(
    r"^@@ -(?P<old>\d+)(?:,(?P<old_count>\d+))? "
    r"\+(?P<new>\d+)(?:,(?P<new_count>\d+))? @@"
)


@dataclass(frozen=True, slots=True)
class DiffAnchor:
    """A GitHub-compatible location proven to exist in one diff hunk."""

    path: str
    line: int
    side: DiffSide
    start_line: int | None = None

    def payload_fields(self) -> dict[str, object]:
        fields: dict[str, object] = {
            "path": self.path,
            "line": self.line,
            "side": self.side,
        }
        if self.start_line is not None:
            fields["start_line"] = self.start_line
            fields["start_side"] = self.side
        return fields


@dataclass(frozen=True, slots=True)
class _Position:
    canonical_path: str
    hunk: int
    side: DiffSide


@dataclass(frozen=True, slots=True)
class DiffLine:
    """One visible row of a reviewed hunk."""

    number: int
    side: DiffSide
    text: str


class DiffIndex:
    """Line/side index for a unified Git diff.

    Context belongs to ``RIGHT`` because Magoo posts against the reviewed head.
    Removed lines exist only on ``LEFT``. If one bare ``path:line`` could name
    both sides of a replacement, resolution is intentionally ambiguous and the
    caller must fall back to the review body.
    """

    def __init__(self) -> None:
        self._positions: dict[tuple[str, int], set[_Position]] = {}
        self._hunks: dict[int, list[DiffLine]] = {}

    @classmethod
    def parse(cls, content: str, *, include_text: bool = False) -> DiffIndex:
        index = cls()
        old_path = new_path = canonical_path = ""
        aliases: tuple[str, ...] = ()
        hunk = 0
        old_line = new_line = 0
        old_remaining = new_remaining = 0
        in_hunk = False
        in_file_header = False
        old_marker: str | None = None

        for raw_line in content.split("\n"):
            if raw_line.startswith("diff --git "):
                old_path, new_path = _diff_paths(raw_line)
                in_hunk = False
                in_file_header = True
                old_marker = None
                continue

            # Git can leave spaces unquoted in "diff --git". The two file
            # markers carry one path each, including both sides of a rename.
            if in_file_header and raw_line.startswith("--- "):
                old_marker = raw_line[4:]
                continue
            if in_file_header and old_marker is not None and raw_line.startswith("+++ "):
                old_path = _marker_path(old_marker, "a/")
                new_path = _marker_path(raw_line[4:], "b/")
                in_file_header = False
                continue

            match = _HUNK.match(raw_line)
            if match is not None:
                in_file_header = False
                canonical_path = new_path or old_path
                if not canonical_path:
                    continue
                aliases = tuple(dict.fromkeys(path for path in (old_path, new_path) if path))
                hunk += 1
                if include_text:
                    index._hunks[hunk] = []
                old_line = int(match.group("old"))
                new_line = int(match.group("new"))
                old_remaining = _count(match.group("old_count"))
                new_remaining = _count(match.group("new_count"))
                in_hunk = True
                continue

            if not in_hunk or raw_line.startswith("\\"):
                continue

            prefix = raw_line[:1]
            if prefix == "+" and new_remaining:
                if include_text:
                    index._hunks[hunk].append(DiffLine(new_line, "RIGHT", raw_line))
                index._add(aliases, new_line, canonical_path, hunk, "RIGHT")
                new_line += 1
                new_remaining -= 1
            elif prefix == "-" and old_remaining:
                if include_text:
                    index._hunks[hunk].append(DiffLine(old_line, "LEFT", raw_line))
                index._add(aliases, old_line, canonical_path, hunk, "LEFT")
                old_line += 1
                old_remaining -= 1
            elif prefix == " " and old_remaining and new_remaining:
                if include_text:
                    index._hunks[hunk].append(DiffLine(new_line, "RIGHT", raw_line))
                index._add(aliases, new_line, canonical_path, hunk, "RIGHT")
                old_line += 1
                new_line += 1
                old_remaining -= 1
                new_remaining -= 1

            if old_remaining == 0 and new_remaining == 0:
                in_hunk = False

        return index

    def contains(self, path: str, line: int) -> bool:
        """Whether ``path:line`` appears on either side of a reviewed diff hunk."""
        return (_normalize_rel_path(path), line) in self._positions

    def contains_range(self, path: str, start_line: int, end_line: int) -> bool:
        """Whether every line in ``start_line..end_line`` appears in the reviewed diff."""
        if start_line < 1 or end_line < start_line:
            return False
        if end_line - start_line + 1 > len(self._positions):
            return False
        normalized = _normalize_rel_path(path)
        return all(
            (normalized, line) in self._positions for line in range(start_line, end_line + 1)
        )

    def has_file(self, path: str) -> bool:
        """Whether ``path`` has any hunk in the reviewed diff."""
        normalized = _normalize_rel_path(path)
        return any(key_path == normalized for key_path, _ in self._positions)

    def resolve(
        self,
        path: str,
        line: int,
        end_line: int | None = None,
        side: DiffSide | None = None,
    ) -> DiffAnchor | None:
        """Resolve an exact single- or multi-line anchor, or return ``None``."""
        final_line = end_line if end_line is not None else line
        identity = self._resolve_position(path, line, final_line, side)
        if identity is None:
            return None
        return DiffAnchor(
            path=identity.canonical_path,
            line=final_line,
            side=identity.side,
            start_line=line if line != final_line else None,
        )

    def excerpt(
        self,
        path: str,
        line: int,
        end_line: int | None,
        side: DiffSide | None,
    ) -> tuple[DiffAnchor, list[DiffLine]] | None:
        """Return a bounded window around an anchor in the same reviewed hunk."""
        final_line = end_line if end_line is not None else line
        identity = self._resolve_position(path, line, final_line, side)
        if identity is None or not (rows := self._hunks.get(identity.hunk)):
            return None
        first = next(
            i for i, row in enumerate(rows) if row.number == line and row.side == identity.side
        )
        last = next(
            i
            for i, row in enumerate(rows)
            if row.number == final_line and row.side == identity.side
        )
        anchor = DiffAnchor(identity.canonical_path, final_line, identity.side, line)
        return anchor, rows[max(0, first - 2) : min(last + 3, first + 14)]

    def _resolve_position(
        self,
        path: str,
        line: int,
        final_line: int,
        side: DiffSide | None,
    ) -> _Position | None:
        if line < 1 or final_line < line:
            return None

        identities = {
            position
            for position in self._positions.get((path, line), set())
            if side is None or position.side == side
        }
        if len(identities) != 1:
            return None
        identity = next(iter(identities))

        for candidate_line in range(line, final_line + 1):
            if identity not in self._positions.get((path, candidate_line), set()):
                return None

        return identity

    def _add(
        self,
        aliases: tuple[str, ...],
        line: int,
        canonical_path: str,
        hunk: int,
        side: DiffSide,
    ) -> None:
        position = _Position(canonical_path=canonical_path, hunk=hunk, side=side)
        for path in aliases:
            self._positions.setdefault((path, line), set()).add(position)


def _count(value: str | None) -> int:
    return 1 if value is None else int(value)


def _marker_path(marker: str, prefix: str) -> str:
    # Git adds a tab delimiter after paths that contain spaces.
    path = _decode_git_path(marker.removesuffix("\t"))
    return "" if path == "/dev/null" else _strip_prefix(path, prefix)


def _diff_paths(header: str) -> tuple[str, str]:
    """Extract and decode Git's old/new paths from a diff header.

    Git C-quotes unusual paths and writes non-ASCII UTF-8 bytes as octal
    escapes when ``core.quotePath`` is enabled. ``shlex`` can preserve the
    token boundaries, but it does not turn those byte escapes back into the
    filename GitHub expects in a review payload.
    """
    try:
        fields = shlex.split(header, posix=False)
    except ValueError:
        return "", ""
    if len(fields) != 4:
        return "", ""
    old_path = _decode_git_path(fields[2])
    new_path = _decode_git_path(fields[3])
    return _strip_prefix(old_path, "a/"), _strip_prefix(new_path, "b/")


_GIT_ESCAPES = {
    "a": 0x07,
    "b": 0x08,
    "t": 0x09,
    "n": 0x0A,
    "v": 0x0B,
    "f": 0x0C,
    "r": 0x0D,
    '"': 0x22,
    "\\": 0x5C,
}


def _decode_git_path(value: str) -> str:
    """Decode one path using Git's C-style quoting rules, failing closed."""
    if not (value.startswith('"') and value.endswith('"')):
        return value

    raw = value[1:-1]
    decoded = bytearray()
    index = 0
    while index < len(raw):
        char = raw[index]
        if char != "\\":
            decoded.extend(char.encode("utf-8"))
            index += 1
            continue

        index += 1
        if index >= len(raw):
            return ""
        escaped = raw[index]
        if escaped in _GIT_ESCAPES:
            decoded.append(_GIT_ESCAPES[escaped])
            index += 1
            continue
        if escaped in "01234567" and index + 2 < len(raw):
            octal = raw[index : index + 3]
            if all(digit in "01234567" for digit in octal):
                decoded.append(int(octal, 8))
                index += 3
                continue
        return ""

    try:
        return decoded.decode("utf-8")
    except UnicodeDecodeError:
        return ""


def _strip_prefix(value: str, prefix: str) -> str:
    return value[len(prefix) :] if value.startswith(prefix) else value


def _normalize_rel_path(value: str) -> str:
    cleaned = value.strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned
