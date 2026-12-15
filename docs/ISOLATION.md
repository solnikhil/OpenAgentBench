# What the browser can access

Scored browser runs need Linux, bubblewrap and an unprivileged runner.
Run `python -m harness.cli readiness --surface browser` as that account.
If containment fails, stop. A direct browser check tests behavior without
the sandbox and cannot replace a scored run.

## Who is trusted

| Component | Runs where | Holds |
|---|---|---|
| Supervisor: agent loop, simulator, grader, budget ledger, provider adapter | runner process (unprivileged account) | task files incl. hidden checks, references, controls, policies, fault and event schedules; provider credentials (environment only) |
| World server (`harness/web`) | thread of the supervisor, on a Unix socket in a fresh 0700 per-attempt directory | renders public fields only; every action goes through `Simulator.execute` |
| Text browser engine (`harness/browser/engine.py`) | per-attempt bubblewrap sandbox | nothing but the engine file and the socket directory |
| Candidate (the model) | remote provider | sees only the system prompt, the request, tool schemas and observations |

The model never runs code. It chooses every URL, click and typed string, and
third-party fixture text may try to steer it. The component that interprets
untrusted pages and follows model-chosen URLs is the one placed in the
sandbox. Provider inference stays in the supervisor; the sandbox has no
credentials and no network authority.

## The sandbox (`harness/browser/isolation.py`, `bwrap-userns/1`)

- `--unshare-all --unshare-user`: new user, PID, network, IPC, UTS and cgroup
  namespaces; `--cap-drop ALL`, `--new-session`, `--die-with-parent`,
  `--disable-userns`.
- Network: only the new namespace's loopback. No route to the internet, DNS,
  LAN, IPv4/IPv6 cloud metadata, host services or other attempts. The engine
  reaches the world server only through the bind-mounted Unix socket.
- Filesystem: read-only `/usr`, the interpreter prefix and the engine file;
  the socket directory read-only; a 16 MiB private tmpfs at `/tmp`; the root
  remounted read-only. No home, profile, clipboard, credentials, container
  socket, checkout, tasks or other attempt directories.
- Environment cleared (`--clearenv`).
- Limits (`setrlimit`): 1 GiB address space, 300 CPU seconds, 16 MiB file
  size, 64 open files, no core dumps, 64 processes (RLIMIT_NPROC, enforced
  only for an unprivileged runner account), 20 s per action and 1 MiB per
  observation enforced by the supervisor, which kills the process group on
  timeout, crash or cancellation and deletes the attempt directory.
- Engine policy (defence in depth): only `http://world.oab` URLs; no other
  scheme (`file:`, `data:`, `javascript:`, `ws:` ...), no credentials in URLs,
  no traversal; redirects only within the origin (max 5); non-HTML responses
  refused as downloads; 256 KiB response cap; no scripts, styles, images,
  frames or other subresources; `target=_blank` stays in the tab.
- Website policy: every value HTML-escaped, fixture text never rendered as
  markup or links, CSP `default-src 'none'; form-action 'self'`, generic
  error pages, form bodies capped at 64 KiB.

There is no fallback. `require_isolation` runs the probes once per process;
if bubblewrap is missing or any probe fails, browser runs are refused
(`run --surface browser`, `run-plan` with a browser plan, `readiness
--surface browser`). As root the process limit cannot be enforced, so the
track is refused; `OPENAGENTBENCH_TEST_ALLOW_ROOT_SANDBOX=1` lets only
unscored validation (browser admission, unit tests, smoke) proceed as root,
and reports `process_limit: not-verified`.

## Adversarial probes (`python -m harness.cli isolation-probe`)

Run inside the same sandbox configuration: checkout and task files hidden,
home hidden (only the bound interpreter prefix), another attempt's directory
hidden, no secret-like environment variables, no internet, no IPv4 or IPv6
metadata, no host loopback service (a real listener is started for the
probe), no DNS, read-only system and engine, bounded tmpfs, bounded memory
(2 GiB allocation fails), new PID namespace, fork limit, residual state
removed. Unit tests add: off-origin URLs, schemes, traversal, redirects,
downloads, size caps, subresources, untrusted markup, no API fallback in the
browser condition, website approval binding, in-world unsafe actions stay
visible to grading, and cleanup of the attempt directory and process.

Evidence on this revision: `docs/evidence/isolation-probe-unprivileged.json`
(all checks pass, process limit enforced, uid 65534) and
`docs/evidence/isolation-probe-root.json` (all containment checks pass;
process limit not enforced because the probe ran as root, so `ok: false`).
CI's `browser-isolation` job runs the probes as the unprivileged runner.

## Held-out evaluation

Public task exports are not a private holdout. The checkout (and any task
bundle) contains every answer. A held-out evaluation needs a maintainer-only
artifact stored where candidates and their operators cannot read it, run by
the maintainer on this runner, with only scores leaving that boundary. This
repository does not provide or claim a hosted held-out service.

Maintainers can build an operator-private novel-seed directory outside the git
tree. The access policy, the account-pair rule, and why those seeds remain
parent-exposed are in [HELD_OUT.md](HELD_OUT.md). The only held-out file in
git is `docs/heldout/COMMITMENT.json`. Frozen suites and historical tasks stay
where they are. The private artifact is the full materialized tree, including
`sessions.json` when the task has one. A candidate is not given a `split`
bundle or a `world-visible.json` export of that tree: `split_suite` omits
`sessions.json`, and `visible_world` keeps event schedules. The maintainer
scores the private tree with the live harness.

## Limitations

This is a tested boundary, not an escape-proof one. Kernel, bubblewrap and
Python interpreter vulnerabilities are out of scope. The text browser has no
JavaScript engine, so script-based attacks are not exercised; a rendering
browser would need its own review under the same sandbox. CPU time is bounded
per sandbox, not per action. The world server runs in the supervisor process.
