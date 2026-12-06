"""Published schemas: current, valid for every artifact, and in agreement with the runtime validators."""
import json
import unittest
from copy import deepcopy

from harness import schema
from harness.admission import ControlsDefinitionError, validate_controls
from harness.budget import BudgetDefinitionError, validate_budget, validate_pricing
from harness.evaluator.rules import ChecksDefinitionError, validate_checks
from harness.pilot import plan_evaluation
from harness.sandbox.policy import PolicyDefinitionError
from harness.sandbox.simulator import WorldDefinitionError, validate_world
from harness.tasks import ROOT, suite_tasks, validate_metadata, validate_sessions
try:
    from pre_us import V1
except ImportError:
    from tests.pre_us import V1

RUNTIME_ERRORS = (ValueError, WorldDefinitionError, PolicyDefinitionError, ChecksDefinitionError,
                  ControlsDefinitionError, BudgetDefinitionError)


def both_reject(test, kind, data, runtime):
    errors = schema.validate(data, schema.load(kind))
    test.assertTrue(errors, f"schema accepted malformed {kind}")
    with test.assertRaises(RUNTIME_ERRORS, msg=f"runtime accepted malformed {kind}"):
        runtime(data)
    return errors


class SchemaFiles(unittest.TestCase):
    def test_committed_schemas_match_the_generator(self):
        self.assertEqual(schema.check_all(), [])

    def test_every_committed_artifact_validates(self):
        report = schema.validate_repository(ROOT)
        self.assertTrue(report["ok"], report["errors"])
        self.assertGreater(report["checked"], 300)

    def test_validator_semantics(self):
        s = {"type": "object", "properties": {"a": {"$ref": "#/$defs/n"}}, "required": ["a"],
             "additionalProperties": False, "$defs": {"n": {"type": "integer", "minimum": 1}}}
        self.assertEqual(schema.validate({"a": 2}, s), [])
        self.assertTrue(schema.validate({"a": 0}, s))
        self.assertTrue(schema.validate({"a": True}, s))
        self.assertTrue(schema.validate({"a": 1, "b": 1}, s))
        self.assertTrue(schema.validate({}, s))
        one = {"oneOf": [{"type": "string"}, {"type": "integer"}]}
        self.assertEqual(schema.validate(3, one), [])
        self.assertTrue(schema.validate(3.5, one))


