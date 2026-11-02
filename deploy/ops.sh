#!/usr/bin/env bash
# Operator helpers as the runner account. No command here spends money except
# `resume`, which continues an already authorized plan from its checkpoint.
#
#   deploy/ops.sh backup                 # tar.gz of all artifacts into $DATA/backups
#   deploy/ops.sh restore <archive> <empty-dir>
#   deploy/ops.sh resume <plan-name>     # run-plan --resume (same plan + authorization)
#   deploy/ops.sh prune <days>           # drop traces older than <days>; keeps summaries/ledgers
#   deploy/ops.sh rotate-logs            # keep the last 5 plan logs per plan, gzip older
#   deploy/ops.sh upgrade <revision>     # refuses while any plan or batch lock is held
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PY="${OAB_PYTHON:-$HERE/.venv-runtime/bin/python}"
[[ -x "$PY" ]] || PY="$(command -v python3)"
DATA="${OAB_DATA:-/var/lib/openagentbench}"
export OPENAGENTBENCH_HOME="$HERE"
cd "$HERE"
case "${1:-}" in
  backup)
    "$PY" -m harness.cli artifacts backup --root "$DATA/runs" \
      --archive "$DATA/backups/runs-$(date -u +%Y%m%dT%H%M%SZ).tar.gz" ;;
  restore)
    "$PY" -m harness.cli artifacts restore --archive "${2:?archive}" --root "${3:?empty destination}" ;;
  resume)
    P="$DATA/plans/${2:?plan name}"
    "$PY" -m harness.cli run-plan --plan "$P/plan.json" --authorization "$P/authorization.json" \
      --output-dir "$DATA/runs" --record "$DATA/recordings" --resume ;;
  prune)
    "$PY" -m harness.cli artifacts prune --root "$DATA/runs" --keep-days "${2:?days}" ;;
  rotate-logs)
    for log in "$DATA"/plan-*.log; do
      [[ -f "$log" ]] || continue
      size=$(stat -c %s "$log")
      if (( size > 50 * 1024 * 1024 )); then
        mv "$log" "$log.$(date -u +%Y%m%dT%H%M%SZ)" && gzip "$log".*[0-9]Z
      fi
      ls -1t "$log".*.gz 2>/dev/null | tail -n +6 | xargs -r rm -f
    done ;;
  upgrade)
    REV="${2:?revision}"
    "$PY" - "$DATA/runs" <<'EOF'
import sys
from pathlib import Path
from harness.locking import LockHeld, exclusive_lock
for lock in Path(sys.argv[1]).rglob(".openagentbench.lock"):
    try:
        with exclusive_lock(lock.parent):
            pass
    except LockHeld:
        sys.exit(f"a run holds {lock.parent}; upgrade refused")
EOF
    echo "no run in progress; as root: deploy/install.sh $REV, then deploy/preflight.sh as oab" ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
