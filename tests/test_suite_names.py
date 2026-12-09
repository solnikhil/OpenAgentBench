import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from harness.cli import main
from harness.suite_names import PUBLIC_NAMES, canonical_suite, display_suite
from harness.tasks import ROOT


class SuiteNames(unittest.TestCase):
    def test_names_are_unique_and_round_trip(self):
        self.assertEqual(len(set(PUBLIC_NAMES.values())), 8)
        for canonical, public in PUBLIC_NAMES.items():
            self.assertEqual(canonical_suite(public), canonical)
            self.assertEqual(canonical_suite(canonical), canonical)
            self.assertEqual(display_suite(canonical), public)
            self.assertEqual(display_suite(public), public)
        self.assertEqual(canonical_suite("custom-suite"), "custom-suite")
        self.assertIsNone(canonical_suite(None))

    def test_generation_verification_uses_canonical_directory(self):
        for name in ("audit-and-authority", "v6"):
            with patch("harness.generation.cli.verify_generated", return_value={"ok": True}) as verify:
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(main(["verify-generated", "--suite", name]), 0)
                verify.assert_called_once_with(ROOT / "tasks" / "v6")

    def test_custom_suite_passes_through(self):
        with patch("harness.generation.cli.verify_generated", return_value={"ok": True}) as verify:
            with redirect_stdout(io.StringIO()):
                main(["verify-generated", "--suite", "custom-suite"])
            verify.assert_called_once_with(ROOT / "tasks" / "custom-suite")

    def test_listing(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["suites"]), 0)
        self.assertIn("audit-and-authority", output.getvalue())
        self.assertEqual(len(output.getvalue().splitlines()), 8)
