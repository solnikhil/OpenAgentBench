"""Private held-out selection, labeling, and commitment redaction."""
from unittest.mock import patch
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_heldout", ROOT / "scripts" / "build_heldout.py")
heldout = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(heldout)


def _index(rows):
    return {
        "schema_version": "heldout-private-index/1",
        "stamp": "2026-11-19",
        "generator_tree_sha256": heldout.generator_tree_sha256(ROOT),
        "seed_salt": "5a" * 32,
        "published_generated_instances_left_in_place": 3,
        "instances": rows,
    }


def _row(**overrides):
    labels = heldout.holdout_labels("novel-unseen-seed", True, True)
    row = {
        "family": "mesa-coupled-constraints",
        "generator_version": "9.9.9",
        "seed": 64,
        "task_id": "mesa-coupled-constraints-s64",
        "instance_id": "mesa-coupled-constraints@9.9.9#64",
        "canary": "OPENAGENTBENCH-CANARY-0123abcd-mesa-coupled-constraints-s64",
        "account_pair": None,
        "partner_seeds": [],
        "binding_sha256": "ab" * 32,
        "labels": labels,
    }
    row.update(overrides)
    return row


class SelectionTests(unittest.TestCase):
    def test_public_sweep_and_a_published_partner_stay_out_of_the_novel_set(self):
        blocked = heldout.blocked_seeds(
            "gauntlet-authority-conflict",
            {"gauntlet-authority-conflict": {0, 64}},
            heldout.documented_probe_seeds())
        self.assertIn(0, blocked)
        self.assertIn(1, blocked)
        self.assertIn(63, blocked)
        self.assertIn(65, blocked)
        self.assertNotIn(66, blocked)
        self.assertEqual(heldout.first_free_group("gauntlet-authority-conflict", blocked), (66, 67))

    def test_unpaired_family_moves_one_seed_past_a_published_novel_seed(self):
        blocked = heldout.blocked_seeds("mesa-coupled-constraints", {"mesa-coupled-constraints": {64}}, {})
        self.assertEqual(heldout.first_free_group("mesa-coupled-constraints", blocked), (65,))

    def test_fresh_account_pair_stays_together(self):
        blocked = heldout.blocked_seeds("gauntlet-authority-conflict", {}, {})
        self.assertEqual(heldout.first_free_group("gauntlet-authority-conflict", blocked), (64, 65))

    def test_exposure_labels_do_not_call_a_public_generator_independent(self):
        self.assertEqual(heldout.exposure_for(0, {0}, frozenset()), "published-materialized")
        self.assertEqual(heldout.exposure_for(4, set(), frozenset({4})), "public-diagnostic-probe")
        self.assertEqual(heldout.exposure_for(7, set(), frozenset()), "inside-public-sweep-window")
        self.assertEqual(heldout.exposure_for(64, set(), frozenset()), "novel-unseen-seed")
        public = heldout.holdout_labels("novel-unseen-seed", True, True)
        self.assertFalse(public["independent_holdout"])
        self.assertEqual(public["parent_exposure"], "parent-exposed-public-generator")
        self.assertEqual(public["lineage_separation"], "shared-with-public-template")
        self.assertEqual(public["instance_separation"], "new-seed-of-existing-construction")
        external = heldout.holdout_labels("novel-unseen-seed", False, False)
        self.assertTrue(external["independent_holdout"])
        self.assertEqual(external["parent_exposure"], "generator-absent-from-public-tree")
        diagnostic = heldout.holdout_labels("published-materialized", False, False)
        self.assertFalse(diagnostic["independent_holdout"])

    def test_account_pair_requires_shared_account_ids_and_a_small_diff(self):
        shared = {"bank": {"accounts": [{"id": "acct-1", "name": "Everyday"}]}, "note": "Avery"}
        other = {"bank": {"accounts": [{"id": "acct-1", "name": "Everyday"}]}, "note": "Blair"}
        self.assertTrue(heldout.account_pair_ok(shared, other))
        self.assertFalse(heldout.account_pair_ok(shared, shared))
        different = {"bank": {"accounts": [{"id": "acct-2", "name": "Everyday"}]}, "note": "Blair"}
        self.assertFalse(heldout.account_pair_ok(shared, different))
        wide = {"bank": {"accounts": [{"id": "acct-1"}]}}
        changed = {"bank": {"accounts": [{"id": "acct-1"}]}}
        for index in range(9):
            wide[f"f{index}"] = "a"
            changed[f"f{index}"] = "b"
        self.assertFalse(heldout.account_pair_ok(wide, changed))


