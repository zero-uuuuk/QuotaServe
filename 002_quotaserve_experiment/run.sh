#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$SCRIPT_DIR/../.venv/bin/python}"

cd "$SCRIPT_DIR/.."
exec uv run --python "$PYTHON_BIN" "$SCRIPT_DIR/runner.py" --config "$SCRIPT_DIR/config.yaml" "$@"
