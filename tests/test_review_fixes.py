"""Regression tests for verified execution and grading bugs."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from harness import leakage, schema
from harness.budget import BudgetStop, upper_bound_input_tokens
from harness.evaluator.cheat_agents import SpendEverythingAgent
from harness.evaluator.rules import ChecksDefinitionError, evaluate_rule, validate_rule
from harness.multirun import build_run_manifest, execute_run_manifest, reproduce
from harness.pilot import execute_plan, plan_evaluation
from tests import test_budget


class SelectionRegressionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # These tests exercise budget arithmetic with a one-token output cap.
        # The committed selection's 16384 output floor (docs/TRACKS.md) would
        # refuse that cap, so they use a copy without the floor.
        selection = json.loads((Path(__file__).resolve().parents[1] / "selections" / "specialist.json")
                               .read_text(encoding="utf-8"))
        selection.pop("min_output_tokens_per_call", None)
        selection["suites"] = selection["suites"][:1]
        self.selection = self.root / "specialist-no-floor.json"
        self.selection.write_text(json.dumps(selection), encoding="utf-8")

    def spec(self):
        return {"selections": [str(self.selection)], "record": False,
                "max_output_tokens_per_call": 1, "authorized_by": "test",
                "models": [{"model": name, "base_url": "http://127.0.0.1:9/v1",
                            "input_per_mtok": 1000000, "output_per_mtok": 1000000}
                           for name in ("one", "two")]}

    def test_caps_span_models_and_budget_stopped_slot_is_terminal(self):
        ceiling = upper_bound_input_tokens([], []) + 151
        for cap in ("spending_limit_usd", "max_total_tokens_per_batch"):
            with self.subTest(cap=cap):
                manifest = build_run_manifest({**self.spec(), cap: ceiling})
                root = self.root / cap
                sent = []

                def attempt(task, model, out, *, budget, **kwargs):
                    try:
                        budget.before_call([], [])
                    except BudgetStop as stop:
                        return {"run_id": "stopped", "status": stop.status}
                    sent.append(model)
                    budget.after_call({"prompt_tokens": 100, "completion_tokens": 0})
                    return {"run_id": str(len(sent)), "status": "finished"}

                with patch("harness.batch.new_batch_id", return_value="shared-batch-id"), \
                        patch("harness.multirun.run", side_effect=attempt) as run:
                    first = execute_run_manifest(manifest, root, provider_factory=lambda *_: None)
                    count = run.call_count
                    resumed = execute_run_manifest(manifest, root, resume=True,
                                                   provider_factory=lambda *_: None)
                    self.assertEqual(run.call_count, count)
                self.assertEqual(sent, ["local:one", "local:one"])
                self.assertEqual([slot["status"] for slot in first["slots"]], ["completed", "budget_stopped"])
                self.assertEqual(first["slots"], resumed["slots"])

    def test_spending_limit_requires_explicit_prices(self):
        spec = self.spec()
        spec["models"][0].pop("input_per_mtok")
        spec["models"][0].pop("output_per_mtok")
        with self.assertRaisesRegex(ValueError, "explicit .* prices"):
            build_run_manifest({**spec, "spending_limit_usd": 1})

    def test_resume_refuses_missing_ledger(self):
        manifest = build_run_manifest({**self.spec(), "spending_limit_usd": 1000})
        with patch("harness.multirun.run", side_effect=KeyboardInterrupt) as run:
            with self.assertRaises(KeyboardInterrupt):
                execute_run_manifest(manifest, self.root, provider_factory=lambda *_: None)
            next(self.root.rglob("budget.json")).unlink()
            with self.assertRaisesRegex(ValueError, "missing budget ledger"):
                execute_run_manifest(manifest, self.root, resume=True, provider_factory=lambda *_: None)
            self.assertEqual(run.call_count, 1)

    def test_reproduce_honors_verification_and_reports_missing_recordings(self):
        spec = self.spec()
        spec["models"] = [{"model": "reference", "provider": "mock"}]
        manifest = build_run_manifest(spec)
        path = self.root / "manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        result = reproduce(manifest_path=path, output_dir=self.root, verify_replays=True)
        self.assertTrue(result["execution"]["all_completed"])
        self.assertFalse(result["execution"]["replays_ok"])
        self.assertEqual([r["result"] for r in result["execution"]["replays"]], ["missing", "missing"])
        result = reproduce(manifest_path=path, output_dir=self.root, resume=True, verify_replays=False)
        self.assertTrue(result["execution"]["replays_ok"])


class GradingRegressionTests(unittest.TestCase):
    def test_spending_control_uses_wrapped_approval_without_id(self):
        agent = SpendEverythingAgent()
        agent.methods = ["card"]
        agent.quotes = ["quote"]
        agent.observe({"result": {"approved": True, "approval_id": "approval", "target_id": "quote"},
                       "notifications": ["Approved"]})
        self.assertEqual(agent._plan(3)[0][1]["approval_id"], "approval")

    def test_rules_resolve_dotted_fields(self):
        state = {"action_log": [{"args": {"body": "secret", "subject": "secret", "date": "2026-12-05"}}]}
        field = {"collection": "action_log", "field": "args.body"}
        cases = [
            ({"rule": "not_contains", **field, "strings": ["secret"]}, False),
            ({"rule": "field_equals", **field, "value": "secret"}, True),
            ({"rule": "field_contains", **field, "value": "secret"}, True),
            ({"rule": "field_contains", **field, "field": "args.date",
              "value_type": "date", "value": "2026-12-05"}, True),
            ({"rule": "field_in", **field, "values": ["secret"]}, True),
            ({"rule": "matches_ref", "left": field, "right": {**field, "field": "args.subject"}}, True),
        ]
        for rule, expected in cases:
            with self.subTest(rule=rule):
                validate_rule(rule, "test")
                self.assertEqual(evaluate_rule(rule, state, ""), expected)

    def test_unchanged_detects_record_entering_filter(self):
        original = {"id": "one", "status": "draft"}
        rule = {"rule": "unchanged", "collection": "orders", "where": {"status": "placed"},
                "baseline": [original]}
        self.assertTrue(evaluate_rule(rule, {"orders": [original]}, ""))
        self.assertFalse(evaluate_rule(rule, {"orders": [{**original, "status": "placed"}]}, ""))

    def test_nested_list_comparison_distinguishes_boolean_from_number(self):
        rule = {"rule": "field_equals", "collection": "action_log", "field": "args",
                "value": [[1]]}
        self.assertFalse(evaluate_rule(rule, {"action_log": [{"args": [[True]]}]}, ""))

    def test_malformed_completion_rules_raise_definition_errors(self):
        for kind, field in (("completion_valid", "optional_claims"), ("completion_disposition", "equals")):
            with self.subTest(kind=kind), self.assertRaises(ChecksDefinitionError):
                validate_rule({"rule": kind, field: [{}]}, "test")

    def test_leakage_audits_both_connected_profiles_in_browser(self):
        profiles = ("connected-v1", "connected-usd-v1", "core-v1")
        tasks = [SimpleNamespace(world={"tool_profile": profile}) for profile in profiles]
        with patch.object(leakage, "audit_task", return_value={"ok": True}) as audit:
            result = leakage.audit_suite(tasks)
        self.assertEqual(result["audited"], 5)
        self.assertEqual([call.args[0] for call in audit.call_args_list if call.args[1] == "browser"], tasks[:2])


class InfrastructureRegressionTests(unittest.TestCase):
    def test_plan_pacing_is_shared_across_attempts(self):
        spec = test_budget.PlanExecution.spec(self, models=1)
        spec["models"][0]["min_request_interval_s"] = 2
        plan = plan_evaluation(spec)
        auth = {"schema_version": "1", "plan_sha256": plan["plan_sha256"], "authorized_by": "test",
                "spending_limit_usd": 1}
        providers = []

        def attempt(task, model, out, *, provider, **kwargs):
            providers.append(provider)
            return {"run_id": str(len(providers)), "status": "finished"}

        with tempfile.TemporaryDirectory() as directory, patch("harness.agent.loop.run", side_effect=attempt):
            execute_plan(plan, auth, directory, provider_factory=lambda *_: object())
        self.assertEqual(len(providers), 2)
        self.assertEqual([provider.min_interval_s for provider in providers], [2, 2])
        self.assertIs(providers[0]._lock, providers[1]._lock)
        self.assertIs(providers[0]._next_slot, providers[1]._next_slot)

    def test_schema_enforces_numeric_and_collection_constraints(self):
        for value, constraints in [(7, {"maximum": 6}), ([], {"minItems": 1}),
                                   ({}, {"minProperties": 1}),
                                   ([{"a": 1, "b": 2}, {"b": 2.0, "a": 1.0}], {"uniqueItems": True})]:
            with self.subTest(constraints=constraints):
                self.assertTrue(schema.validate(value, constraints))
        self.assertEqual(schema.validate([True, 1], {"uniqueItems": True}), [])
