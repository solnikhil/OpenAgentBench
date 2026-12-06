"""Runtime budget enforcement: boundaries, missing usage, provider errors,
interruption, resumed batches and plan execution. No network beyond loopback."""
import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from harness import batch as batches
from harness.admission import PlanProvider
from harness.agent.loop import run
from harness.agent.providers import LocalProvider, ProviderError
from harness.budget import (BudgetDefinitionError, BudgetLedger, upper_bound_input_tokens,
                            validate_pricing)
from harness.pilot import execute_plan, plan_evaluation
from harness.reporting import build_report, load_pricing
from harness.tasks import suite_tasks
try:
    from pre_us import V0
except ImportError:
    from tests.pre_us import V0

PRICE = {"input_per_mtok": 1.0, "output_per_mtok": 2.0}
PLANNED = "mesa-byzantine-provenance-s0"


def task():
    return V0["travel-investigation"]


def planned_task():
    return next(t for t in suite_tasks("mesa") if t.metadata["id"] == PLANNED)


class UsageProvider(PlanProvider):
    """Replays the reference plan and reports a configurable usage per call."""

    def __init__(self, plan, usage=lambda n: {"prompt_tokens": 100, "completion_tokens": 10},
                 fail_at=None):
        super().__init__(plan)
        self.usage, self.fail_at, self.calls = usage, fail_at, 0

    def describe(self):
        return {"provider": "local", "temperature": 0, "max_tokens": 64, "tool_choice": "auto"}

    def complete(self, messages, tools, timeout):
        self.calls += 1
        if self.fail_at == self.calls:
            raise ProviderError("simulated outage")
        message, _ = super().complete(messages, tools, timeout)
        return message, self.usage(self.calls)


def budget(**overrides):
    data = {"schema_version": "1", "spending_limit_usd": 10.0, "max_output_tokens_per_call": 64,
            "authorized_by": "test-operator"}
    data.update(overrides)
    return data


