"""Tests for the release metadata and tag agreement check."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
release_preflight = importlib.import_module("release_preflight")


def _version_files(
    tmp_path: Path,
    *,
    init: str = "0.1.0",
    project: str = "0.1.0",
    lock: str = "0.1.0",
) -> dict[str, Path]:
    init_file = tmp_path / "__init__.py"
    project_file = tmp_path / "pyproject.toml"
    lock_file = tmp_path / "uv.lock"
    init_file.write_text(f'__version__ = "{init}"\n', encoding="utf-8")
    project_file.write_text(
        f'[project]\nname = "magoo-pr"\nversion = "{project}"\n', encoding="utf-8"
    )
    lock_file.write_text(f'[[package]]\nname = "magoo-pr"\nversion = "{lock}"\n', encoding="utf-8")
    return {"init_file": init_file, "pyproject_file": project_file, "lock_file": lock_file}


def test_check_versions_accepts_synchronized_source_lock_and_tag(tmp_path: Path) -> None:
    assert release_preflight.check_versions(tag="v0.1.0", **_version_files(tmp_path)) == "0.1.0"


def test_check_versions_refuses_mismatched_declarations(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="Version declarations disagree"):
        release_preflight.check_versions(**_version_files(tmp_path, lock="0.1.1"))


@pytest.mark.parametrize("tag", ["vnext", "v0.1", "release-0.1.0", "v0.1.0-rc1"])
def test_validate_tag_refuses_non_exact_release_tags(tag: str) -> None:
    with pytest.raises(RuntimeError, match=r"exactly vMAJOR\.MINOR\.PATCH"):
        release_preflight.validate_tag(tag)


def test_check_versions_refuses_a_tag_for_another_version(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="does not match package version"):
        release_preflight.check_versions(tag="v0.1.1", **_version_files(tmp_path))
