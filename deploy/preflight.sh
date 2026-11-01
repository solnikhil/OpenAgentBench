#!/usr/bin/env bash
# Readiness plus the offline smoke test, as the runner account. Makes no inference call.
#
#   sudo -u oab /opt/openagentbench/current/deploy/preflight.sh [plan.json]
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PY="${OAB_PYTHON:-$HERE/.venv-runtime/bin/python}"
[[ -x "$PY" ]] || PY="$(command -v python3)"
DATA="${OAB_DATA:-/var/lib/openagentbench}"
export OPENAGENTBENCH_HOME="$HERE"
cd "$HERE"
if [[ "$(id -u)" = 0 ]]; then echo "run as the unprivileged runner account, not root" >&2; exit 2; fi
PLAN_ARGS=()
[[ $# -ge 1 ]] && PLAN_ARGS=(--plan "$1")
"$PY" -m harness.cli readiness --surface browser --artifact-root "$DATA/runs" \
  --out "$DATA/readiness-$(date -u +%Y%m%dT%H%M%SZ).json" "${PLAN_ARGS[@]}" > /dev/null
"$HERE/deploy/smoke.sh"
echo "preflight passed"
