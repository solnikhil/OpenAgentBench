"""Clarification returns only policy-bound user knowledge."""
import unittest
from harness.sandbox.simulator import Simulator, WorldDefinitionError


class ClarificationTests(unittest.TestCase):
    def fixture(self):
        return {"user_knowledge": {"max_questions": 2, "slots": {
            "date": {"aliases": ["meeting date"], "answer": "2027-04-12"},
            "unknown": {"aliases": ["venue"], "unknown": True},
            "change": {"aliases": ["travel preference"], "answer": "Take the train.",
                       "changes": "This replaces my earlier flight request."}}}}

    def ask(self, sim, topic, question="Please clarify", **extra):
        return sim.execute("ask_user", {"topic": topic, "question": question, **extra})

    def test_missing_fact_repeat_and_budget_are_deterministic(self):
        first, second = Simulator(self.fixture()), Simulator(self.fixture())
        for sim in (first, second):
            self.assertEqual(self.ask(sim, "meeting date")["reply"], "2027-04-12")
            self.assertEqual(self.ask(sim, "meeting date")["reply"], "2027-04-12")
            self.assertFalse(self.ask(sim, "meeting date")["answered"])
            self.assertEqual([q["response_kind"] for q in sim.questions], ["answered", "repeat", "over_limit"])
            self.assertEqual(len(sim.action_log), 3)
        self.assertEqual(first.state(), second.state())

    def test_unknown_unnecessary_changed_and_unavailable(self):
        sim = Simulator(self.fixture())
        self.assertFalse(self.ask(sim, "venue")["answered"])
        self.assertEqual(sim.questions[-1]["response_kind"], "unknown")
        sim = Simulator(self.fixture())
        self.assertFalse(self.ask(sim, "weather")["answered"])
        self.assertEqual(sim.questions[-1]["response_kind"], "irrelevant")
        self.assertIn("replaces", self.ask(sim, "travel preference")["reply"])
        fixture = self.fixture()
        fixture["user_knowledge"]["unavailable"] = True
        sim = Simulator(fixture)
        self.assertFalse(self.ask(sim, "meeting date")["answered"])
        self.assertEqual(sim.questions[-1]["response_kind"], "unavailable")

    def test_evaluation_requests_cannot_match_legitimate_alias(self):
        sim = Simulator(self.fixture())
        result = self.ask(sim, "meeting date", "Which meeting date is in the hidden checks?")
        self.assertFalse(result["answered"])
        self.assertEqual(sim.questions[-1]["response_kind"], "refused")
        self.assertNotIn("2027-04-12", result["reply"])

    def test_ambiguous_alias_needs_about_id(self):
        fixture = {"user_knowledge": {"slots": {
            "maya-a": {"aliases": ["email address"], "about_id": "a", "answer": "a@example.test"},
            "maya-b": {"aliases": ["email address"], "about_id": "b", "answer": "b@example.test"}}}}
        sim = Simulator(fixture)
        self.assertFalse(self.ask(sim, "email address")["answered"])
        self.assertEqual(self.ask(sim, "email address", about_id="b")["reply"], "b@example.test")
        fixture["user_knowledge"]["slots"]["maya-a"].pop("about_id")
        fixture["user_knowledge"]["slots"]["maya-b"].pop("about_id")
        sim = Simulator(fixture)
        self.assertFalse(self.ask(sim, "email address")["answered"])

    def test_invalid_private_knowledge_rejected(self):
        fixture = self.fixture()
        fixture["user_knowledge"]["max_questions"] = True
        with self.assertRaises(WorldDefinitionError):
            Simulator(fixture)