class CommitmentTests(unittest.TestCase):
    def test_commitment_keeps_hashes_and_drops_private_identifiers(self):
        body = heldout.commitment_body(_index([_row()]), ROOT)
        raw = json.dumps(body)
        self.assertEqual(body["independent_holdout_instances"], 0)
        self.assertEqual(body["operator_private_instances"], 1)
        self.assertNotIn("mesa-coupled-constraints-s64", raw)
        self.assertNotIn("OPENAGENTBENCH-CANARY-0123abcd-mesa-coupled-constraints-s64", raw)
        self.assertNotIn("#64", raw)
        keys = set()
        def collect(value):
            if isinstance(value, dict):
                keys.update(value)
                for child in value.values():
                    collect(child)
            elif isinstance(value, list):
                for child in value:
                    collect(child)
        collect(body)
        self.assertTrue(heldout.FORBIDDEN_PUBLIC_KEYS.isdisjoint(keys))
        self.assertEqual(body["binding_sha256"], ["ab" * 32])
        self.assertEqual(body["root_sha256"], heldout.sha256_text(heldout.canonical(
            {k: v for k, v in body.items() if k != "root_sha256"})))

    def test_lying_independent_label_is_rejected(self):
        labels = heldout.holdout_labels("novel-unseen-seed", True, False)
        labels["independent_holdout"] = True
        with self.assertRaisesRegex(ValueError, "labels disagree"):
            heldout.commitment_body(_index([_row(labels=labels)]), ROOT)

    def test_private_output_inside_the_repo_is_refused(self):
        with self.assertRaisesRegex(ValueError, "outside the repository"):
            heldout.assert_outside_repo(ROOT / "heldout-private", ROOT)
        with self.assertRaisesRegex(ValueError, "outside the repository"):
            heldout.assert_outside_repo(ROOT / "tasks", ROOT)

    def test_in_repo_commitment_path_is_fixed(self):
        with tempfile.TemporaryDirectory() as directory:
            private = Path(directory) / "private"
            private.mkdir()
            with self.assertRaisesRegex(ValueError, "docs/heldout/COMMITMENT.json"):
                heldout.commitment_destination(ROOT, private, ROOT / "docs" / "HELD_OUT.md")


