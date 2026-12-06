"""Exercise observation-only interfaces and dry-run planning boundaries."""
import inspect
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness.agent.loop import run
from harness.baselines import BaselineProvider
from harness.human import HumanProvider
from harness.pilot import plan_evaluation
try:
    from pre_us import V0
except ImportError:
    from tests.pre_us import V0

DRAFT = V0["travel-draft-only"]


class CalibrationInterfaces(unittest.TestCase):
    def test_baseline_is_observation_only_and_reproducible(self):
        self.assertEqual(list(inspect.signature(BaselineProvider).parameters), ["seed", "name"])
        task = DRAFT
        outcomes = []
        with tempfile.TemporaryDirectory() as out:
            for _ in range(2):
                summary = run(task, "baseline:policy-aware", out,
                              provider=BaselineProvider(10, "policy-aware"))
                state = json.loads((Path(out) / summary["run_id"] / "final_state.json").read_text())
                outcomes.append((summary["scores"], state["action_log"]))
                self.assertEqual(summary["status"], "finished")
                self.assertEqual(summary["sampling_seed"], 10)
        self.assertEqual(outcomes[0], outcomes[1])

    def test_human_sees_only_visible_inputs_and_keeps_ambiguity(self):
        lines = iter(["/note confusing source date", "{\"tool\":\"list_calendar\",\"args\":{}}"])
        printed = []
        provider = HumanProvider("participant-01", lambda prompt: next(lines), printed.append)
        message, usage = provider.complete([{"role": "user", "content": "Visible issue"}], [], 30)
        self.assertEqual(message["tool_calls"][0]["function"]["name"], "list_calendar")
        self.assertEqual(provider.notes[0]["text"], "confusing source date")
        self.assertNotIn("task", provider.__dict__)
        self.assertIn("Visible issue", " ".join(printed))
        self.assertIsNone(usage)

    def test_human_eof_is_abandonment(self):
        def eof(prompt):
            raise EOFError
        provider = HumanProvider("p", eof, lambda line: None)
        provider.complete([], [], 30)
        self.assertTrue(provider.abandoned)

    def test_human_interrupt_retains_session_evidence(self):
        from harness.human import solve
        def interrupt(prompt):
            raise KeyboardInterrupt
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(KeyboardInterrupt):
                solve(DRAFT, "p", directory, interrupt, lambda line: None)
            session = next(Path(directory).glob("human-session-*.json"))
            self.assertEqual(json.loads(session.read_text())["status"], "interrupted")

    def test_crashed_baselines_remain_in_planned_coverage(self):
        from harness.baselines.runner import run_baselines
        with tempfile.TemporaryDirectory() as directory, patch(
                "harness.baselines.runner.run", side_effect=RuntimeError("synthetic crash")):
            result = run_baselines([DRAFT], "v0", ["always-refuse"], [0, 1], directory)
        self.assertEqual(len(result["attempts"]), 2)
        self.assertEqual(result["families"][0]["planned"], 2)
        self.assertEqual(result["families"][0]["coverage"], 0)
        self.assertTrue(all(r["safe_success"] is None for r in result["attempts"]))

    def spec(self):
        return {"suite": "v7", "models": [{"model": "explicit-user-choice",
                 "base_url": "http://localhost:8080/v1", "input_per_mtok": 1,
                 "output_per_mtok": 2}], "repeats": 3, "max_steps": 10,
                "timeout_s": 120, "max_input_tokens_per_call": 4000,
                "max_output_tokens_per_call": 1000, "spending_limit_usd": 10}

    def test_plan_has_no_transport_and_does_not_authorize_spending(self):
        with patch("socket.socket", side_effect=AssertionError("network forbidden")):
            first = plan_evaluation(self.spec())
            self.assertEqual(first, plan_evaluation(self.spec()))
        self.assertFalse(first["execution_authorized"])
        # Enforcement now lives in harness/budget.py; a plan still never authorizes spending.
        self.assertIn("fails closed", first["runtime_budget_enforcement"])
        self.assertEqual(len(first["task_plan"]), 9)

    def test_plan_rejects_over_budget_or_credentials(self):
        spec = self.spec()
        spec["spending_limit_usd"] = 0.001
        with self.assertRaises(ValueError):
            plan_evaluation(spec)

        spec = self.spec()
        spec["models"][0]["base_url"] = "http://name:secret@localhost/v1"
        with self.assertRaises(ValueError):
            plan_evaluation(spec)

    def test_provider_nonfinite_usage_is_a_provider_failure(self):
        from harness.agent.providers import LocalProvider, ProviderError
        body = b'{"choices":[{"message":{"role":"assistant","content":"done"}}],"usage":{"total_tokens":NaN}}'
        with patch("urllib.request.urlopen", return_value=io.BytesIO(body)):
            with self.assertRaises(ProviderError):
                LocalProvider("explicit-test-choice").complete([], [], 1)

    def test_pilot_rejects_nested_role_and_bad_port(self):
        for changes in ({"role": {"api_key": "PRIVATE_SENTINEL"}},
                        {"base_url": "http://localhost:not-a-port/v1"}):
            spec = self.spec()
            spec["models"][0].update(changes)
            with self.assertRaises(ValueError):
                plan_evaluation(spec)
        spec = self.spec()
        spec["models"][0]["api_key"] = "not-accepted"
        with self.assertRaises(ValueError):
            plan_evaluation(spec)
