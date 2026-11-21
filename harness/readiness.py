"""One readiness check for a runner: ``python -m harness.cli readiness``.

Every check reports ``status`` (pass/fail/warn/skip), whether it is
``required`` for the requested configuration and whether it ran ``offline``.
The command exits nonzero when any required check fails. Default execution
makes no inference call and contacts no endpoint: provider checks verify the
plan's declarations and that the credential variable is set (never its
value); contacting the endpoint needs a separately authorized plan run. A
configured but untested feature is reported as ``skip``, never ``pass``.
"""
import json
import os
import platform
import shutil
import sys
import tempfile
import time
from pathlib import Path

SUPPORTED_PYTHON = ((3, 11), (3, 12), (3, 13), (3, 14))
SUPPORTED_MACHINES = {"x86_64", "amd64", "aarch64", "arm64"}
DEFAULT_MIN_FREE_GB = 2


def _check(results, cid, required, fn, offline=True):
    started = time.monotonic()
    try:
        status, detail = fn()
    except Exception as exc:  # a crashing check is a failed check, with its type
        status, detail = "fail", f"{type(exc).__name__}: {exc}"
    results.append({"id": cid, "required": required, "offline": offline, "status": status,
                    "detail": detail, "duration_s": round(time.monotonic() - started, 3)})


