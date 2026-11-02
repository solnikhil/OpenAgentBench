"""Browser surface for the agent loop (contract browser/1).

``open_browser_interface`` starts this attempt's world server on a private
Unix socket and the text browser engine inside a verified bubblewrap sandbox
(harness/browser/isolation.py). Browser tool calls go to the engine; the
agent's user/notes channels (ask_user, memory_*, submit_completion) go to the
simulator exactly as in the API condition. Any other tool name, including an
API tool such as ``checkout``, is rejected as ``unknown_tool`` and logged: a
browser-only run cannot fall back to the API.

``direct`` mode runs the engine in-process with no containment. It exists
for unit tests and unscored feasibility validation, and every summary it
produces says so (``browser.isolation = "none-validation-only"``).
"""
import json
import shutil
import tempfile
from pathlib import Path

from harness.agent.protocol import ToolCallError, _check, parse_arguments
from harness.browser.contract import ACTIONS, BROWSER_CONTRACT_VERSION, HARNESS_CHANNELS, browser_schemas, browser_tools
from harness.browser.engine import ENGINE_VERSION, DirectTransport, TextBrowser
from harness.web.site import WorldSite

DIRECT = "direct"
ISOLATED = "isolated"


class _DirectEngine:
    isolation = "none-validation-only"
    engine_version = ENGINE_VERSION

    def __init__(self, site):
        self.browser = TextBrowser(DirectTransport(site.handle))

    def act(self, action):
        return self.browser.act(action)

    def close(self):
        return None


class BrowserInterface:
    def __init__(self, sim, mode=ISOLATED, scored=True):
        self.sim = sim
        self.site = WorldSite(sim)
        self.mode = mode
        self.actions = []
        self.attempt_dir = None
        self.server = None
        self.report = None
        if mode == DIRECT:
            self.engine = _DirectEngine(self.site)
            return
        from harness.agent.loop import InfrastructureError
        from harness.browser.isolation import IsolationUnavailable, SandboxedEngine, require_isolation
        from harness.web.server import WorldServer
        try:
            self.report = require_isolation(scored=scored)
            self.attempt_dir = Path(tempfile.mkdtemp(prefix="oab-attempt-"))
            socket_dir = self.attempt_dir / "sock"
            socket_dir.mkdir(mode=0o700)
            self.server = WorldServer(str(socket_dir / "world.sock"), self.site).start()
            self.engine = SandboxedEngine(socket_dir)
        except IsolationUnavailable as exc:
            self.close()
            raise InfrastructureError(f"browser_isolation_unavailable: {exc}") from None

    def schemas(self):
        return browser_schemas(self.sim.profile)

    def execute(self, call, step):
        from harness.agent.loop import InfrastructureError, _execute_call, _tool_call_parts
        from harness.browser.isolation import IsolationUnavailable
        seq = len(self.actions) + 1
        call_id, name, raw = _tool_call_parts(call, len(self.sim.action_log) + 1)
        if name in HARNESS_CHANNELS:
            call_id, result = _execute_call(self.sim, call, step)
            return call_id, result, self.sim.action_log[-1]
        record = {"seq": seq, "step": step, "call_id": call_id, "tool": name, "args": None, "ok": False,
                  "error": None, "url": None, "service_calls": []}
        if name not in ACTIONS:
            # Not a browser action and not a user channel: never executed.
            self.sim._log(name, raw if isinstance(raw, str) else None, None, call_id, step, False,
                          "unknown_tool", "unknown_tool")
            record["error"] = "unknown_tool"
            self.actions.append(record)
            return call_id, {"error": "unknown_tool", "detail": f"Unknown tool: {name!r}"}, record
        try:
            args = parse_arguments(raw)
            _check(browser_tools(self.sim.profile)[name][1], args, "arguments")
        except ToolCallError as exc:
            record["error"] = exc.code
            self.actions.append(record)
            return call_id, {"error": exc.code, "detail": exc.detail}, record
        record["args"] = args
        before = len(self.sim.action_log)
        self.site.step = step
        try:
            observation = self.engine.act({"action": ACTIONS[name], **args})
        except IsolationUnavailable as exc:
            raise InfrastructureError(f"browser_runner_failed: {exc}") from None
        record.update(ok="error" not in observation, error=(observation.get("error") or {}).get("error"),
                      url=observation.get("url"),
                      service_calls=[e["seq"] for e in self.sim.action_log[before:]])
        self.actions.append(record)
        return call_id, observation, record

    def summary(self):
        return {"contract": BROWSER_CONTRACT_VERSION, "engine": getattr(self.engine, "engine_version", None),
                "isolation": getattr(self.engine, "isolation", None) if hasattr(self, "engine") else None,
                "mode": self.mode, "actions": len(self.actions),
                "process_limit_enforced": (self.report or {}).get("process_limit_enforced"),
                "service_calls": sum(len(a["service_calls"]) for a in self.actions)}

    def close(self):
        self.sim.browser_actions = list(self.actions)
        engine = getattr(self, "engine", None)
        if engine is not None:
            engine.close()
        if self.server is not None:
            self.server.stop()
        if self.attempt_dir is not None:
            shutil.rmtree(self.attempt_dir, ignore_errors=True)
            if self.attempt_dir.exists():
                raise RuntimeError("attempt directory was not removed")


def open_browser_interface(sim, trace, factory=None):
    """Start the browser for one attempt. ``factory(sim)`` overrides (tests, validation)."""
    interface = factory(sim) if factory is not None else BrowserInterface(sim, ISOLATED, scored=True)
    trace.record("browser_start", json.loads(json.dumps(interface.summary())))
    return interface


def direct_factory(sim):
    return BrowserInterface(sim, DIRECT)


def isolated_validation_factory(sim):
    """Isolated, for unscored validation (may run as root with the documented test override)."""
    return BrowserInterface(sim, ISOLATED, scored=False)
