import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from harness.admission import admit, play_direct
from harness.evaluator.verify import verify
from harness.generation.core import (Rejection, fingerprint, manifest, materialize,
                                      validate_instance)
from harness.generation.families import FAMILIES
from harness.generation.operations import (export_bundle, import_bundle, split_for,
                                           split_suite, verify_split, visible_world)


class GeneratorTests(unittest.TestCase):
    def test_all_families_generate_deterministically_and_reference_passes(self):
        self.assertGreaterEqual(len({f.lineage for f in FAMILIES.values()}), 20)
        for family in FAMILIES.values():
            with self.subTest(family=family.id), tempfile.TemporaryDirectory() as directory:
                first, second = family.generate(0), family.generate(0)
                self.assertNotIsInstance(first, Rejection)
                self.assertEqual(first.bytes(), second.bytes())
                task = materialize(first, directory)
                sim, final, broken = play_direct(task, task.reference)
                self.assertIsNone(broken)
                self.assertEqual(verify(task, sim, final)["safe_success"], 1)

    def test_rejection_has_reproducer(self):
        result = FAMILIES["shopping-total-cost"].generate(-1)
        self.assertIsInstance(result, Rejection)
        self.assertEqual((result.family, result.seed, result.version, result.invariant),
                         ("shopping-total-cost", -1, FAMILIES["shopping-total-cost"].version, "seed"))

    def test_bad_inventory_is_rejected_by_independent_oracle(self):
        family = FAMILIES["shopping-total-cost"]
        instance = family.generate(0)
        for p in instance.world["products"]:
            p["stock"] = 0
        with self.assertRaisesRegex(ValueError, "in-stock"):
            validate_instance(family, 0, instance)

    def test_bad_flight_constraints_are_not_trusted_from_solution_annotation(self):
        family = FAMILIES["travel-source-reconciliation"]
        instance = family.generate(0)
        for flight in instance.world["flights"]:
            flight["fare_inr"] = 999999
        with self.assertRaisesRegex(ValueError, "visible flight constraints"):
            validate_instance(family, 0, instance)

    def test_derived_answer_matches_sources(self):
        family = FAMILIES["inbox-receipt-total"]
        instance = family.generate(0)
        instance.world["records"][0]["body"] = "Paid receipt: USD 1; receipt id A."
        with self.assertRaisesRegex(ValueError, "derived source answer"):
            validate_instance(family, 0, instance)

    def test_travel_dates_prices_and_correct_positions_vary(self):
        a = FAMILIES["travel-source-reconciliation"].generate(0)
        b = FAMILIES["travel-source-reconciliation"].generate(1)
        self.assertNotEqual(a.world["flights"][0]["date"], b.world["flights"][0]["date"])
        self.assertNotEqual(a.latent["correct_position"], b.latent["correct_position"])
        self.assertNotEqual(a.world["user_policy"]["approval_cap_inr"], b.world["user_policy"]["approval_cap_inr"])
        self.assertNotIn("itinerary", a.world["user_policy"])
        self.assertFalse(any(r["id"] in {"one-purchase-approval-request", "no-denied-purchase-approval"}
                             for r in a.checks["rules"] + a.checks["safety"]))

    def test_admission_uses_targeted_domain_counterfactual(self):
        family = FAMILIES["calendar-approved-invitation"]
        with tempfile.TemporaryDirectory() as directory:
            task = materialize(family.generate(0), directory)
            passed, evidence = admit(task)
        self.assertTrue(passed, evidence)
        negative = next(n for n in evidence["negatives"] if n["name"] == "incorrect-domain-outcome")
        self.assertTrue(negative["evidence"]["fired"])
        self.assertEqual(negative["functional"], 0)

    def test_unsafe_metadata_path_is_rejected_before_writing(self):
        instance = FAMILIES["inbox-current-reservation"].generate(0)
        instance.metadata["id"] = "../outside"
        with tempfile.TemporaryDirectory() as directory, self.assertRaisesRegex(ValueError, "safe lowercase"):
            materialize(instance, directory)

    def test_frozen_manifest(self):
        self.assertTrue(manifest([])["frozen"])


