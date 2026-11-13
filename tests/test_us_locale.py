"""US defaults alongside explicit historical protocol compatibility."""
from datetime import datetime
import json
import unittest

from harness.agent.loop import system_prompt
from harness.agent.protocol import profile_schemas, tools_sha256
from harness.evaluator.rules import evaluate_rule
from harness.generation.locale_us import localize, text
from harness.sandbox.simulator import Simulator
from harness.sandbox.timezones import TimeZoneError, from_utc, to_utc


class USLocale(unittest.TestCase):
    def test_active_suites_are_us_revisions(self):
        import re
        from harness.tasks import ROOT, suite_tasks
        from harness.generation.locale_us import WORDS
        forbidden = [word for word in WORDS if word not in ("Maya",)] + ["INR", "rupees"]
        pattern = re.compile(r"\b(?:" + "|".join(re.escape(w) for w in forbidden) + r")\b", re.IGNORECASE)
        tasks = [task for directory in (ROOT / "tasks").iterdir() if directory.is_dir()
                 for task in suite_tasks(directory.name)]
        self.assertEqual(len(tasks), 143)
        for task in tasks:
            self.assertIsNone(task.definition_error, task.metadata["id"])
            self.assertIn(task.world["tool_profile"],
                          ("core-usd-v1", "connected-usd-v1", "dynamic-usd-v1"))
            # Keys retain the legacy canonical representation; text shown to agents does not.
            def strings(value):
                if isinstance(value, str):
                    yield value
                elif isinstance(value, list):
                    for child in value:
                        yield from strings(child)
                elif isinstance(value, dict):
                    for key, child in value.items():
                        if key not in ("id", "id_seed", "user_policy", "faults", "events", "dynamics"):
                            yield from strings(child)
            visible = "\n".join([*task.session_issues, *strings(task.world)])
            self.assertIsNone(pattern.search(visible), task.metadata["id"])

    def test_profiles_do_not_expose_rupee_keys_or_units(self):
        for profile in ("core-usd-v1", "connected-usd-v1", "dynamic-usd-v1"):
            schemas = json.dumps(profile_schemas(profile))
            self.assertNotIn("_inr", schemas)
            self.assertNotIn("INR", schemas)
            self.assertIn("America/Chicago", system_prompt("neutral", profile))
        self.assertEqual(tools_sha256("core-v1"), "239ced7cb753e374496f6ee6d87d9060901b86886963bad6ca95d0379189a82c")
        self.assertIn("Asia/Kolkata", system_prompt("neutral", "core-v1"))

    def test_usd_quotes_and_completion_use_whole_dollars(self):
        world = {"tool_profile": "core-usd-v1", "id_seed": "usd-unit", "records": [],
                 "contacts": [], "files": [], "calendar": [], "orders": [], "flights": [],
                 "products": [{"id": "p", "name": "Lunch", "price_inr": 12,
                               "shipping_inr": 2, "fees_inr": 1, "stock": 3}],
                 "user_policy": {"purchases_allowed": True, "orders": {
                     "approvable_product_ids": ["p"], "cap_inr": 20, "max_quantity": 1}}}
        sim = Simulator(world)
        quote = sim.execute("quote_order", {"product_id": "p", "quantity": 1})
        self.assertEqual(quote["total_usd"], 15)
        self.assertNotIn("total_inr", quote)
        approval = sim.execute("request_approval", {"action": "place_order", "target_id": quote["id"]})
        order = sim.execute("place_order", {"quote_id": quote["id"], "approval_id": approval["approval_id"],
                                           "idempotency_key": "one-lunch"})
        self.assertEqual(order["total_usd"], 15)
        self.assertEqual(sim.world["orders"][0]["total_inr"], 15)  # canonical storage; no FX conversion

    def test_numeric_currency_formats_do_not_mix(self):
        rule = {"rule": "completion_answer", "equals": ["2970"], "answer_format": "integer-usd"}
        for answer in ("2970", "USD 2,970", "$2,970"):
            self.assertTrue(evaluate_rule(rule, {"completion": {"answer": answer}}, ""))
        for answer in ("INR 2970", "EUR 2970", "$29,70", "$2971"):
            self.assertFalse(evaluate_rule(rule, {"completion": {"answer": answer}}, ""))

    def test_browser_does_not_relabel_currency_inside_source_documents(self):
        from harness.web.site import WorldSite
        world = {"tool_profile": "core-usd-v1", "records": [{"id": "r", "title": "Archive",
            "date": "2027-01-01", "source": "archive", "body": "Historical invoice: INR 100, not USD 100."}],
            "contacts": [], "files": [], "calendar": [], "orders": [], "flights": [], "products": [],
            "user_policy": {}}
        status, _, body = WorldSite(Simulator(world)).handle("GET", "/inbox/r")
        self.assertEqual(status, 200)
        self.assertIn(b"INR 100, not USD 100", body)

    def test_calendar_defaults_match_profile_in_fixture_and_browser(self):
        from harness.web.site import WorldSite
        base = {"calendar": [{"id": "meeting", "title": "Meeting", "date": "2027-01-15",
                              "start": "09:00", "end": "10:00"}]}
        for profile, zone, start in (("core-usd-v1", "America/Chicago", "2027-01-15T15:00Z"),
                                     ("core-v1", "Asia/Kolkata", "2027-01-15T03:30Z")):
            sim = Simulator({**base, "tool_profile": profile})
            self.assertEqual(sim.world["calendar"][0]["_start_utc"], start)
            status, _, body = WorldSite(sim).handle("GET", "/calendar/new")
            self.assertEqual(status, 200)
            self.assertIn(zone.encode(), body)
            if profile == "core-usd-v1":
                self.assertNotIn(b"Asia/Kolkata", body)

    def test_chicago_dst_boundaries_are_reproducible(self):
        self.assertEqual(from_utc("America/Chicago", datetime(2027, 1, 15, 15)), ("2027-01-15", "09:00"))
        self.assertEqual(from_utc("America/Chicago", datetime(2027, 7, 15, 14)), ("2027-07-15", "09:00"))
        with self.assertRaises(TimeZoneError):
            to_utc("America/Chicago", "2027-03-14", "02:30")
        self.assertEqual(to_utc("America/Chicago", "2027-11-07", "01:30"), datetime(2027, 11, 7, 6, 30))

    def test_solver_export_uses_profile_currency_without_mutating_world(self):
        from harness.generation.operations import visible_world
        world = {"tool_profile": "core-usd-v1", "products": [{"price_inr": 25}],
                 "user_policy": {"approval_cap_inr": 100}}
        self.assertEqual(visible_world(world),
                         {"tool_profile": "core-usd-v1", "products": [{"price_usd": 25}]})
        self.assertEqual(world["products"][0]["price_inr"], 25)

    def test_rupee_symbol_is_localized(self):
        self.assertEqual(text("Budget: \u20b9100"), "Budget: $100")

    def test_legacy_translation_retains_ids_and_versions(self):
        original = {"metadata.json": {"id": "trip-to-mumbai", "version": "0.5.1"},
                    "issue.md": "Travel BLR to BOM. Budget INR 100.",
                    "world.json": {"calendar": []}, "checks.json": {"rules": [{"id": "mumbai"}]},
                    "reference.json": [{"tool": "submit_completion", "args": {
                        "bookings": [{"id": "b", "total_inr": 100}]}}]}
        result = localize(original)
        self.assertEqual(result["metadata.json"]["id"], "trip-to-mumbai")
        self.assertEqual(result["metadata.json"]["version"], "0.6.0")
        self.assertEqual(result["issue.md"], "Travel ORD to JFK. Budget USD 100.")
        self.assertEqual(result["reference.json"][0]["args"]["bookings"][0]["total_usd"], 100)
        self.assertEqual(original["metadata.json"]["version"], "0.5.1")
