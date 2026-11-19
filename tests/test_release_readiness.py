"""Unit tests for the offline release-readiness gate checker."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_release_readiness", ROOT / "scripts" / "check_release_readiness.py"
)
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)


class ReleaseReadinessTests(unittest.TestCase):
    def test_inventory_and_selections_pass_on_repo(self):
        inv = checker.check_inventory(ROOT)
        self.assertTrue(inv["ok"], inv)
        self.assertEqual(inv["suites"], 14)
        self.assertEqual(inv["tasks"], 151)
        self.assertEqual(inv["generated"], 141)
        self.assertEqual(inv["hand_authored"], 10)
        sel = checker.check_selections(ROOT)
        self.assertTrue(sel["ok"], sel)
        self.assertEqual(len(sel["selections"]), 6)

    def test_scan_passes_on_repo(self):
        scan = checker.scan_tracked_files(ROOT)
        self.assertTrue(scan["ok"], scan)
        self.assertEqual(scan["secret_hits"], [])
        self.assertEqual(scan["personal_path_hits"], [])

    def test_scan_flags_secrets_and_personal_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "leak.txt").write_text(
                "token=ghp_1234567890abcdefghij1234\n"
                "path=C:\\Users\\Alice\\secret\\file.txt\n"
                "wsl=/mnt/c/Users/Alice/repo\n"
                "linux=/home/alice/work\n",
                encoding="utf-8",
            )
            result = checker.scan_tracked_files(base)
            self.assertFalse(result["ok"])
            self.assertEqual([h["kind"] for h in result["secret_hits"]], ["github_pat"])
            kinds = {h["kind"] for h in result["personal_path_hits"]}
            self.assertEqual(kinds, {"windows_user_path", "wsl_user_path", "linux_home_user_path"})

    def test_heldout_commitment_check_reports_fields(self):
        hc = checker.check_heldout_commitment(ROOT)
        self.assertTrue(hc["present"])
        self.assertEqual(hc["independent_holdout_instances"], 0)
        self.assertIsInstance(hc["generator_tree_in_sync"], bool)


if __name__ == "__main__":
    unittest.main()
