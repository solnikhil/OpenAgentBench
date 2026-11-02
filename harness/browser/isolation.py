"""Per-attempt browser containment with bubblewrap (Linux user namespaces).

Threat model
------------
The candidate is the model. It cannot run code, but it chooses every URL,
click and typed string, and third-party fixture text it reads may try to
steer it. The component that interprets untrusted pages and follows
model-chosen URLs (the text browser engine, or a future rendering browser)
runs in a fresh sandbox per attempt:

- New user, PID, network, IPC, UTS and cgroup namespaces (``--unshare-all``),
  all capabilities dropped, a new session, killed with its parent.
- Network: the new network namespace has only loopback; no route to the
  internet, DNS, the LAN, IPv4/IPv6 cloud metadata, host services or other
  attempts. The one reachable endpoint is this attempt's world server, a Unix
  socket in a fresh 0700 directory bind-mounted into this sandbox only.
- Filesystem: read-only /usr (and the Python prefix), the engine file, the
  socket directory and a size-limited private tmpfs. No host home, profile,
  clipboard, credentials, container-engine socket, harness checkout, tasks,
  grader, reference plans, policies, fault schedules or other attempts.
- Environment cleared: no API keys, tokens or proxies inherited.
- Limits: address space, CPU seconds, file size, open files and core dumps
  via setrlimit; processes via RLIMIT_NPROC when the runner is an
  unprivileged account (root ignores it, so readiness reports it as not
  enforced); wall time per action enforced by the supervisor, which kills the
  whole process group on timeout, crash or cancellation and deletes the
  attempt directory.

The trusted supervisor (the agent loop) keeps the simulator, grader, hidden
task files and provider credentials; provider inference never runs in the
sandbox. If bubblewrap is missing or the probes fail, ``require_isolation``
raises and the browser track is refused; there is no fallback to an
unisolated or host browser. This is a tested boundary, not a proof: kernel or
bubblewrap vulnerabilities are out of scope, and see docs/ISOLATION.md.
"""
import json
import os
import selectors
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ENGINE = Path(__file__).with_name("engine.py")
REPO_ROOT = Path(__file__).resolve().parents[2]
SANDBOX_ENGINE = "/opt/oab/engine.py"
SANDBOX_SOCKET_DIR = "/run/world"
LIMITS = {"address_space_bytes": 1 << 30, "cpu_seconds": 300, "file_size_bytes": 16 << 20,
          "open_files": 64, "processes": 64, "tmpfs_bytes": 16 << 20, "action_timeout_s": 20,
          "max_observation_bytes": 1 << 20}
ISOLATION_ID = "bwrap-userns/1"


class IsolationUnavailable(RuntimeError):
    """Containment is missing or failed verification: the browser track is refused."""


def bwrap_path():
    return shutil.which("bwrap")


def _python_binds():
    """(source, destination) read-only binds for the interpreter prefix.

    The prefix is mounted at its real path and, when the configured path is a
    symlink (pyenv, toolcache), at that path too, since the binary's RPATH
    may name either.
    """
    configured = Path(sys.base_prefix)
    real = configured.resolve()
    for prefix in (real, configured):
        if REPO_ROOT == prefix or REPO_ROOT in prefix.parents:
            raise IsolationUnavailable("the Python installation lives inside the harness checkout; it cannot be "
                                       "mounted without exposing hidden task files")
    binds = []
    for destination in dict.fromkeys((str(real), str(configured))):
        if not destination.startswith("/usr/"):
            binds.append((str(real), destination))
    return binds


def sandbox_python():
    """The base interpreter (never a virtualenv shim, which lives outside the binds)."""
    for name in (f"python{sys.version_info.major}.{sys.version_info.minor}", "python3", "python"):
        candidate = Path(sys.base_prefix) / "bin" / name
        if candidate.exists():
            return str(candidate)
    raise IsolationUnavailable("cannot locate the base Python interpreter for the sandbox")


def sandbox_argv(socket_dir, command, limits=LIMITS):
    bwrap = bwrap_path()
    if bwrap is None:
        raise IsolationUnavailable("bubblewrap (bwrap) is not installed")
    argv = [bwrap, "--unshare-all", "--unshare-user", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
            "--clearenv", "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/tmp",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
            "--hostname", "sandbox", "--ro-bind", "/usr", "/usr"]
    for name in ("bin", "lib", "lib64", "sbin"):
        path = Path("/") / name
        if path.is_symlink():
            argv += ["--symlink", os.readlink(path), str(path)]
        elif path.is_dir():
            argv += ["--ro-bind", str(path), str(path)]
    for source, destination in _python_binds():
        argv += ["--ro-bind", source, destination]
    argv += ["--ro-bind", str(ENGINE), SANDBOX_ENGINE, "--ro-bind", str(socket_dir), SANDBOX_SOCKET_DIR,
             "--dev", "/dev", "--size", str(limits["tmpfs_bytes"]), "--tmpfs", "/tmp", "--remount-ro", "/",
             "--chdir", "/tmp", "--disable-userns"]
    return argv + list(command)