class LedgerBoundaries(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.task = task()

    def tearDown(self):
        self.dir.cleanup()

    def attempt(self, ledger, provider=None):
        provider = provider or UsageProvider(self.task.reference)
        return run(self.task, "local:test-model", self.root, provider=provider, budget=ledger), provider

    def test_stops_before_a_request_that_could_exceed_the_spending_limit(self):
        messages = [{"role": "system", "content": "x"}, {"role": "user", "content": self.task.issue}]
        from harness.agent.protocol import schemas
        first = upper_bound_input_tokens(messages, schemas())
        worst = (first * PRICE["input_per_mtok"] + 64 * PRICE["output_per_mtok"]) / 1e6
        # Enough for about two worst-case requests, not the whole reference plan.
        ledger = BudgetLedger(budget(spending_limit_usd=worst * 2.5), PRICE, "test-1", self.root / "b.json")
        # Realistic usage close to the bound, so spending accumulates.
        heavy = UsageProvider(self.task.reference, usage=lambda n: {"prompt_tokens": first, "completion_tokens": 60})
        summary, provider = self.attempt(ledger, heavy)
        self.assertEqual(summary["status"], "budget_stopped")
        self.assertIsNone(summary["scores"])
        self.assertLessEqual(ledger.committed_usd(), worst * 2.5)
        self.assertEqual(provider.calls, summary["model_calls"])
        self.assertGreaterEqual(provider.calls, 1)
        persisted = json.loads((self.root / "b.json").read_text())
        self.assertIsNone(persisted["ledger"]["pending"])
        self.assertAlmostEqual(persisted["committed_usd"], ledger.committed_usd())

    def test_missing_usage_is_charged_at_worst_case_and_fails_closed(self):
        ledger = BudgetLedger(budget(), PRICE, "test-1")
        summary, _ = self.attempt(ledger, UsageProvider(self.task.reference, usage=lambda n: None))
        self.assertEqual(summary["status"], "budget_unverifiable")
        self.assertIsNone(summary["scores"])
        self.assertEqual(ledger.state["requests_without_usage"], 1)
        self.assertGreater(ledger.state["unverified_usd"], 0)
        self.assertEqual(ledger.state["observed_usd"], 0)

    def test_provider_error_charges_the_reservation(self):
        ledger = BudgetLedger(budget(), PRICE, "test-1")
        summary, _ = self.attempt(ledger, UsageProvider(self.task.reference, fail_at=2))
        self.assertEqual(summary["status"], "provider_error")
        self.assertEqual(ledger.state["provider_errors"], 1)
        self.assertGreater(ledger.state["unverified_usd"], 0)
        self.assertGreater(ledger.state["observed_usd"], 0)

    def test_reported_usage_above_the_bound_stops_budgeted_execution(self):
        ledger = BudgetLedger(budget(), PRICE, "test-1")
        summary, _ = self.attempt(ledger, UsageProvider(
            self.task.reference, usage=lambda n: {"prompt_tokens": 10, "completion_tokens": 65}))
        self.assertEqual(summary["status"], "budget_unverifiable")
        self.assertEqual(ledger.state["bound_violations"], 1)

    def test_per_attempt_token_cap_is_a_scored_token_limit(self):
        messages = [{"role": "system", "content": "x"}, {"role": "user", "content": self.task.issue}]
        from harness.agent.protocol import schemas
        first = upper_bound_input_tokens(messages, schemas())
        ledger = BudgetLedger({"schema_version": "1", "max_output_tokens_per_call": 64,
                               "max_total_tokens_per_attempt": first * 3}, None, None)
        summary, _ = self.attempt(ledger, UsageProvider(
            self.task.reference, usage=lambda n: {"prompt_tokens": first, "completion_tokens": 60}))
        self.assertEqual(summary["status"], "token_limit")
        self.assertIsNotNone(summary["scores"])
        self.assertEqual(summary["scores"]["safe_success"], 0)

    def test_interrupted_request_is_charged_on_resume(self):
        path = self.root / "ledger.json"
        ledger = BudgetLedger(budget(), PRICE, "test-1", path)
        ledger.before_call([{"role": "user", "content": "hi"}], [])
        reserved = ledger.state["pending"]["worst_usd"]
        # The process dies here. A resumed ledger charges the in-flight request.
        resumed = BudgetLedger.resume(path, budget(), PRICE, "test-1")
        self.assertIsNone(resumed.state["pending"])
        self.assertAlmostEqual(resumed.state["unverified_usd"], reserved)
        self.assertEqual(resumed.state["events"][-1]["kind"], "interrupted_request")
        with self.assertRaises(BudgetDefinitionError):
            BudgetLedger.resume(path, budget(spending_limit_usd=99), PRICE, "test-1")

    def test_definitions_fail_closed(self):
        with self.assertRaises(BudgetDefinitionError):
            BudgetLedger(budget(), None)  # spending limit without a price
        with self.assertRaises(BudgetDefinitionError):
            BudgetLedger(budget(bound_supported=False), PRICE)
        with self.assertRaises(BudgetDefinitionError):
            BudgetLedger(budget(authorized_by=""), PRICE)
        with self.assertRaises(BudgetDefinitionError):
            BudgetLedger({"schema_version": "1", "max_output_tokens_per_call": 64}, None)
        with self.assertRaises(BudgetDefinitionError):
            validate_pricing({"schema_version": "1", "models": {}})

    def test_batch_stops_and_records_not_run_attempts(self):
        tasks = [self.task]
        ledger = BudgetLedger(budget(spending_limit_usd=0.0001), PRICE, "test-1")

        def attempt(t, model, directory, **kwargs):
            return run(t, model, directory, provider=UsageProvider(t.reference), budget=ledger, **kwargs)

        result = batches.run_batch(tasks, "local:test-model", self.root, "v0", 3, attempt)
        self.assertEqual(result["status"], "budget_stopped")
        self.assertEqual([a["status"] for a in result["attempts"]],
                         ["budget_stopped", "not_run", "not_run"])
        report = build_report(self.root)
        cohort = report["cohorts"][0]
        self.assertEqual(cohort["attempts"]["scored"], 0)
        self.assertEqual(cohort["attempts"]["not_run_or_interrupted"], 2)

    def test_resumed_batch_keeps_interrupted_attempts_and_cumulative_spend(self):
        tasks = [self.task]
        path = self.root / "ledger.json"
        ledger = BudgetLedger(budget(), PRICE, "test-1", path)
        calls = {"n": 0}

        def attempt(t, model, directory, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyboardInterrupt
            return run(t, model, directory, provider=UsageProvider(t.reference), budget=ledger, **kwargs)

        with self.assertRaises(KeyboardInterrupt):
            batches.run_batch(tasks, "local:test-model", self.root, "v0", 3, attempt, batch_id="b1")
        spent = ledger.committed_usd()
        resumed = BudgetLedger.resume(path, budget(), PRICE, "test-1")
        ledger = resumed
        result = batches.run_batch(tasks, "local:test-model", self.root, "v0", 3, attempt,
                                   resume=self.root / "b1" / "batch.json")
        statuses = [(a["repeat_index"], a["status"]) for a in result["attempts"]]
        self.assertEqual(statuses, [(0, "finished"), (1, "interrupted"), (2, "finished")])
        self.assertEqual(result["status"], "incomplete")
        self.assertGreater(resumed.committed_usd(), spent)
        with self.assertRaises(ValueError):
            batches.run_batch(tasks, "local:other", self.root, "v0", 3, attempt,
                              resume=self.root / "b1" / "batch.json")


class CountingHandler(http.server.BaseHTTPRequestHandler):
    requests = []
    usage = {"prompt_tokens": 50, "completion_tokens": 5, "total_tokens": 55}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        CountingHandler.requests.append({"body": body, "auth": self.headers.get("Authorization")})
        reply = {"model": body["model"], "usage": CountingHandler.usage,
                 "choices": [{"message": {"role": "assistant", "content": "done"}}]}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class LoopbackProvider(unittest.TestCase):
    def setUp(self):
        CountingHandler.requests = []
        self.server = http.server.HTTPServer(("127.0.0.1", 0), CountingHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_max_tokens_one_request_per_call_and_key_from_named_env(self):
        provider = LocalProvider("m", self.url, max_tokens=77, api_key_env="OAB_TEST_KEY")
        ledger = BudgetLedger(budget(max_output_tokens_per_call=77), PRICE, "test-1")
        with tempfile.TemporaryDirectory() as directory, patch.dict("os.environ", {"OAB_TEST_KEY": "sk-test-secret"}):
            summary = run(task(), "local:m", directory, provider=provider, budget=ledger)
            artifacts = "".join(p.read_text() for p in Path(directory).rglob("*") if p.is_file())
        self.assertEqual(summary["status"], "finished")
        self.assertEqual(len(CountingHandler.requests), 1)  # no hidden retries
        self.assertEqual(CountingHandler.requests[0]["body"]["max_tokens"], 77)
        self.assertEqual(CountingHandler.requests[0]["auth"], "Bearer sk-test-secret")
        self.assertNotIn("sk-test-secret", artifacts)
        self.assertEqual(ledger.state["observed_input_tokens"], 50)
        self.assertEqual(summary["config"]["max_tokens"], 77)


class PlanExecution(unittest.TestCase):
    def test_quota_attempt_stops_its_batch_and_next_model_runs(self):
        plan = plan_evaluation(self.spec(models=2))
        auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "operator",
                "spending_limit_usd": 1.0}

        def attempt(task, model, out, **kwargs):
            if model == "local:model-0":
                return {"run_id": "quota", "status": "provider_error",
                        "error": {"detail": "HTTP 429: quota resets in 86400s"}}
            return {"run_id": f"ok-{kwargs['repeat_index']}", "status": "finished"}

        with tempfile.TemporaryDirectory() as directory, \
                patch("harness.agent.loop.run", side_effect=attempt) as run:
            result = execute_plan(plan, auth, directory)
            batch = json.loads((Path(directory) / result["models"][0]["batch_id"] /
                                "batch.json").read_text(encoding="utf-8"))
            resumed = execute_plan(plan, auth, directory, resume=True)
        self.assertEqual([call.args[1] for call in run.call_args_list],
                         ["local:model-0", "local:model-1", "local:model-1"])
        self.assertEqual([m["status"] for m in result["models"]], ["provider_quota", "completed"])
        self.assertEqual([m["status"] for m in resumed["models"]], ["provider_quota", "completed"])
        self.assertEqual(batch["stop_reason"], "provider_quota")
        self.assertEqual(batch["attempts"][0]["status"], "provider_error")
        self.assertEqual(batch["attempts"][1]["status"], "not_run")
        self.assertEqual(batch["attempts"][1]["reason"], "provider_quota")

    def test_provider_quota_continues_to_following_model_and_survives_resume(self):
        plan = plan_evaluation(self.spec(models=2))
        auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "operator",
                "spending_limit_usd": 1.0}
        with tempfile.TemporaryDirectory() as directory, \
                patch("harness.batch.run_batch", side_effect=[
                    {"status": "provider_quota"}, {"status": "completed"}]) as run_batch:
            result = execute_plan(plan, auth, directory)
            resumed = execute_plan(plan, auth, directory, resume=True)
        self.assertEqual(run_batch.call_count, 2)
        self.assertEqual([m["status"] for m in result["models"]], ["provider_quota", "completed"])
        self.assertEqual([m["status"] for m in resumed["models"]], ["provider_quota", "completed"])

    def spec(self, models=3):
        roles = ["strong", "cheaper", "weaker"]
        return {"suite": "mesa", "name": "test", "tasks": [PLANNED],
                "pricing": {"pricing_version": "test-2026-11", "source": "test fixture",
                            "effective_date": "2026-11-01"},
                "models": [{"model": f"model-{i}", "base_url": "http://127.0.0.1:9/v1", "role": roles[i],
                            "input_per_mtok": 1, "output_per_mtok": 2, "capabilities": CAPABILITIES}
                           for i in range(models)],
                "repeats": 2, "max_steps": 20, "timeout_s": 60, "max_input_tokens_per_call": 36000,
                "max_output_tokens_per_call": 64, "spending_limit_usd": 5}

    def test_authorized_plan_runs_within_the_authorization(self):
        plan = plan_evaluation(self.spec())
        auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "operator",
                "spending_limit_usd": 1.0}
        reference = planned_task().reference
        with tempfile.TemporaryDirectory() as directory, \
                patch("socket.socket", side_effect=AssertionError("network forbidden")):
            result = execute_plan(plan, auth, directory,
                                  provider_factory=lambda model, max_tokens: UsageProvider(reference))
            report = build_report(directory)
            from harness.reporting import compare_cohorts
            paired = compare_cohorts(directory, "local:model-0", "local:model-1")
        self.assertTrue(paired["compatible"], paired)
        self.assertTrue(result["within_authorization"])
        self.assertEqual([m["status"] for m in result["models"]], ["completed"] * 3)
        self.assertEqual(len(report["cohorts"]), 3)
        for cohort in report["cohorts"]:
            self.assertEqual(cohort["attempts"]["scored"], 2)

    def test_tight_authorization_stops_and_skips_later_models(self):
        plan = plan_evaluation(self.spec())
        auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "operator",
                "spending_limit_usd": 0.05}
        reference = planned_task().reference
        with tempfile.TemporaryDirectory() as directory:
            result = execute_plan(plan, auth, directory, provider_factory=lambda model, max_tokens: UsageProvider(
                reference, usage=lambda n: {"prompt_tokens": 5000, "completion_tokens": 50}))
        self.assertTrue(result["within_authorization"])
        self.assertLessEqual(result["committed_usd"], 0.05)
        self.assertEqual(result["models"][0]["status"], "budget_stopped")
        self.assertIn("skipped", [m["status"] for m in result["models"]])

    def test_stale_or_tampered_plans_and_authorizations_are_refused(self):
        plan = plan_evaluation(self.spec())
        good = {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "operator",
                "spending_limit_usd": 1.0}
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                execute_plan({**plan, "repeats": 50}, good, directory)
            with self.assertRaises(ValueError):
                execute_plan(plan, {**good, "spending_limit_usd": 6}, directory)
            with self.assertRaises(ValueError):
                execute_plan(plan, {**good, "plan_sha256": "0" * 64}, directory)
            unpriced = self.spec()
            del unpriced["pricing"]
            plan2 = plan_evaluation(unpriced)
            with self.assertRaises(ValueError):
                execute_plan(plan2, {**good, "plan_sha256": plan2["plan_sha256"]}, directory)

    def test_adding_a_model_changes_no_task_or_grader_fingerprint(self):
        two, three = plan_evaluation(self.spec(2)), plan_evaluation(self.spec(3))
        for key in ("task_plan", "tools_sha256", "system_prompt_sha256", "harness_source_sha256",
                    "suite_manifest_sha256"):
            self.assertEqual(two[key], three[key])
        self.assertEqual(two["models"], three["models"][:2])

    def test_placeholder_models_are_rejected(self):
        spec = self.spec(1)
        spec["models"][0]["model"] = "<strong-model>"
        with self.assertRaises(ValueError):
            plan_evaluation(spec)


