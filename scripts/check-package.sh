#!/usr/bin/env bash
# Build Magoo, inspect both artifacts, then exercise the wheel from a clean venv.
set -euo pipefail

work_dir="$(mktemp -d "${TMPDIR:-/tmp}/magoo-package.XXXXXX")"
cleanup() {
    rm -rf -- "$work_dir"
}
trap cleanup EXIT

dist_dir="$work_dir/dist"
if [[ $# -gt 0 ]]; then
    if [[ $# -ne 2 || "$1" != "--out-dir" ]]; then
        echo "Usage: $0 [--out-dir DIRECTORY]" >&2
        exit 2
    fi
    dist_dir="$2"
fi
venv_dir="$work_dir/venv"
requirements_file="$work_dir/runtime-requirements.txt"
python_version="${MAGOO_PACKAGE_PYTHON:-3.13}"

mkdir -p "$dist_dir"
uv build --out-dir "$dist_dir"
uv export --locked --no-hashes --no-dev --no-emit-project --no-editable --output-file "$requirements_file"
uv venv --no-project --python "$python_version" "$venv_dir"
uv pip install --python "$venv_dir/bin/python" --strict --requirements "$requirements_file"
uv pip install --python "$venv_dir/bin/python" --no-deps "$dist_dir"/*.whl
PYTHONPATH= "$venv_dir/bin/python" scripts/check_distribution.py \
    --dist-dir "$dist_dir" \
    --installed-python "$venv_dir/bin/python"