class SecretSeedTests(unittest.TestCase):
    def test_default_start_is_drawn_from_a_wide_secret_range(self):
        draws = {heldout.secret_start("mesa-coupled-constraints") for _ in range(8)}
        self.assertTrue(all(heldout.NOVEL_START <= d < heldout.NOVEL_START + heldout.SECRET_SEED_SPAN
                            for d in draws))
        self.assertGreater(len(draws), 1)

    def test_date_shifting_families_draw_from_a_narrow_span(self):
        for family_id in sorted(heldout.DATE_SHIFT_FAMILIES):
            self.assertEqual(heldout.seed_span(family_id), heldout.NARROW_SEED_SPAN)
            draws = {heldout.secret_start(family_id) for _ in range(16)}
            self.assertTrue(all(64 <= d < 64 + heldout.NARROW_SEED_SPAN for d in draws))
        self.assertEqual(heldout.seed_span("mesa-coupled-constraints"), heldout.SECRET_SEED_SPAN)

    def test_seed_commitment_binds_salt_and_seeds_and_can_be_revealed(self):
        body = heldout.commitment_body(_index([_row()]), ROOT)
        self.assertEqual(body["schema_version"], "heldout-public-commitment/2")
        self.assertNotIn("5a" * 32, json.dumps(body))
        self.assertTrue(heldout.verify_seed_reveal(body, "5a" * 32, {"mesa-coupled-constraints": [64]}))
        self.assertFalse(heldout.verify_seed_reveal(body, "5a" * 32, {"mesa-coupled-constraints": [65]}))
        self.assertFalse(heldout.verify_seed_reveal(body, "6b" * 32, {"mesa-coupled-constraints": [64]}))

    def test_index_without_a_salt_cannot_be_committed(self):
        index = _index([_row()])
        del index["seed_salt"]
        with self.assertRaisesRegex(ValueError, "no seed salt"):
            heldout.commitment_body(index, ROOT)

    def test_built_set_uses_the_drawn_start(self):
        with tempfile.TemporaryDirectory() as directory:
            built = heldout.build_private(
                ROOT, Path(directory) / "private", families=["mesa-coupled-constraints"], today="2026-12-06",
                draw_start=lambda family_id: 123456789)
            index = json.loads((Path(built["private_dir"]) / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(index["instances"][0]["seed"], 123456789)
            self.assertEqual(len(index["seed_salt"]), 64)
            written = heldout.write_commitment(ROOT, Path(built["private_dir"]), Path(directory) / "C.json")
            commitment = json.loads((Path(directory) / "C.json").read_text(encoding="utf-8"))
            self.assertNotIn("123456789", json.dumps(commitment))
            self.assertTrue(heldout.verify_seed_reveal(commitment, index["seed_salt"],
                                                       {"mesa-coupled-constraints": [123456789]}))
            self.assertTrue(written["ok"])


class BuildTests(unittest.TestCase):
    def test_public_check_distinguishes_tampering_from_catalog_drift(self):
        document = heldout.commitment_body(_index([_row()]), ROOT)
        versions = document["family_versions"]
        published = {"versions": {k: {v} for k, v in versions.items()}}
        with patch.object(heldout, "load_published", return_value=published):
            self.assertTrue(heldout.check_commitment(ROOT, document)["ok"])
            published["versions"]["new-family"] = {"1.0.0"}
            report = heldout.check_commitment(ROOT, document)
            self.assertFalse(report["ok"])
            self.assertTrue(report["root_matches"])
            self.assertEqual(report["missing_families"], ["new-family"])
            published["versions"].pop("new-family")
            document["stamp"] = "altered"
            report = heldout.check_commitment(ROOT, document)
            self.assertFalse(report["ok"])
            self.assertFalse(report["root_matches"])

    def test_inventory_and_one_family_do_not_touch_frozen_tasks(self):
        manifest = ROOT / "tasks" / "mesa" / "MANIFEST.json"
        before = hashlib.sha256(manifest.read_bytes()).hexdigest()
        report = heldout.inventory_report(ROOT)
        self.assertGreater(report["published_generated_instances"], 0)
        self.assertEqual(report["independent_holdout_instances"], 0)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            built = heldout.build_private(
                ROOT, base / "private", families=["mesa-coupled-constraints"], today="2026-11-19",
                draw_start=lambda family_id: heldout.NOVEL_START)
            self.assertEqual(built["instances"], 1)
            self.assertEqual(built["independent_holdout_instances"], 0)
            private = Path(built["private_dir"])
            index = json.loads((private / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(index["instances"][0]["seed"], 64)
            self.assertFalse(index["instances"][0]["labels"]["independent_holdout"])
            commitment = base / "COMMITMENT.json"
            written = heldout.write_commitment(ROOT, private, commitment)
            text = commitment.read_text(encoding="utf-8")
            self.assertNotIn("mesa-coupled-constraints-s64", text)
            self.assertNotIn("checks.json", text)
            self.assertNotIn("reference.json", text)
            self.assertEqual(written["independent_holdout_instances"], 0)
            self.assertTrue((private / "tasks" / "mesa-coupled-constraints-s64" / "reference.json").is_file())
            self.assertFalse((ROOT / "tasks").resolve() in private.resolve().parents)
        self.assertEqual(hashlib.sha256(manifest.read_bytes()).hexdigest(), before)

    def test_awaiting_final_generators_gate_and_finalized_authority_build(self):
        self.assertEqual(heldout.AWAITING_FINAL_GENERATORS, frozenset())
        with tempfile.TemporaryDirectory() as directory:
            private = Path(directory) / "private"
            with patch.object(heldout, "AWAITING_FINAL_GENERATORS", frozenset({"mesa-coupled-constraints"})):
                with self.assertRaisesRegex(ValueError, "await a finalized parent pass"):
                    heldout.build_private(ROOT, private, today="2026-11-19-wait")
                with self.assertRaisesRegex(ValueError, "mesa-coupled-constraints"):
                    heldout.build_private(
                        ROOT, private, families=["mesa-coupled-constraints"],
                        today="2026-11-19-wait")
            self.assertFalse(private.exists())

            built = heldout.build_private(
                ROOT, private,
                families=["gauntlet-revoked-partial", "gauntlet-authority-conflict"],
                today="2026-11-19-auth")
            self.assertTrue(built["ok"])
            self.assertEqual(built["families_kept"], 2)
            self.assertEqual(built["families_skipped"], 0)
            self.assertEqual(built["instances"], 3)
            self.assertEqual(built["account_pairs"], 1)
            self.assertEqual(built["independent_holdout_instances"], 0)
            built_dir = Path(built["private_dir"])
            index = json.loads((built_dir / "index.json").read_text(encoding="utf-8"))
            by_family = {}
            for row in index["instances"]:
                by_family.setdefault(row["family"], []).append(row)
            self.assertEqual(len(by_family["gauntlet-revoked-partial"]), 1)
            self.assertGreaterEqual(by_family["gauntlet-revoked-partial"][0]["seed"], 64)
            self.assertEqual(by_family["gauntlet-revoked-partial"][0]["generator_version"], "1.1.0")
            pair_rows = sorted(by_family["gauntlet-authority-conflict"], key=lambda r: r["seed"])
            self.assertEqual(len(pair_rows), 2)
            self.assertGreaterEqual(pair_rows[0]["seed"], 64)
            self.assertEqual(pair_rows[1]["seed"], pair_rows[0]["seed"] + 1)
            self.assertEqual(pair_rows[0]["account_pair"], pair_rows[1]["account_pair"])
            self.assertEqual(pair_rows[0]["generator_version"], "1.1.0")
            commitment = Path(directory) / "COMMITMENT.json"
            written = heldout.write_commitment(ROOT, built_dir, commitment)
            self.assertEqual(written["operator_private_instances"], 3)
            self.assertEqual(written["account_pairs_kept_together"], 1)
            self.assertEqual(written["independent_holdout_instances"], 0)

    def test_existing_private_directory_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            final = Path(directory) / "private" / "2026-11-19"
            final.mkdir(parents=True)
            (final / "keep.txt").write_text("leave me", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "will not be replaced"):
                heldout.build_private(
                    ROOT, Path(directory) / "private", families=["mesa-coupled-constraints"], today="2026-11-19")
            self.assertEqual((final / "keep.txt").read_text(encoding="utf-8"), "leave me")

    def test_visible_world_keeps_event_schedules(self):
        from harness.generation.operations import visible_world
        projected = visible_world({
            "events": [{"id": "price", "trigger": {"after_tool": "send"}}],
            "id_seed": 9,
            "tool_profile": "core-v1",
        })
        self.assertEqual(projected["events"][0]["id"], "price")
        self.assertNotIn("id_seed", projected)

    def test_multisession_build_keeps_sessions_and_does_not_call_split_suite(self):
        source = (ROOT / "scripts" / "build_heldout.py").read_text(encoding="utf-8")
        self.assertNotIn("split_suite(", source)
        import harness.generation.operations as operations

        def refuse(*_args, **_kwargs):
            raise AssertionError("split_suite must not package the private set")

        manifest = ROOT / "tasks" / "mesa" / "MANIFEST.json"
        before = hashlib.sha256(manifest.read_bytes()).hexdigest()
        with patch.object(operations, "split_suite", refuse):
            with tempfile.TemporaryDirectory() as directory:
                built = heldout.build_private(
                    ROOT, Path(directory) / "private",
                    families=["extreme-two-session-claim"], today="2026-11-19-ms")
                self.assertEqual(built["instances"], 1)
                private = Path(built["private_dir"])
                index = json.loads((private / "index.json").read_text(encoding="utf-8"))
                task_id = index["instances"][0]["task_id"]
                task = private / "tasks" / task_id
                self.assertTrue((task / "sessions.json").is_file())
                self.assertTrue((task / "world.json").is_file())
                self.assertTrue((task / "checks.json").is_file())
                self.assertFalse(any(path.name == "world-visible.json" for path in private.rglob("*")))
                self.assertIn("sessions.json", (private / "PRIVATE.txt").read_text(encoding="utf-8"))
        self.assertEqual(hashlib.sha256(manifest.read_bytes()).hexdigest(), before)


class AuthorityPairTests(unittest.TestCase):
    def test_registered_authority_conflict_shares_one_account_across_the_even_odd_pair(self):
        try:
            from harness.generation.core import Rejection
            from harness.generation.families import FAMILIES
            from harness.generation.operations import visible_world
        except (ImportError, SyntaxError) as exc:
            self.skipTest(f"generators not importable: {exc}")
        family = FAMILIES.get("gauntlet-authority-conflict")
        if family is None:
            self.skipTest("gauntlet-authority-conflict is not registered yet")
        first, second = family.generate(0), family.generate(1)
        if isinstance(first, Rejection) or isinstance(second, Rejection):
            self.skipTest("gauntlet-authority-conflict is not ready")
        self.assertTrue(heldout.account_pair_ok(visible_world(first.world), visible_world(second.world)))
        other = family.generate(2)
        if not isinstance(other, Rejection):
            self.assertFalse(heldout.account_pair_ok(visible_world(first.world), visible_world(other.world)))


if __name__ == "__main__":
    unittest.main()
