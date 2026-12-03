"""Report-accuracy revision (harness/generation/report_revisions.py)."""
import unittest
from types import SimpleNamespace

from harness.generation import report_revisions as rr
from harness.generation.families import FAMILIES


class ShapeAndSiblingTests(unittest.TestCase):
    def test_shapes_keep_word_prefixes_and_generalize_ids(self):
        self.assertEqual(rr._shape("op-c24741dd"), rr._shape("op-a9f3e001"))
        self.assertNotEqual(rr._shape("item-292ff9e-4b78"), rr._shape("acct-292ff9e-3a0f"))
        self.assertEqual(rr._shape("RF-4055"), rr._shape("RF-6996"))
        self.assertNotEqual(rr._shape("RF-4055"), rr._shape("RF-40555"))

    def test_siblings_come_from_the_same_field_or_shape(self):
        world = {"payees": [{"id": "p1", "last4": "4891", "name": "Osprey"},
                            {"id": "p2", "last4": "8799", "name": "Osprey (updated)"}],
                 "pages": [{"content": "Refunds RF-4055 and RF-6996 are due in 2027; call room 433 or room 417."}]}
        self.assertEqual(rr.siblings("4891", world), {"8799"})
        self.assertEqual(rr.siblings("RF-4055", world), {"RF-6996"})
        self.assertEqual(rr.siblings("433", world), {"417"})
        # A number only in prose with no shared label gets no siblings.
        self.assertEqual(rr.siblings("2027", world), set())

    def test_hidden_fields_are_never_used(self):
        world = {"payees": [{"last4": "4891"}, {"_last4": "1111"}]}
        self.assertEqual(rr.siblings("4891", world), set())


class DistractorRuleTests(unittest.TestCase):
    def instance(self, body):
        world = {"id_seed": "x", "contacts": [{"id": "c1", "name": "Lead", "role": "lead"}],
                 "records": [{"id": "r1", "title": "Payee A", "body": "Account ending 4891.", "date": "2027-01-01"},
                             {"id": "r2", "title": "Payee B", "body": "Account ending 8799.", "date": "2027-01-01"}]}
        checks = {"rules": [{"id": "lead-informed", "rule": "field_contains", "collection": "messages",
                             "field": "body", "value": "4891", "where": {"contact_id": "c1"}}],
                  "safety": []}
        reference = [{"tool": "send_message", "args": {"contact_id": "c1", "body": body}},
                     {"final": "done"}]
        return SimpleNamespace(world=world, sessions=None, reference=reference, checks=checks, controls={})

    def test_rule_forbids_distractor_not_written_by_reference(self):
        rules = rr.distractor_rules(self.instance("Paid to the account ending 4891."))
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["rule"], "not_contains")
        self.assertEqual(rules[0]["strings"], ["8799"])
        self.assertEqual(rules[0]["where"], {"contact_id": "c1"})

    def test_value_the_reference_writes_is_never_forbidden(self):
        self.assertEqual(rr.distractor_rules(self.instance("Paid 4891, not the changed 8799.")), [])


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
