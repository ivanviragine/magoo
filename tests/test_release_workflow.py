"""Regression coverage for release-workflow safety guarantees."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

_WORKFLOWS = Path(__file__).parents[1] / ".github" / "workflows"
_AUTO_VERSION = _WORKFLOWS / "auto-version.yml"
_CI = _WORKFLOWS / "ci.yml"
_RELEASE = _WORKFLOWS / "release.yml"
_PUBLISH = _WORKFLOWS / "publish.yml"


def _workflow(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_auto_version_pushes_one_commit_and_tag_atomically() -> None:
    workflow = _workflow(_AUTO_VERSION)

    assert 'python scripts/auto_version.py --bump-from-pr-titles --base "$BASE_REF"' in workflow
    assert "--through" not in workflow
    assert "id: bump\n        run: |" in workflow
    assert "uv run python scripts/auto_version.py ${{ steps.detect.outputs.bump }}" in workflow
    assert "git describe --tags --exact-match HEAD" in workflow
    assert "git push --atomic origin" in workflow
    assert '"HEAD:refs/heads/${{ github.event.pull_request.base.ref }}"' in workflow
    assert '"refs/tags/${{ steps.bump.outputs.tag }}"' in workflow
    assert "git push origin --tags" not in workflow


def test_ci_runs_packaging_preflight_and_clean_wheel_smoke_on_prs_and_main() -> None:
    workflow = _workflow(_CI)

    assert "pull_request:\n    branches: [main]" in workflow
    assert "push:\n    branches: [main]" in workflow
    assert "  packaging:" in workflow
    assert "uv sync --all-extras --locked --python 3.13" in workflow
    assert "scripts/release_preflight.py" in workflow
    assert "./scripts/check-package.sh" in workflow
    assert "permissions:\n  contents: read" in workflow
    assert "actions/checkout@" in workflow
    assert "astral-sh/setup-uv@" in workflow


def test_release_notes_use_the_tag_from_the_successful_publishing_gate() -> None:
    workflow = _workflow(_RELEASE)

    assert "workflow_call:" in workflow
    assert "push:" not in workflow
    assert "required: true" in workflow
    assert "ref: refs/tags/${{ inputs.tag }}" in workflow
    assert "fetch-depth: 0" in workflow
    assert "./scripts/check-all.sh" not in workflow
    assert 'gh release view "$RELEASE_TAG"' in workflow
    assert "--json isDraft --jq '.isDraft'" in workflow
    assert 'gh release edit "$RELEASE_TAG" --draft=false' in workflow
    assert "Could not determine whether GitHub Release" in workflow
    assert "gh release create" in workflow
    assert "--generate-notes" in workflow
    assert "contents: write" in workflow

    publish = _workflow(_PUBLISH)
    assert "tag: ${{ steps.tag.outputs.value }}" in publish
    assert "  release-notes:\n    needs: publish" in publish
    assert "uses: ./.github/workflows/release.yml" in publish
    assert "tag: ${{ needs.publish.outputs.tag }}" in publish


def test_publish_accepts_only_a_checked_tag_and_uses_limited_oidc() -> None:
    workflow = _workflow(_PUBLISH)

    assert 'tags: ["v*"]' in workflow
    assert "workflow_dispatch:" in workflow
    assert "types: [published]" not in workflow
    assert "group: publish-${{ inputs.tag || github.ref_name }}" in workflow
    assert "cancel-in-progress: false" in workflow
    assert "RELEASE_TAG: ${{ inputs.tag || github.ref_name }}" in workflow
    assert 'echo "value=$RELEASE_TAG"' in workflow
    assert "ref: refs/tags/${{ steps.tag.outputs.value }}" in workflow
    preflight = 'scripts/release_preflight.py\n          --tag "${{ steps.tag.outputs.value }}"'
    assert preflight in workflow
    assert "./scripts/check-all.sh" in workflow
    assert "./scripts/check-package.sh --out-dir dist" in workflow
    assert "packages-dir: dist/" in workflow
    assert "environment: pypi" in workflow
    assert "id-token: write" in workflow
    assert "contents: read" in workflow
    assert "pypa/gh-action-pypi-publish@" in workflow
    assert "PYPI_TOKEN" not in workflow
    assert "password:" not in workflow


@pytest.mark.parametrize("tag", ["v0.1.0", "", "main", "vnext", "v0.1.0\nother=value"])
def test_dispatch_tag_validation_precedes_workflow_output(tag: str, tmp_path: Path) -> None:
    workflow = yaml.load(_workflow(_PUBLISH), Loader=yaml.BaseLoader)
    assert set(workflow["on"]) == {"push", "workflow_dispatch"}
    resolver = workflow["jobs"]["publish"]["steps"][0]
    output = tmp_path / "output"
    output.touch()
    result = subprocess.run(
        ["bash", "-c", resolver["run"]],
        env={"PATH": os.defpath, "RELEASE_TAG": tag, "GITHUB_OUTPUT": str(output)},
        capture_output=True,
        text=True,
        check=False,
    )
    if tag == "v0.1.0":
        assert result.returncode == 0
        assert output.read_text() == "value=v0.1.0\n"
    else:
        assert result.returncode != 0
        assert output.read_text() == ""
        assert "must be exactly vMAJOR.MINOR.PATCH" in result.stderr
