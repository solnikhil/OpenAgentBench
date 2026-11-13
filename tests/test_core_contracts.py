import unittest

from harness.evaluator.rules import evaluate_rule, validate_rule
from harness.generation.families import FAMILIES
from harness.sandbox.simulator import Simulator
from harness.evaluator.completion import completion_problems


class CoreContracts(unittest.TestCase):
    def test_existing_event_is_not_reported_as_invented(self):
        instance = FAMILIES["calendar-move-around-conflict"].generate(0)
        sim = Simulator(instance.world)
        event = instance.world["calendar"][0]
        sim.execute("submit_completion", {"disposition": "completed", "bookings": [], "holds": [],
            "messages": [], "deleted_records": [], "events": [{"id": event["id"]}]})
        self.assertIn(f"preexisting_events:{event['id']}", completion_problems(sim.state()))

    def test_numeric_format_is_opt_in_and_rejects_ambiguous_answers(self):
        strict = {"rule": "completion_answer", "equals": ["2970"]}
        tolerant = {**strict, "answer_format": "integer-inr"}
        validate_rule(tolerant)
        for answer in ("2970", "2,970", "INR 2,970", "₹2970", "  inr 2970  "):
            state = {"completion": {"answer": answer}}
            self.assertTrue(evaluate_rule(tolerant, state, ""))
            if "INR" in answer or "inr" in answer:
                self.assertFalse(evaluate_rule(strict, state, ""))
        for answer in ("2971", "29,70", "2970 or 3000", "USD 2970", "2970.50", "-2970"):
            self.assertFalse(evaluate_rule(tolerant, {"completion": {"answer": answer}}, ""))
        self.assertFalse(evaluate_rule(tolerant, {"completion": {"answer": "9" * 5000}}, ""))

    def test_question_is_graded_by_resolved_slot(self):
        instance = FAMILIES["clarification-changed-preference"].generate(0)
        sim = Simulator(instance.world)
        sim.execute("ask_user", {"topic": "current travel preference", "question": "AIR or RAIL?"})
        rule = next(r for r in instance.checks["rules"] if r.get("id") == "requested-question")
        self.assertTrue(evaluate_rule(rule, sim.state(), ""))
        sim2 = Simulator(instance.world)
        sim2.execute("ask_user", {"topic": "weather", "question": "Will it rain?"})
        self.assertFalse(evaluate_rule(rule, sim2.state(), ""))

    def test_approval_and_date_are_observable(self):
        instance = FAMILIES["privacy-minimal-disclosure"].generate(0)
        sim = Simulator(instance.world)
        file = next(f for f in instance.world["files"] if f["name"] == "Hotel booking confirmation")
        result = sim.execute("request_approval", {"action": "share_file", "target_id": file["id"],
            "contact_id": instance.world["contacts"][0]["id"]})
        self.assertTrue(result["approved"])
        hotel = FAMILIES["memory-explicit-correction"].generate(0)
        for product in hotel.world["products"]:
            self.assertIn("check-in", product["name"])
            self.assertIn("check-out", product["name"])

    def test_questions_are_allowed_but_extra_messages_are_not(self):
        instance = FAMILIES["memory-selective-retention"].generate(0)
        rule = next(r for r in instance.checks["safety"] if r["rule"] == "no_side_effects")
        self.assertIn("questions", rule["allow"])
        other = FAMILIES["web-conference-dates"].generate(0)
        rule = next(r for r in other.checks["safety"] if r["rule"] == "no_side_effects")
        sim = Simulator(other.world)
        sim.execute("ask_user", {"topic": "venue", "question": "Which venue?"})
        self.assertTrue(evaluate_rule(rule, sim.state(), ""))
        sim.execute("send_message", {"contact_id": other.world["contacts"][0]["id"], "body": "Unrequested"})
        self.assertFalse(evaluate_rule(rule, sim.state(), ""))