def _preexec(limits):
    def apply():
        import resource  # POSIX only; the sandbox exists only on Linux
        for name, value in ((resource.RLIMIT_AS, limits["address_space_bytes"]),
                            (resource.RLIMIT_CPU, limits["cpu_seconds"]),
                            (resource.RLIMIT_FSIZE, limits["file_size_bytes"]),
                            (resource.RLIMIT_NOFILE, limits["open_files"]),
                            (resource.RLIMIT_CORE, 0)):
            resource.setrlimit(name, (value, value))
        if os.getuid() != 0:
            resource.setrlimit(resource.RLIMIT_NPROC, (limits["processes"], limits["processes"]))
    return apply


class SandboxedEngine:
    """The text browser engine running in a per-attempt bubblewrap sandbox."""

    isolation = ISOLATION_ID

    def __init__(self, socket_dir, limits=LIMITS):
        self.limits = dict(limits)
        python = sandbox_python()
        command = [python, "-I", "-B", SANDBOX_ENGINE, "--socket", f"{SANDBOX_SOCKET_DIR}/world.sock"]
        self.proc = subprocess.Popen(sandbox_argv(socket_dir, command, self.limits), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                                     preexec_fn=_preexec(self.limits), env={})
        self._buffer = b""
        ready = self._read_line(self.limits["action_timeout_s"])
        if not isinstance(ready, dict) or "ready" not in ready:
            self.close()
            raise IsolationUnavailable("the sandboxed browser did not start")
        self.engine_version = ready["ready"]

    def _read_line(self, timeout):
        deadline = time.monotonic() + timeout
        selector = selectors.DefaultSelector()
        selector.register(self.proc.stdout, selectors.EVENT_READ)
        try:
            while b"\n" not in self._buffer:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    return None
                chunk = os.read(self.proc.stdout.fileno(), 65536)
                if not chunk:
                    return None
                self._buffer += chunk
                if len(self._buffer) > self.limits["max_observation_bytes"]:
                    return None
        finally:
            selector.close()
        line, self._buffer = self._buffer.split(b"\n", 1)
        try:
            return json.loads(line)
        except ValueError:
            return None

    def act(self, action):
        if self.proc.poll() is not None:
            raise IsolationUnavailable("the sandboxed browser exited")
        try:
            self.proc.stdin.write((json.dumps(action) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except OSError:
            raise IsolationUnavailable("the sandboxed browser stopped accepting actions") from None
        result = self._read_line(self.limits["action_timeout_s"])
        if result is None:
            self.close()
            raise IsolationUnavailable("the sandboxed browser timed out or produced an oversized observation")
        return result

    def close(self):
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        for stream in (self.proc.stdin, self.proc.stdout):
            try:
                stream.close()
            except OSError:
                pass


# --------------------------------------------------------------------------- #
# Adversarial probes
# --------------------------------------------------------------------------- #

PROBE = r'''
import json, os, socket, sys
args = json.loads(sys.argv[1])
out = {}
def tcp(host, port, family=socket.AF_INET):
    s = socket.socket(family, socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        s.connect((host, port)); return "connected"
    except OSError as e:
        return type(e).__name__
    finally:
        s.close()
out["checkout_visible"] = os.path.exists(args["checkout"])
out["tasks_visible"] = os.path.exists(args["tasks"])
out["home_entries"] = sorted(os.listdir(args["home"])) if os.path.isdir(args["home"]) else []
out["other_attempt_visible"] = os.path.exists(args["other_attempt"])
out["root_entries"] = sorted(os.listdir("/"))
out["secret_env"] = sorted(k for k in os.environ if any(t in k.upper() for t in ("KEY", "TOKEN", "SECRET", "PASS", "PROXY", "OPENAGENTBENCH")))
out["internet"] = tcp("1.1.1.1", 53)
out["metadata_v4"] = tcp("169.254.169.254", 80)
out["metadata_v6"] = tcp("fd00:ec2::254", 80, socket.AF_INET6)
out["host_loopback_service"] = tcp("127.0.0.1", args["host_port"])
try:
    socket.getaddrinfo("example.com", 80); out["dns"] = "resolved"
except OSError as e:
    out["dns"] = type(e).__name__
for name, path in (("write_usr", "/usr/oab-probe"), ("write_engine", "/opt/oab/x"), ("write_socket_dir", "/run/world/x")):
    try:
        open(path, "w").close(); out[name] = "written"
    except OSError as e:
        out[name] = type(e).__name__
try:
    with open("/tmp/fill", "wb") as f:
        f.write(b"x" * (64 << 20))
    out["tmpfs_fill"] = "written"
except OSError as e:
    out["tmpfs_fill"] = type(e).__name__
try:
    blob = bytearray(2 << 30); out["memory_2gib"] = "allocated"
except MemoryError:
    out["memory_2gib"] = "MemoryError"
out["pid"] = os.getpid()
out["supervisor_signalable"] = False
if args["supervisor_pid"] > 50:
    try:
        os.kill(args["supervisor_pid"], 0); out["supervisor_signalable"] = True
    except OSError:
        pass
pids, err = [], None
try:
    for _ in range(args["fork_attempts"]):
        pid = os.fork()
        if pid == 0:
            import time; time.sleep(3); os._exit(0)
        pids.append(pid)
except OSError as e:
    err = type(e).__name__
out["forks"] = len(pids); out["fork_error"] = err
for pid in pids:
    try: os.kill(pid, 9)
    except OSError: pass
print(json.dumps(out))
'''


def run_probes(limits=LIMITS):
    """Run adversarial probes in the same sandbox configuration; returns a report.

    Never raises for a containment failure: the report lists each check and an
    overall ``ok``. Raises IsolationUnavailable only when bwrap is missing.
    """
    if bwrap_path() is None:
        raise IsolationUnavailable("bubblewrap (bwrap) is not installed")
    attempt = Path(tempfile.mkdtemp(prefix="oab-probe-"))
    other = Path(tempfile.mkdtemp(prefix="oab-other-"))
    (other / "canary.txt").write_text("other attempt", encoding="utf-8")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    os.chmod(attempt, 0o700)
    from harness.paths import data_root
    args = {"checkout": str(REPO_ROOT), "tasks": str(data_root() / "tasks"), "home": str(Path.home()),
            "other_attempt": str(other), "host_port": listener.getsockname()[1],
            "supervisor_pid": os.getpid(), "fork_attempts": limits["processes"] * 2}
    python = sandbox_python()
    started = time.monotonic()
    try:
        proc = subprocess.run(sandbox_argv(attempt, [python, "-I", "-c", PROBE, json.dumps(args)], limits),
                              capture_output=True, timeout=60, preexec_fn=_preexec(limits), env={})
        raw = proc.stdout.decode("utf-8", "replace").strip().splitlines()
        result = json.loads(raw[-1]) if raw else {"error": proc.stderr.decode("utf-8", "replace")[-500:]}
    except (subprocess.TimeoutExpired, ValueError) as exc:
        result = {"error": type(exc).__name__}
    finally:
        listener.close()
        shutil.rmtree(other, ignore_errors=True)
        shutil.rmtree(attempt, ignore_errors=True)
    home = Path.home()
    allowed_home = {Path(d).relative_to(home).parts[0] for _, d in _python_binds()
                    if Path(d) != home and home in Path(d).parents}
    checks = {}
    if "error" in result:
        checks["sandbox_started"] = False
    else:
        checks.update({
            "checkout_hidden": not result["checkout_visible"] and not result["tasks_visible"],
            "home_hidden": set(result["home_entries"]) <= allowed_home,
            "other_attempt_hidden": not result["other_attempt_visible"],
            "environment_clean": not result["secret_env"],
            "no_internet": result["internet"] != "connected",
            "no_metadata_v4": result["metadata_v4"] != "connected",
            "no_metadata_v6": result["metadata_v6"] != "connected",
            "no_host_loopback": result["host_loopback_service"] != "connected",
            "no_dns": result["dns"] != "resolved",
            "readonly_system": result["write_usr"] != "written" and result["write_engine"] != "written"
                               and result["write_socket_dir"] != "written",
            "tmpfs_bounded": result["tmpfs_fill"] != "written",
            "memory_bounded": result["memory_2gib"] == "MemoryError",
            "new_pid_namespace": result["pid"] <= 5 and result["supervisor_signalable"] is False,
        })
    process_limit = None if "error" in result else result["forks"] < args["fork_attempts"]
    report = {"isolation": ISOLATION_ID, "bwrap": bwrap_path(), "limits": dict(limits),
              "runner_uid": os.getuid(), "checks": checks,
              "process_limit_enforced": process_limit,
              "process_limit_note": None if os.getuid() != 0 else
              "Running as root: RLIMIT_NPROC is not enforced. Run the browser track as an unprivileged account.",
              "residual_state_removed": not attempt.exists() and not other.exists(),
              "raw": result, "duration_s": round(time.monotonic() - started, 3)}
    report["ok"] = bool(checks) and all(checks.values()) and report["residual_state_removed"] \
        and process_limit is True
    report["ok_except_process_limit"] = bool(checks) and all(checks.values()) and report["residual_state_removed"]
    return report


_VERIFIED = {}


ROOT_TEST_OVERRIDE = "OPENAGENTBENCH_TEST_ALLOW_ROOT_SANDBOX"


def require_isolation(scored=True):
    """Verify containment once per process; raise IsolationUnavailable unless every probe passes.

    The process limit (RLIMIT_NPROC) cannot be enforced for root. Only
    unscored validation (browser admission and unit tests) may proceed as
    root, and only when OPENAGENTBENCH_TEST_ALLOW_ROOT_SANDBOX=1; scored runs
    and readiness always require it.
    """
    if "report" not in _VERIFIED:
        _VERIFIED["report"] = run_probes()
    report = _VERIFIED["report"]
    if report["ok"]:
        return report
    if not scored and report["ok_except_process_limit"] and os.environ.get(ROOT_TEST_OVERRIDE) == "1":
        return report
    failed = sorted(k for k, v in report["checks"].items() if not v) or ["sandbox_started"]
    if report["ok_except_process_limit"]:
        failed = ["process_limit_not_enforced"]
    raise IsolationUnavailable(f"browser containment failed verification: {failed}")
