#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

cd "$SCRIPT_DIR/.."
source .venv/bin/activate
RESULT_INFO="$(mktemp)"
trap 'rm -f "$RESULT_INFO"' EXIT

status=0
python "$SCRIPT_DIR/runner.py" --config "$SCRIPT_DIR/config.yaml" \
  --result-info-file "$RESULT_INFO" "$@" || status=$?
if [[ -s "$RESULT_INFO" ]]; then
  python "$SCRIPT_DIR/scripts/metrics.py" "$RESULT_INFO" || status=1
fi
exit "$status"