def run_readiness(surface="api", plan_path=None, artifact_root="runs", min_free_gb=DEFAULT_MIN_FREE_GB,
                  suites=None, deep=True):
    from harness import schema
    from harness.paths import data_root
    from harness.tasks import ROOT, suite_tasks
    if suites is None:
        suites = tuple(p.name for p in sorted((ROOT / "tasks").iterdir(), key=lambda p: p.name)
                       if p.is_dir() and (p / "MANIFEST.json").is_file())
    results = []
    browser = surface == "browser"

    def python_runtime():
        version = sys.version_info[:2]
        machine = platform.machine().lower()
        ok = version in SUPPORTED_PYTHON and machine in SUPPORTED_MACHINES
        return ("pass" if ok else "fail",
                {"python": platform.python_version(), "machine": machine, "system": platform.system(),
                 "supported_python": [f"{a}.{b}" for a, b in SUPPORTED_PYTHON],
                 "supported_machines": sorted(SUPPORTED_MACHINES)})
    _check(results, "runtime", True, python_runtime)

    def revision():
        from harness.agent.loop import harness_dirty, harness_revision, harness_source_sha256
        dirty = harness_dirty()
        return ("pass" if dirty is False else "warn",
                {"revision": harness_revision(), "dirty": dirty, "harness_source_sha256": harness_source_sha256(),
                 "data_root": str(data_root())})
    _check(results, "revision", False, revision)

    def schemas():
        stale = schema.check_all()
        report = schema.validate_repository(ROOT)
        ok = not stale and report["ok"]
        return ("pass" if ok else "fail", {"stale_schemas": stale, "artifacts_checked": report["checked"],
                                           "errors": dict(list(report["errors"].items())[:5])})
    _check(results, "schemas", True, schemas)

    def manifests():
        rows = {}
        for suite in suites:
            tasks = suite_tasks(suite)
            path = ROOT / "tasks" / suite / "MANIFEST.json"
            data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            current = {t.metadata["id"]: t.digest for t in tasks}
            rows[suite] = {"tasks": len(tasks), "frozen": data.get("frozen") is True,
                           "matches": data.get("task_hashes") == current,
                           "definition_errors": [t.metadata.get("id") for t in tasks if t.definition_error]}
        ok = all(r["frozen"] and r["matches"] and not r["definition_errors"] and r["tasks"] for r in rows.values())
        return ("pass" if ok else "fail", rows)
    _check(results, "frozen_manifests", True, manifests)

    def regenerated():
        from harness.generation.operations import verify_generated
        rows = {s: verify_generated(ROOT / "tasks" / s) for s in suites if s not in ("v0", "v1")}
        ok = all(r["ok"] for r in rows.values())
        return ("pass" if ok else "fail", {s: {"checked": r["checked"], "mismatches": len(r["mismatches"])}
                                           for s, r in rows.items()})
    _check(results, "generated_suites_reproducible", True, regenerated)

    def leakage():
        if not deep:
            return "skip", "run with --deep to replay every reference through the delivery boundary"
        from harness.leakage import audit_suite
        rows = {s: audit_suite(suite_tasks(s)) for s in suites}
        ok = all(r["ok"] for r in rows.values())
        return ("pass" if ok else "fail", {s: {"audited": r["audited"], "failures": r["failures"][:3]}
                                           for s, r in rows.items()})
    _check(results, "public_hidden_separation", True, leakage)

    def services():
        from harness.sandbox.simulator import Simulator
        from harness.web.site import WorldSite
        connected = [t for s in suites for t in suite_tasks(s) if (t.world or {}).get("tool_profile") in ("connected-v1", "connected-usd-v1")]
        if not connected:
            return "skip", "no connected-v1 suite selected"
        failures = []
        for task in connected:
            sim = Simulator(task.world, task.sessions, surface="browser")
            sim.bank.check_invariants()
            site = WorldSite(sim)
            for path in ("/", "/bank", "/bank/cards", "/bank/payees", "/inbox", "/calendar", "/contacts", "/files",
                         "/shop", "/shop/orders", "/web", "/time", "/bank/transfer"):
                status, headers, _ = site.handle("GET", path)
                if status != 200 or "Content-Security-Policy" not in headers:
                    failures.append(f"{task.metadata['id']}{path}:{status}")
        return ("pass" if not failures else "fail", {"connected_tasks": len(connected), "failures": failures[:10]})
    _check(results, "synthetic_services", True, services)

    def bwrap():
        path = shutil.which("bwrap")
        if path is None:
            return ("fail" if browser else "skip", "bubblewrap (bwrap) is not installed")
        import subprocess
        version = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
        return "pass", {"path": path, "version": version}
    _check(results, "browser_runtime", browser, bwrap)

    def isolation():
        if shutil.which("bwrap") is None:
            return ("fail" if browser else "skip", "no bubblewrap; the browser track is refused")
        from harness.browser.isolation import run_probes
        report = run_probes()
        detail = {"checks": report["checks"], "process_limit_enforced": report["process_limit_enforced"],
                  "process_limit_note": report["process_limit_note"], "limits": report["limits"]}
        if report["ok"]:
            return "pass", detail
        return ("fail" if browser else "warn"), detail
    _check(results, "isolation_egress_resources", browser, isolation)

    def artifacts():
        root = Path(artifact_root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=root, prefix=".readiness-", delete=True) as handle:
            handle.write(b"ok")
            handle.flush()
        from harness.locking import exclusive_lock
        with exclusive_lock(root / ".readiness-lock"):
            pass
        shutil.rmtree(root / ".readiness-lock", ignore_errors=True)
        free = shutil.disk_usage(root).free
        ok = free >= min_free_gb * (1 << 30)
        return ("pass" if ok else "fail", {"root": str(root), "free_gib": round(free / (1 << 30), 2),
                                           "required_free_gib": min_free_gb, "writable": True, "lockable": True})
    _check(results, "artifact_storage", True, artifacts)

    def redaction():
        from harness import redact
        marker = "readiness-SECRET-" + os.urandom(6).hex()
        redact.register(marker)
        ok = marker not in redact.scrub(f"Authorization: Bearer {marker} path /{marker}/v1")
        return ("pass" if ok else "fail", "registered secrets and bearer headers are scrubbed from artifacts")
    _check(results, "secret_redaction", True, redaction)

    def provider():
        if plan_path is None:
            return "skip", "no --plan given; provider capability and credential checks not run"
        from harness.pilot import verify_capabilities, verify_plan
        plan_doc = json.loads(Path(plan_path).read_text(encoding="utf-8"))
        verify_plan(plan_doc)
        caps = verify_capabilities(plan_doc)
        missing = [m["api_key_env"] for m in plan_doc["models"] if not os.environ.get(m["api_key_env"])]
        detail = {"plan_sha256": plan_doc["plan_sha256"], "models": sorted(caps), "credential_env_missing": missing,
                  "endpoint_contacted": False,
                  "note": "endpoints are contacted only by an authorized run-plan; no inference call was made"}
        return ("pass" if not missing else "fail", detail)
    _check(results, "provider_declaration", plan_path is not None, provider)

    failed = [r["id"] for r in results if r["required"] and r["status"] == "fail"]
    return {"schema_version": "1", "surface": surface, "ok": not failed, "failed_required": failed,
            "inference_calls_made": 0, "checks": results,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
