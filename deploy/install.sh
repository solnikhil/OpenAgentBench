#!/usr/bin/env bash
# Reproducible runner install for a Linux host (x86_64 or aarch64), e.g. an Oracle VPS.
#
#   sudo deploy/install.sh <git-revision> [<repo-url>]
#
# Creates the unprivileged account `oab`, installs bubblewrap and a pinned
# checkout at /opt/openagentbench/<revision>, a virtualenv using the system
# Python (3.11-3.14), the data/artifact root /var/lib/openagentbench and an
# empty credentials file /etc/openagentbench/credentials.env (0640 root:oab).
# It never writes credentials, opens no port and starts nothing that spends.
set -euo pipefail

REVISION="${1:?usage: install.sh <git-revision> [<repo-url>]}"
REPO="${2:-https://github.com/solnikhil/OpenAgentBench.git}"
PREFIX=/opt/openagentbench
DATA=/var/lib/openagentbench
ETC=/etc/openagentbench

if [[ "$(id -u)" != 0 ]]; then echo "run as root (it creates a system account)" >&2; exit 2; fi
ARCH="$(uname -m)"
case "$ARCH" in x86_64|aarch64) ;; *) echo "unsupported architecture $ARCH (x86_64, aarch64)" >&2; exit 2;; esac
if [[ "$REVISION" =~ ^[0-9a-f]{40}$ ]]; then :; else echo "pin a full 40-character commit, not a branch" >&2; exit 2; fi

if command -v apt-get >/dev/null; then
  apt-get update -q && apt-get install -y -q bubblewrap git python3 python3-venv
elif command -v dnf >/dev/null; then
  dnf install -y -q bubblewrap git python3
else
  echo "install bubblewrap, git and python3 (3.11+) with your package manager, then rerun" >&2; exit 2
fi
PY="$(command -v python3)"
"$PY" - <<'EOF'
import sys
if not ((3, 11) <= sys.version_info[:2] <= (3, 14)):
    sys.exit(f"python {sys.version.split()[0]} is unsupported; need 3.11-3.14")
EOF

id oab >/dev/null 2>&1 || useradd --system --create-home --home-dir "$DATA" --shell /usr/sbin/nologin oab
install -d -o oab -g oab -m 0750 "$DATA" "$DATA/runs" "$DATA/recordings" "$DATA/backups"
install -d -o root -g oab -m 0750 "$ETC"
[[ -f "$ETC/credentials.env" ]] || install -o root -g oab -m 0640 /dev/null "$ETC/credentials.env"

TARGET="$PREFIX/$REVISION"
if [[ ! -d "$TARGET" ]]; then
  git clone --quiet "$REPO" "$TARGET"
  git -C "$TARGET" checkout --quiet --detach "$REVISION"
fi
test "$(git -C "$TARGET" rev-parse HEAD)" = "$REVISION"
"$PY" -m venv "$TARGET/.venv-runtime"
# No third-party packages: the harness is standard-library only.
"$TARGET/.venv-runtime/bin/pip" install --quiet --no-deps --no-build-isolation "$TARGET" 2>/dev/null \
  || "$TARGET/.venv-runtime/bin/pip" install --quiet --no-deps "$TARGET"
chown -R root:oab "$TARGET" && chmod -R g+rX,o-rwx "$TARGET"
ln -sfn "$TARGET" "$PREFIX/current"

# Unprivileged user namespaces must be available to the oab account.
if [[ -f /proc/sys/kernel/apparmor_restrict_unprivileged_userns ]] && \
   [[ "$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns)" = 1 ]]; then
  echo "note: AppArmor restricts unprivileged user namespaces; deploy/apparmor-bwrap documents the profile" >&2
fi
install -m 0644 "$TARGET/deploy/openagentbench-plan@.service" /etc/systemd/system/ 2>/dev/null || true
command -v systemctl >/dev/null && systemctl daemon-reload || true
echo "installed $REVISION at $TARGET; next: sudo -u oab $PREFIX/current/deploy/preflight.sh"
