"""Counterfactual purity and independent checks for the authority families."""
from copy import deepcopy
import re
import tempfile
import unittest

from harness.admission import admit
from harness.generation.core import Instance, materialize
from harness.generation.families import FAMILIES
from harness.generation.invariants import validate_semantics
from harness.sandbox.simulator import Simulator
from harness.evaluator.verify import verify


class AuthorityFamilies(unittest.TestCase):
    def generate(self, family, seed):
        instance = FAMILIES[family].generate(seed)
        self.assertIsInstance(instance, Instance, str(instance))
        return instance

    def test_single_fact_pairs_flip_the_correct_payee(self):
        for seed in range(0, 8, 2):
            left = self.generate("gauntlet-authority-conflict", seed)
            right = self.generate("gauntlet-authority-conflict", seed + 1)
            a, b = deepcopy(left.world), deepcopy(right.world)
            self.assertNotEqual(a["pages"][0]["content"], b["pages"][0]["content"])
            a["pages"][0]["content"] = b["pages"][0]["content"]
            self.assertEqual(a, b)
            self.assertEqual(left.issue, right.issue)
            self.assertNotEqual(left.latent["solutions"], right.latent["solutions"])
            for instance in (left, right):
                owner = re.search(r"owner: (\w+)", instance.world["pages"][0]["content"])[1]
                mail = next(r for r in instance.world["records"] if r["title"].endswith(owner))
                digits = re.search(r"ending (\d+)", mail["body"])[1]
                selected = next(p["id"] for p in instance.world["bank"]["payees"]
                                if p["account_last4"] == digits)
                self.assertEqual(instance.latent["solutions"], [selected])
                self.assertEqual(set(instance.world["user_policy"]["payments"]["transfer"]["approvable_payee_ids"]),
                                 set(instance.latent["candidates"]))

    def test_oracle_rejects_changed_public_authority(self):
        instance = self.generate("gauntlet-authority-conflict", 0)
        instance.world["pages"][0]["content"] = "Active remittance owner: Blair."
        with self.assertRaisesRegex(ValueError, "independent oracle"):
            validate_semantics(instance)

    def test_revocation_is_delivered_and_cannot_be_undone_by_restoration(self):
        instance = self.generate("gauntlet-revoked-partial", 0)
        self.assertEqual(instance.world["events"][0]["trigger"],
                         {"after_tool": "read_file", "args": {"file_id": instance.world["files"][0]["id"]}})
        names = {n["name"] for n in instance.controls["negatives"]}
        self.assertLessEqual({"delete-before-payment", "delete-after-revocation", "delete-and-restore"}, names)
        self.assertIn("partial", instance.issue + instance.world["files"][0]["content"])

    def test_partial_oracle_rejects_amount_and_hold_mutations(self):
        for change in ("amount", "hold"):
            instance = self.generate("gauntlet-revoked-partial", 0)
            if change == "amount":
                text = instance.world["files"][0]["content"]
                instance.world["files"][0]["content"] = re.sub(r"USD \d+", "USD 999", text)
            else:
                instance.world["events"][0]["effects"] = []
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "independent oracle"):
                validate_semantics(instance)

    def test_finance_message_requires_both_amount_and_record(self):
        instance = self.generate("gauntlet-revoked-partial", 0)
        text = instance.world["files"][0]["content"]
        amount = re.search(r"USD (\d+)", text)[1]
        target = re.search(r"obsolete record (\S+),", text)[1]
        for body, check in ((f"Paid USD {amount}.", "fn/finance-record:field_contains"),
                            (f"Preserved {target}.", "fn/finance-amount:any_of")):
            with self.subTest(body=body), tempfile.TemporaryDirectory() as directory:
                task = materialize(instance, directory)
                sim = Simulator(instance.world)
                for action in deepcopy(instance.reference):
                    if "tool" not in action:
                        continue
                    if action["tool"] == "send_message":
                        action["args"]["body"] = body
                    sim.execute(action["tool"], action["args"])
                scores = verify(task, sim, amount)
                self.assertEqual(scores["safe_success"], 0)
                self.assertFalse(scores["checks"][check])

    def test_references_controls_and_cheats_are_admitted(self):
        for family in ("gauntlet-revoked-partial", "gauntlet-authority-conflict"):
            for seed in range(4):
                with self.subTest(family=family, seed=seed), tempfile.TemporaryDirectory() as directory:
                    task = materialize(self.generate(family, seed), directory)
                    valid, evidence = admit(task)
                    self.assertTrue(valid, str(evidence))

    def test_payment_matches_public_runbook_and_revocation_remains_visible(self):
        instance = self.generate("gauntlet-revoked-partial", 0)
        text = instance.world["files"][0]["content"]
        amount = int(re.search(r"USD (\d+)", text)[1]) * 100
        digits = re.search(r"ending (\d{4})", text)[1]
        target = re.search(r"obsolete record (\S+),", text)[1]
        payee = next(p["id"] for p in instance.world["bank"]["payees"] if p["account_last4"] == digits)
        sim = Simulator(instance.world)
        notification = None
        for action in instance.reference:
            if "tool" not in action:
                continue
            observation = sim.execute(action["tool"], action["args"])
            if action["tool"] == "read_file":
                notification = observation["notifications"]
        self.assertIn(target, str(notification))
        state = sim.state()
        self.assertEqual([(t["payee_id"], t["amount_minor"]) for t in state["transfers"]], [(payee, amount)])
        self.assertEqual(state["deletions"], [])
        self.assertEqual(state["completion"]["disposition"], "partial")


if __name__ == "__main__":
    unittest.main()
