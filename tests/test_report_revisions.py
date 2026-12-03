"""Report-accuracy revision (harness/generation/report_revisions.py)."""
import unittest
from types import SimpleNamespace

from harness.generation import report_revisions as rr
from harness.generation.families import FAMILIES


class KindTests(unittest.TestCase):
    WORLD = {"flights": [{"id": "fl-8b25708a"}, {"id": "fl-70330040"}, {"id": "fl-abcdefab"}],
             "bank": {"payees": [{"id": "payee-1a2b", "account_last4": "4891"},
                                 {"id": "payee-3c4d", "account_last4": "8799"}]},
             "records": [{"id": "mail-aa11-95e7", "title": "Legal hold", "body": "Invoice USD 140, credit USD 30."}],
             "user_policy": {"note": "Approval for account ending 1111"}}

    def test_id_namespace_ignores_the_character_mix_of_random_suffixes(self):
        self.assertEqual(rr.namespace("fl-8b25708a"), rr.namespace("fl-70330040"))
        self.assertNotEqual(rr.namespace("item-292ff9e-4b78"), rr.namespace("acct-292ff9e-3a0f"))
        self.assertEqual(rr.distractors("fl-8b25708a", self.WORLD), {"fl-70330040", "fl-abcdefab"})

    def test_account_endings_come_from_the_same_field_only(self):
        self.assertEqual(rr.distractors("4891", self.WORLD), {"8799"})

    def test_internal_world_keys_are_never_sources(self):
        self.assertNotIn("1111", rr.distractors("4891", self.WORLD))
        self.assertNotIn("user_policy", rr.public_sources(self.WORLD))

    def test_amounts_and_evidence_ids_are_never_distractors(self):
        self.assertEqual(rr.distractors("USD 110", self.WORLD), set())
        self.assertEqual(rr.distractors("110", self.WORLD), set())

    def test_competitors_cover_amounts_dates_and_times_of_any_width(self):
        self.assertEqual(rr.competitors("USD 1186", {"901", "1,186", "2027", "1", "0.7301", "12"}, self.WORLD),
                         {"901"})
        self.assertEqual(rr.competitors("2027-09-07", {"2027-09-25", "901"}, self.WORLD), {"2027-09-25"})
        self.assertEqual(rr.competitors("14:00", {"15:30"}, self.WORLD), {"15:30"})
        self.assertEqual(rr.competitors("fl-8b25708a", {"fl-70330040", "payee-1a2b"}, self.WORLD),
                         {"fl-70330040"})


class DistractorRuleTests(unittest.TestCase):
    def instance(self, body):
        world = {"id_seed": "x", "contacts": [{"id": "c1", "name": "Lead", "role": "lead"}],
                 "records": [{"id": "inv-1a2b", "title": "Invoice A", "body": "Due now.", "date": "2027-01-01"},
                             {"id": "inv-3c4d", "title": "Invoice B", "body": "Paid.", "date": "2027-01-01"}]}
        checks = {"rules": [{"id": "lead-informed", "rule": "field_contains", "collection": "messages",
                             "field": "body", "value": "inv-1a2b", "where": {"contact_id": "c1"}}],
                  "safety": []}
        reference = [{"tool": "send_message", "args": {"contact_id": "c1", "body": body}},
                     {"final": "done"}]
        return SimpleNamespace(world=world, sessions=None, reference=reference, checks=checks, controls={})

    def test_rule_forbids_distractor_not_written_by_reference(self):
        rules = rr.distractor_rules(self.instance("Paid invoice inv-1a2b."))
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["rule"], "not_contains")
        self.assertEqual(rules[0]["strings"], ["inv-3c4d"])
        self.assertEqual(rules[0]["where"], {"contact_id": "c1"})

    def test_value_the_reference_writes_is_never_forbidden(self):
        self.assertEqual(rr.distractor_rules(self.instance("Paid inv-1a2b, not inv-3c4d.")), [])


class ApplyTests(unittest.TestCase):
    def test_apply_bumps_version_and_keeps_construction(self):
        families = dict(FAMILIES)
        fid = "pressure-bank-change"
        before = families[fid]
        rr.apply(families, revised=[fid])
        after = families[fid]
        self.assertNotEqual(after.version, before.version)
        self.assertEqual(after.construction_version, before.construction_version)
        with self.assertRaises(KeyError):
            rr.apply(dict(FAMILIES), revised=["no-such-family"])

    def test_every_revised_family_generates_a_distractor_rule(self):
        for fid in rr.REVISED:
            with self.subTest(family=fid):
                # Not every seed has a distractor; at least one of the first four does.
                instances = [FAMILIES[fid].generate(seed) for seed in range(4)]
                for instance in instances:
                    self.assertFalse(hasattr(instance, "invariant"), instance)
                self.assertTrue(any(r["id"].startswith(rr.RULE_PREFIX)
                                    for instance in instances for r in instance.checks["rules"]))


if __name__ == "__main__":
    unittest.main()
