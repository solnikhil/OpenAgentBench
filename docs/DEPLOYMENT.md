# Deploying the runner (Linux VPS, e.g. Oracle Cloud)

Status: the procedure and scripts are tested locally (container sandbox) and
in CI on GitHub's Ubuntu runner. **No Oracle VPS was available to this work;
the VPS deployment is not verified.** The host checks still to run there are
listed at the end.

## Requirements (measured, not assumed)

| Item | Requirement | Evidence |
|---|---|---|
| Architecture | x86_64 or aarch64 | `install.sh` refuses others; the harness is pure Python |
| OS | Linux with unprivileged user namespaces | `isolation-probe` must pass as the runner account |
| Python | 3.11-3.14 (system or toolcache) | CI matrix; readiness `runtime` |
| Packages | git, bubblewrap >= 0.5 (tested 0.12.0), python3-venv | `install.sh` |
| Memory | about 45 MiB peak per process for the offline smoke; budget 1 GiB per concurrent browser sandbox (its RLIMIT_AS) | `deploy/smoke.sh` measured 43.4 MiB peak RSS, 25 s wall, 8 vCPU x86_64 |
| Disk | about 6 MiB code and tasks; artifacts grow with runs (each attempt is bounded by a 64 MiB trace cap); readiness requires 2 GiB free by default | `du`, readiness `artifact_storage` |
| CPU | any; runs are sequential | - |
| Network | outbound HTTPS to the chosen inference endpoints only; no inbound port | - |

A hosted inference API is separate from this runner. Running a large model
locally on the same VPS is not assumed and not supported by these scripts.

## Install (pinned)

```bash
sudo deploy/install.sh <40-character-commit> [repo-url]
sudo -u oab /opt/openagentbench/current/deploy/preflight.sh
```

`install.sh` creates the system account `oab` (no login shell), installs
bubblewrap, clones the exact commit into `/opt/openagentbench/<commit>`,
creates a virtualenv with no third-party packages, links `current`, and
creates `/var/lib/openagentbench/{runs,recordings,backups}` (0750 oab) and an
empty `/etc/openagentbench/credentials.env` (0640 root:oab). It opens no port
and starts nothing that spends.

Put the API key variables named by the plan (`api_key_env`) into
`credentials.env` as root. Nothing else reads that file; artifacts never
contain its values (registered secrets are scrubbed, and tests scan every
artifact for planted markers).

AppArmor hosts that set `kernel.apparmor_restrict_unprivileged_userns=1`
(Ubuntu 24.04) need a profile that lets `/usr/bin/bwrap` create user
namespaces (Ubuntu ships `bwrap-userns-restrict` in recent apparmor
packages); do not disable the restriction globally on a shared host.

## Validate, run, recover

```bash
# readiness + offline smoke, as oab (no inference call)
sudo -u oab /opt/openagentbench/current/deploy/preflight.sh /var/lib/openagentbench/plans/<name>/plan.json
# an authorized plan (never auto-restarts)
sudo systemctl start openagentbench-plan@<name>
# after a crash, reboot or Ctrl-C: continue from the checkpoint
sudo -u oab /opt/openagentbench/current/deploy/ops.sh resume <name>
```

Plans live in `/var/lib/openagentbench/plans/<name>/` (`plan.json` from
`plan-eval`, `authorization.json` signed by the operator).

## Backup, restore, retention, logs, upgrade

```bash
sudo -u oab deploy/ops.sh backup                       # tar.gz in /var/lib/openagentbench/backups
sudo -u oab deploy/ops.sh restore <archive> <empty-dir> # path-checked extraction
sudo -u oab deploy/ops.sh prune 90                      # drops traces older than 90 days, keeps summaries/ledgers
sudo -u oab deploy/ops.sh rotate-logs                   # plan logs over 50 MiB rotate; 5 kept
sudo -u oab deploy/ops.sh upgrade <commit>              # refuses while any run holds a lock
```

## Access and inspection

There is no dashboard, no listening service and no browser-debugging port.
Operators connect with SSH keys and inspect artifacts with
`python -m harness.cli report`, `replay <run-dir>` (writes a static HTML file
to copy out with `scp`) and `review-failures`. The world server of each
attempt exists only as a Unix socket inside that attempt's directory.

## Unexecuted host checks for the Oracle VPS

1. `uname -m`, `free -m`, `df -h /var/lib`, `nproc` recorded in the deployment log.
2. `bwrap --version`; `sysctl user.max_user_namespaces` > 0; AppArmor/SELinux userns policy.
3. `sudo -u oab python -m harness.cli isolation-probe` reports `ok: true` and `process_limit_enforced: true`.
4. `deploy/preflight.sh` passes, including the smoke test and backup/restore round trip.
5. Outbound HTTPS to each planned endpoint works from the runner (done by the authorized plan's first request, not by readiness).
6. `systemctl start openagentbench-plan@<shakedown>` with the authorized 45-attempt plan; then `report`.

Until these are run on the VPS, label the deployment "procedure tested locally and in CI; VPS unverified".
