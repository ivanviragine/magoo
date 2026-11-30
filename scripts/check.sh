#!/usr/bin/env bash
set -euo pipefail

run_lint=false
run_types=false

if [[ $# -eq 0 ]]; then
    run_lint=true
    run_types=true
fi

while [[ $# -gt 0 ]]; do
    case "$1" in
        --lint) run_lint=true; shift ;;
        --types) run_types=true; shift ;;
        *) echo "Usage: $0 [--lint] [--types]"; exit 1 ;;
    esac
done

if "$run_lint"; then
    uv run ruff check src/ tests/ scripts/
    uv run ruff format --check src/ tests/ scripts/
fi

if "$run_types"; then
    uv run mypy src/ scripts/
fi