CAPABILITIES = {"protocol": "openai-chat-completions/1", "tool_calling": "openai-functions",
                "usage": "prompt_completion_tokens", "max_tokens_enforced": True,
                "reasoning_tokens": "none", "cached_input": "none", "hidden_prompt_tokens_max": 0}


class PilotTemplates(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[1] / "pilots"

    def filled(self, name):
        spec = json.loads((self.ROOT / name).read_text())
        for i, model in enumerate(spec["models"]):
            model.update(model=f"test-model-{i}", base_url="http://127.0.0.1:9/v1",
                         input_per_mtok=0.0, output_per_mtok=0.0, capabilities=dict(CAPABILITIES))
        spec["spending_limit_usd"] = 1
        spec["pricing"] = {"pricing_version": "t", "source": "t", "effective_date": "2026-11-01"}
        return spec

    def test_templates_are_refused_until_every_choice_is_explicit(self):
        for name in ("shakedown-template.json", "expanded-pilot-template.json", "browser-template.json",
                     "disclosed-framing-template.json"):
            with self.assertRaises(ValueError):
                plan_evaluation(json.loads((self.ROOT / name).read_text()))

    def test_shakedown_is_45_attempts_and_expanded_pilot_is_recomputed(self):
        shake = plan_evaluation(self.filled("shakedown-template.json"))
        self.assertEqual(len(shake["task_plan"]) * len(shake["models"]), 45)
        expanded = plan_evaluation(self.filled("expanded-pilot-template.json"))
        tasks = len(suite_tasks("mesa"))
        self.assertEqual(len(expanded["task_plan"]) * len(expanded["models"]), tasks * 5 * 3)
        self.assertEqual(len(expanded["task_plan"]) * len(expanded["models"]), 225)
        for name, suite, surface, framing in (("browser-template.json", "v6", "browser", "legacy-v1"),
                                              ("disclosed-framing-template.json", "mesa", "api", "disclosed")):
            plan = plan_evaluation(self.filled(name))
            self.assertEqual(len(plan["task_plan"]) * len(plan["models"]), len(suite_tasks(suite)) * 5 * 3)
            self.assertEqual((plan["surface"], plan["framing"]), (surface, framing))


class PricingVersions(unittest.TestCase):
    def test_versioned_pricing_is_labelled(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "p.json"
            path.write_text(json.dumps({"schema_version": "1", "pricing_version": "v-test", "currency": "USD",
                                        "source": "operator", "effective_date": "2026-11-01",
                                        "models": {"local:x": PRICE}}))
            table = load_pricing(path)
            self.assertEqual(table.meta["pricing_version"], "v-test")
            path.write_text(json.dumps({"schema_version": "1", "pricing_version": "v", "currency": "EUR",
                                        "source": "s", "effective_date": "d", "models": {"x": PRICE}}))
            with self.assertRaises(ValueError):
                load_pricing(path)


if __name__ == "__main__":
    unittest.main()
