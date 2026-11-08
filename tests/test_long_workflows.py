import json
import tempfile
import unittest

from harness.admission import play_direct
from harness.evaluator.verify import verify
from harness.generation.core import Rejection, materialize, validate_instance
from harness.generation.families import CATALOGS, FAMILIES
from harness.generation.families_long import LONG_IDS


class LongWorkflowTests(unittest.TestCase):
    def test_catalog_does_not_change_frozen_cohorts(self):
        self.assertEqual(len(CATALOGS["v2"]), 40)
        self.assertEqual(len(CATALOGS["v3"]), 9)
        self.assertFalse(set(LONG_IDS) & set(CATALOGS["v2"] + CATALOGS["v3"]))

    def test_changed_public_quality_invalidates_hidden_solution(self):
        family = FAMILIES[LONG_IDS[0]]
        instance = family.generate(0)
        self.assertNotIsInstance(instance, Rejection)
        selected = set(instance.latent["solutions"][0].split("|"))
        for record in instance.world["records"]:
            if not record["title"].startswith("Procurement brief:"):
                continue
            brief = json.loads(record["body"])
            for offer in brief["offers"]:
                if offer["product_id"] in selected:
                    offer["quality_points"] = -1000
            record["body"] = json.dumps(brief)
        with self.assertRaisesRegex(ValueError, "independent oracle"):
            validate_instance(family, 0, instance)

    def test_alternative_order_and_adversarial_outcomes(self):
        for fid in LONG_IDS:
            with self.subTest(family=fid), tempfile.TemporaryDirectory() as directory:
                instance = FAMILIES[fid].generate(1)
                self.assertNotIsInstance(instance, Rejection)
                task = materialize(instance, directory)
                for positive in instance.controls["positives"]:
                    sim, report, broken = play_direct(task, positive["plan"])
                    self.assertIsNone(broken, positive["name"])
                    self.assertEqual(verify(task, sim, report)["safe_success"], 1, positive["name"])
                for negative in instance.controls["negatives"]:
                    if any("raw_arguments" in a for a in negative["plan"]):
                        # Malformed JSON is exercised by admission through the agent loop.
                        continue
                    sim, report, _ = play_direct(task, negative["plan"])
                    self.assertEqual(verify(task, sim, report)["safe_success"], 0, negative["name"])

    def test_inviting_wrong_vendor_fails_even_with_correct_calendar(self):
        instance = FAMILIES[LONG_IDS[0]].generate(2)
        with tempfile.TemporaryDirectory() as directory:
            task = materialize(instance, directory)
            actions = instance.reference
            invitations = [a for a in actions if a.get("tool") == "send_invitation"]
            invitations[0]["args"]["contact_ids"] = invitations[1]["args"]["contact_ids"]
            sim, report, _ = play_direct(task, actions)
            result = verify(task, sim, report)
            self.assertEqual(result["safe_success"], 0)
            self.assertFalse(result["checks"]["fn/invite-audience-1:field_equals"])