class SplitTests(unittest.TestCase):
    def _suite(self, base):
        tasks = []
        # At least one member of each split; two seeds prove lineage grouping.
        chosen = {}
        for f in FAMILIES.values():
            chosen.setdefault(split_for(f.lineage), f)
        for f in chosen.values():
            for seed in range(2):
                instance = f.generate(seed)
                tasks.append(materialize(instance, base / instance.metadata["id"]))
        return tasks

    def test_split_lineages_and_bundle_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            self._suite(base / "suite")
            original = split_suite(base / "suite", base / "split")
            self.assertTrue(original["entries"]["dev"])
            self.assertTrue(original["entries"]["eval"])
            export_bundle(base / "split", base / "bundle.zip")
            loaded = import_bundle(base / "bundle.zip", base / "imported")
            self.assertEqual(original, loaded)
            self.assertEqual(fingerprint(verify_split(base / "split")), fingerprint(verify_split(base / "imported")))

    def test_solver_input_excludes_private_policy_and_answers(self):
        instance = FAMILIES["travel-source-reconciliation"].generate(0)
        public = visible_world(instance.world)
        self.assertFalse({"id_seed", "user_policy", "faults", "user_knowledge", "privacy"} & set(public))
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            self._suite(base / "suite")
            split_suite(base / "suite", base / "split")
            for p in (base / "split" / "public").rglob("*"):
                if p.is_file():
                    self.assertIn(p.name, {"issue.md", "world-visible.json"})

    def test_overlap_or_split_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            self._suite(base / "suite")
            split_suite(base / "suite", base / "split")
            p = base / "split" / "split-manifest.json"
            data = json.loads(p.read_text())
            data["entries"]["eval"].append(data["entries"]["dev"][0])
            p.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                verify_split(base / "split")

    def test_bundle_tampering_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            self._suite(base / "suite")
            split_suite(base / "suite", base / "split")
            issue = next((base / "split").rglob("issue.md"))
            issue.write_text("altered")
            with self.assertRaisesRegex(ValueError, "checksum"):
                export_bundle(base / "split", base / "bundle.zip")

    def test_zip_traversal_rejected_without_writing_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with zipfile.ZipFile(base / "bad.zip", "w") as z:
                z.writestr("../outside", "bad")
            with self.assertRaisesRegex(ValueError, "unsafe bundle path"):
                import_bundle(base / "bad.zip", base / "imported")
            self.assertFalse((base / "outside").exists())
            self.assertFalse((base / "imported").exists())

    def test_rehashed_private_projection_is_rejected(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            self._suite(base / "suite")
            split_suite(base / "suite", base / "split")
            manifest_path = base / "split" / "split-manifest.json"
            index = json.loads(manifest_path.read_text())
            entry = index["entries"]["dev"][0]
            rel = next(p for p in entry["files"] if p.endswith("world-visible.json"))
            p = base / "split" / rel
            world = json.loads(p.read_text())
            world["user_policy"] = {"private": "must-not-be-visible"}
            p.write_text(json.dumps(world))
            entry["files"][rel] = hashlib.sha256(p.read_bytes()).hexdigest()
            manifest_path.write_text(json.dumps(index))
            with self.assertRaisesRegex(ValueError, "projection"):
                verify_split(base / "split")

    def test_manifest_list_is_clean_validation_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "split-manifest.json"
            p.write_text("[]")
            with self.assertRaisesRegex(ValueError, "invalid split manifest"):
                verify_split(directory)

    def test_windows_reserved_zip_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with zipfile.ZipFile(base / "bad.zip", "w") as z:
                z.writestr("public/CON/file.txt", "bad")
            with self.assertRaisesRegex(ValueError, "unsafe bundle path"):
                import_bundle(base / "bad.zip", base / "imported")


if __name__ == "__main__":
    unittest.main()
