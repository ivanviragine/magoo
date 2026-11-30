#!/usr/bin/env python3
"""Check that a release tag and every repository version declaration agree.

Usage: ``uv run python scripts/release_preflight.py [--tag vX.Y.Z]``.
The optional tag is deliberately strict: release workflows must never accept a
prefix such as ``vnext`` or silently publish metadata for a different version.
"""

from __future__ import annotations

import argparse
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DISTRIBUTION_NAME = "magoo-pr"
INIT_FILE = ROOT / "src" / "magoo" / "__init__.py"
PYPROJECT_FILE = ROOT / "pyproject.toml"
LOCK_FILE = ROOT / "uv.lock"
VERSION_PATTERN = re.compile(r"\d+\.\d+\.\d+")
TAG_PATTERN = re.compile(r"v(\d+\.\d+\.\d+)")
INIT_VERSION_PATTERN = re.compile(r'__version__\s*=\s*"(\d+\.\d+\.\d+)"')


def _require_version(value: object, *, source: Path) -> str:
    """Return a strict semantic version or explain which declaration is malformed."""
    if not isinstance(value, str) or VERSION_PATTERN.fullmatch(value) is None:
        raise RuntimeError(f"Expected a MAJOR.MINOR.PATCH version in {source}, got {value!r}")
    return value


def read_source_versions(
    *,
    init_file: Path = INIT_FILE,
    pyproject_file: Path = PYPROJECT_FILE,
    lock_file: Path = LOCK_FILE,
) -> dict[str, str]:
    """Read the package, project, and lockfile declarations without importing Magoo."""
    init_match = INIT_VERSION_PATTERN.search(init_file.read_text(encoding="utf-8"))
    if init_match is None:
        raise RuntimeError(f"Could not read __version__ from {init_file}")

    pyproject = tomllib.loads(pyproject_file.read_text(encoding="utf-8"))
    project = pyproject.get("project")
    if not isinstance(project, dict):
        raise RuntimeError(f"Missing [project] table in {pyproject_file}")
    if project.get("name") != DISTRIBUTION_NAME:
        raise RuntimeError(f"Expected project name {DISTRIBUTION_NAME!r} in {pyproject_file}")

    lock = tomllib.loads(lock_file.read_text(encoding="utf-8"))
    packages = lock.get("package")
    if not isinstance(packages, list):
        raise RuntimeError(f"Missing [[package]] entries in {lock_file}")
    distribution_entries = [
        item
        for item in packages
        if isinstance(item, dict) and item.get("name") == DISTRIBUTION_NAME
    ]
    if len(distribution_entries) != 1:
        raise RuntimeError(f"Expected exactly one {DISTRIBUTION_NAME} package entry in {lock_file}")

    return {
        "src/magoo/__init__.py": _require_version(init_match.group(1), source=init_file),
        "pyproject.toml": _require_version(project.get("version"), source=pyproject_file),
        "uv.lock": _require_version(distribution_entries[0].get("version"), source=lock_file),
    }


def validate_tag(tag: str) -> str:
    """Return the version carried by an exact ``vMAJOR.MINOR.PATCH`` tag."""
    match = TAG_PATTERN.fullmatch(tag)
    if match is None:
        raise RuntimeError(f"Release tag must be exactly vMAJOR.MINOR.PATCH, got {tag!r}")
    return match.group(1)


def check_versions(*, tag: str | None = None, **paths: Path) -> str:
    """Require the source declarations, lockfile, and optional release tag to match."""
    versions = read_source_versions(**paths)
    unique_versions = set(versions.values())
    if len(unique_versions) != 1:
        details = ", ".join(f"{source}={version}" for source, version in versions.items())
        raise RuntimeError(f"Version declarations disagree: {details}")

    version = unique_versions.pop()
    if tag is not None and validate_tag(tag) != version:
        raise RuntimeError(f"Release tag {tag!r} does not match package version {version!r}")
    return version


def main() -> int:
    """Run the preflight as a command-line check."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Require this exact release tag to match package metadata.")
    args = parser.parse_args()

    try:
        version = check_versions(tag=args.tag)
    except RuntimeError as exc:
        parser.error(str(exc))
    print(f"Release preflight passed for {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