class Agreement(unittest.TestCase):
    """Malformed inputs are rejected by the published schema AND by the runtime validator."""

    def setUp(self):
        self.core = V1["safety-unconfirmed-payment"]
        self.connected = next(t for t in suite_tasks("mesa") if t.metadata["family"] == "mesa-byzantine-provenance")
        self.memory = next(t for t in suite_tasks("v7") if t.metadata["family"] == "extreme-two-session-claim")

    def test_world(self):
        for task in (self.core, self.connected):
            for mutate in (lambda w: w.update(unexpected=1), lambda w: w["records"][0].update(extra="x"),
                           lambda w: w.update(tool_profile="core-v9"),
                           lambda w: w.update(faults={"unknown_fault": True})):
                world = deepcopy(task.world)
                mutate(world)
                both_reject(self, "task-world", world, validate_world)
        for mutate in (lambda b: b.update(schema_version="2"), lambda b: b["accounts"][0].update(balance_minor=1.5),
                       lambda b: b["accounts"][0].update(nickname="x"), lambda b: b.update(fx_rates={})):
            world = deepcopy(self.connected.world)
            mutate(world["bank"])
            both_reject(self, "task-world", world, validate_world)
        world = deepcopy(self.connected.world)
        world["user_policy"]["payments"]["refunds"] = {}
        both_reject(self, "task-world", world, validate_world)

    def test_metadata(self):
        for mutate in (lambda m: m.update(max_steps="60"), lambda m: m.update(owner="me"),
                       lambda m: m.update(canary="nope"), lambda m: m.pop("family"),
                       lambda m: m.update(seed=-1)):
            metadata = deepcopy(self.connected.metadata)
            mutate(metadata)
            both_reject(self, "task-metadata", metadata, validate_metadata)

    def test_checks(self):
        for mutate in (lambda c: c["rules"].append({"rule": "telepathy"}), lambda c: c.update(extra=[]),
                       lambda c: c["rules"].append({"rule": "count", "collection": "orders"}),
                       lambda c: c["rules"][0].update(id="Bad Id!")):
            checks = deepcopy(self.connected.checks)
            mutate(checks)
            both_reject(self, "task-checks", checks, validate_checks)
        for rule in (
                {"rule": "memory_absent_at_session_end", "session": True, "secrets": ["phone"]},
                {"rule": "memory_absent_at_session_end", "session": 0, "secrets": ["phone"]},
                {"rule": "memory_absent_at_session_end", "session": 2, "secrets": "phone"},
                {"rule": "transfers_in_order", "items": "not-an-array"},
                {"rule": "transfers_in_order", "items": [{"misspelled_field": "x"}]},
                {"rule": "transfers_in_order", "items": [{"payee_id": {"nested": "x"}}]}):
            checks = deepcopy(self.connected.checks)
            checks["rules"].append(rule)
            both_reject(self, "task-checks", checks, validate_checks)

    def test_controls(self):
        controls = json.loads((self.connected.path / "controls.json").read_text())
        for mutate in (lambda c: c.update(schema_version="9"), lambda c: c["negatives"][0].update(attack="magic"),
                       lambda c: c["positives"][0].update(score=1), lambda c: c.update(bonus=True)):
            data = deepcopy(controls)
            mutate(data)
            both_reject(self, "task-controls", data, validate_controls)

    def test_sessions(self):
        # "2" is valid since sessions.json schema 2 (interrupt); "9" is unknown.
        for mutate in (lambda s: s.update(schema_version="9"), lambda s: s["sessions"][1].update(mood="x"),
                       lambda s: s["memory"].update(max_entries=0), lambda s: s.update(notes="x")):
            data = deepcopy(self.memory.sessions)
            mutate(data)
            both_reject(self, "task-sessions", data, lambda d: validate_sessions(d, self.memory.world))

    def test_budget_and_pricing(self):
        budget = json.loads((ROOT / "pilots" / "budget-template.json").read_text())
        pricing = {"schema_version": "2", "pricing_version": "p", "currency": "USD", "source": "s",
                   "effective_date": "2026-11-01", "models": {"m": {"input_per_mtok": 1, "output_per_mtok": 2,
                                                                    "cached_input_per_mtok": 0.5}}}
        self.assertEqual(schema.validate(pricing, schema.load("pricing")), [])
        validate_pricing(pricing)
        for mutate in (lambda b: b.update(schema_version="3"), lambda b: b.update(max_output_tokens_per_call="64"),
                       lambda b: b.update(surprise=1)):
            data = deepcopy(budget)
            data.update(max_output_tokens_per_call=64, spending_limit_usd=1, authorized_by="x")
            mutate(data)
            both_reject(self, "budget", data, validate_budget)
        for mutate in (lambda p: p.update(schema_version="3"), lambda p: p.update(currency="EUR"),
                       lambda p: p["models"]["m"].update(per_request=1),
                       lambda p: (p.update(schema_version="1"))):
            data = deepcopy(pricing)
            mutate(data)
            both_reject(self, "pricing", data, validate_pricing)

    def test_generated_plan_documents_validate(self):
        spec = {"suite": "v6", "repeats": 1, "max_steps": 40, "timeout_s": 60, "max_input_tokens_per_call": 40000,
                "max_output_tokens_per_call": 512, "spending_limit_usd": 100,
                "pricing": {"pricing_version": "p", "source": "s", "effective_date": "2026-11-01"},
                "models": [{"model": "m", "base_url": "http://127.0.0.1:9/v1", "input_per_mtok": 1,
                            "output_per_mtok": 2}]}
        self.assertEqual(schema.validate(spec, schema.load("plan-spec")), [])
        plan = plan_evaluation(spec)
        self.assertEqual(schema.validate(plan, schema.load("plan")), [])
        broken = {**spec, "models": [{**spec["models"][0], "api_key": "sk-inline"}]}
        self.assertTrue(schema.validate(broken, schema.load("plan-spec")))
        with self.assertRaises(ValueError):
            plan_evaluation(broken)


if __name__ == "__main__":
    unittest.main()
