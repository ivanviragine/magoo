"""Unit coverage for distribution artifact inspection."""

from __future__ import annotations

import importlib
import sys
import tarfile
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
check_distribution = importlib.import_module("check_distribution")


def _write_wheel(path: Path, resources: tuple[str, ...]) -> None:
    with ZipFile(path, "w") as archive:
        for resource in resources:
            archive.writestr(resource, "skill data\n")
        archive.writestr(
            "magoo_pr-0.1.0.dist-info/METADATA",
            "Metadata-Version: 2.3\nName: magoo-pr\nVersion: 0.1.0\n",
        )
        archive.writestr(
            "magoo_pr-0.1.0.dist-info/entry_points.txt",
            "[console_scripts]\nmagoo = magoo.cli.main:cli_main\n",
        )


def test_inspect_wheel_requires_metadata_entry_point_and_all_skill_resources(
    tmp_path: Path,
) -> None:
    resources = ("magoo/skill/SKILL.md", "magoo/skill/references/review-lenses.md")
    wheel = tmp_path / "magoo_pr-0.1.0-py3-none-any.whl"
    _write_wheel(wheel, resources)

    check_distribution.inspect_wheel(wheel, version="0.1.0", required_files=resources)


def test_inspect_wheel_refuses_a_missing_skill_reference(tmp_path: Path) -> None:
    wheel = tmp_path / "magoo_pr-0.1.0-py3-none-any.whl"
    _write_wheel(wheel, ("magoo/skill/SKILL.md",))

    with pytest.raises(RuntimeError, match="missing bundled skill files"):
        check_distribution.inspect_wheel(
            wheel,
            version="0.1.0",
            required_files=("magoo/skill/SKILL.md", "magoo/skill/references/review-lenses.md"),
        )


def test_inspect_sdist_requires_all_skill_resources(tmp_path: Path) -> None:
    resource = "magoo/skill/SKILL.md"
    sdist = tmp_path / "magoo_pr-0.1.0.tar.gz"
    payload = b"skill data\n"
    with tarfile.open(sdist, "w:gz") as archive:
        info = tarfile.TarInfo(f"magoo_pr-0.1.0/src/{resource}")
        info.size = len(payload)
        archive.addfile(info, BytesIO(payload))

    check_distribution.inspect_sdist(sdist, required_files=(resource,))
