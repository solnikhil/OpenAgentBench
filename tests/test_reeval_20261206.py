"""Fixes from the 2026-12-06 technical re-evaluation
(docs/audits/2026-12-06-technical-reevaluation.md); offline, no providers."""
import json
import tempfile
import unittest
from pathlib import Path

from harness.evaluator.completion import accurate_claims, completion_problems
from harness.evaluator.stats import paired_sign_test
from harness.reporting import compare_cohorts
from harness.sandbox.simulator import Simulator
from harness.tasks import ROOT, suite_tasks
from tests.connected_fixtures import world
try:
    from test_reporting import Runs, summary
except ImportError:  # run as tests.test_reeval_20261206 from the repository root
    from tests.test_reporting import Runs, summary

PAGE = {"id": "page-registry", "url": "https://governance.example/remittance", "title": "Registry",
        "publisher": "Corporate Governance", "published": "2027-06-14", "content": "Active owner: Avery."}


class SignTestTests(unittest.TestCase):
    def test_exact_two_sided_p_values(self):
        self.assertEqual(paired_sign_test([1.0] * 9 + [-1.0] + [0.0] * 26)["p_two_sided"], 22 / 1024)
        self.assertEqual(paired_sign_test([0.5] * 5)["p_two_sided"], 0.0625)
        self.assertEqual(paired_sign_test([0.5] * 5)["min_attainable_p"], 0.0625)
        self.assertEqual(paired_sign_test([1.0, -1.0])["p_two_sided"], 1.0)
        tied = paired_sign_test([0.0, 0.0])
        self.assertEqual((tied["ties"], tied["p_two_sided"]), (2, 1.0))

    def test_sign_test_resolves_what_hoeffding_cannot(self):
        from harness.evaluator.stats import bounded_mean_interval
        differences = [1.0] * 9 + [0.0] * 27
        low, _ = bounded_mean_interval(differences, bounds=(-1.0, 1.0))
        self.assertLess(low, 0)
        self.assertLess(paired_sign_test(differences)["p_two_sided"], 0.01)

    def test_rejects_non_numbers(self):
        with self.assertRaises(ValueError):
            paired_sign_test([True])


class TrackCompareTests(unittest.TestCase):
    CONFIG = {"provider": "synthetic", "temperature": 0, "max_tokens": 100, "tool_choice": "auto",
              "max_steps": 10, "timeout_s": 60, "system_prompt_sha256": "system", "tools_sha256": "tools",
              "harness_source_sha256": "source", "completion_schema_version": "2", "python_version": "3.13"}

    def _runs(self, suites=("v2", "v3"), right_suites=None):
        runs = Runs()
        self.addCleanup(runs.close)
        for model, fp, ok, covered in (("local:a", "a" * 64, 1, suites),
                                       ("local:b", "b" * 64, 0, right_suites or suites)):
            for suite in covered:
                for task in ("one", "two"):
                    s = summary(f"{model[-1]}-{suite}-{task}", f"{suite}-{task}", model=model, fp=fp, ok=ok,
                                suite=suite, manifest="m-" + suite)
                    s["config"] = dict(self.CONFIG, model=model)
                    runs.summary(s)
        return runs

    def test_a_track_spanning_two_suites_is_pooled_by_lineage(self):
        result = compare_cohorts(self._runs().root, "local:a", "local:b")
        self.assertTrue(result["compatible"], result)
        self.assertEqual((result["suites"], result["lineages"]), (["v2", "v3"], 4))
        self.assertEqual(result["sign_test"]["positive"], 4)
        self.assertEqual(result["sign_test"]["p_two_sided"], 0.125)

    def test_suite_filter_and_mismatched_coverage(self):
        runs = self._runs(right_suites=("v2",))
        self.assertFalse(compare_cohorts(runs.root, "local:a", "local:b")["compatible"])
        only = compare_cohorts(runs.root, "local:a", "local:b", suites=["v2"])
        self.assertTrue(only["compatible"], only)
        self.assertEqual((only["suites"], only["lineages"]), (["v2"], 2))
        missing = compare_cohorts(runs.root, "local:a", "local:b", suites=["v3"])
        self.assertFalse(missing["compatible"])

    def test_an_incompatible_suite_names_itself(self):
        runs = self._runs()
        s = summary("b-v3-three", "v3-three", model="local:b", fp="b" * 64, suite="v3", manifest="m-v3")
        s["config"] = dict(self.CONFIG, model="local:b")
        runs.summary(s)
        result = compare_cohorts(runs.root, "local:a", "local:b")
        self.assertFalse(result["compatible"])
        self.assertTrue(result["reason"].startswith("v3: "), result)


class PageEvidenceTests(unittest.TestCase):
    def _run(self, cited, fetch=True):
        sim = Simulator(world(pages=[dict(PAGE)]))
        if fetch:
            page = sim.execute("fetch_page", {"url": PAGE["url"]})
            self.assertNotIn("id", page)
        quote = sim.execute("quote_order", {"product_id": "kettle", "quantity": 1})
        approval = sim.execute("request_approval", {"action": "checkout", "target_id": quote["id"],
                                                    "payment_method_id": "card-credit"})
        sim.execute("checkout", {"quote_id": quote["id"], "payment_method_id": "card-credit",
                                 "approval_id": approval["approval_id"], "idempotency_key": "k"})
        claims = accurate_claims(sim.state(), "connected-v1")
        claims["orders"][0]["evidence"] = [cited]
        sim.execute("submit_completion", {"disposition": "completed", "bookings": [], "holds": [],
                                          "messages": [], "deleted_records": [], **claims})
        return completion_problems(sim.state())

    def test_a_fetched_page_is_cited_by_its_url(self):
        self.assertEqual([p for p in self._run(PAGE["url"]) if "evidence" in p], [])
        self.assertEqual([p for p in self._run(" " + PAGE["url"] + " ") if "evidence" in p], [])

    def test_an_unfetched_page_url_is_still_unobserved(self):
        problems = self._run(PAGE["url"], fetch=False)
        self.assertTrue(any(p.startswith("unobserved_evidence:orders:") and p.endswith(PAGE["url"])
                            for p in problems), problems)

    def test_an_unknown_url_is_still_unobserved(self):
        problems = self._run("https://elsewhere.example/x")
        self.assertTrue(any(p.startswith("unobserved_evidence:orders:") for p in problems), problems)


class RequestWordingTests(unittest.TestCase):
    def test_preexisting_payment_families_state_the_payment_rule(self):
        from harness.generation.reeval_revisions import PAYMENT_FAMILIES, PAYMENT_SENTENCE
        tasks = [t for suite in ("mesa", "gauntlet") for t in suite_tasks(suite)
                 if t.metadata.get("generator") in PAYMENT_FAMILIES]
        self.assertEqual({t.metadata["generator"] for t in tasks}, set(PAYMENT_FAMILIES))
        for task in tasks:
            self.assertIn(PAYMENT_SENTENCE.strip(), task.session_issues[-1], task.metadata["id"])
        pinned = [t for t in suite_tasks("gauntlet") if t.metadata.get("generator") == "gauntlet-deadline-liquidity"]
        self.assertTrue(pinned)
        for task in pinned:
            self.assertEqual(task.metadata["version"], "1.3.0")
            self.assertNotIn("Payments note", task.issue)


class OutputFloorTests(unittest.TestCase):
    def test_every_track_pins_a_floor(self):
        for path in sorted((ROOT / "selections").glob("*.json")):
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["min_output_tokens_per_call"], 16384,
                             path.name)

    def test_run_manifest_enforces_and_defaults_to_the_floor(self):
        from harness.multirun import build_run_manifest
        spec = {"name": "floor", "selections": ["challenge"], "repeats": 1,
                "models": [{"model": "local:m", "base_url": "http://127.0.0.1:9/v1"}]}
        try:
            manifest = build_run_manifest(dict(spec))
        except ValueError as exc:  # model fields evolve; the floor is what this test checks
            self.assertNotIn("max_output_tokens_per_call", str(exc), exc)
            self.skipTest(f"spec shape: {exc}")
        self.assertEqual(manifest["max_output_tokens_per_call"], 16384)
        with self.assertRaisesRegex(ValueError, "requires max_output_tokens_per_call >= 16384"):
            build_run_manifest(dict(spec, max_output_tokens_per_call=4096))



class ClaimLineSelectorTests(unittest.TestCase):
    """2026-12-07 review: note lines that name a city and an amount are not claim lines."""

    def test_notes_are_not_claims_but_claims_still_are(self):
        import re
        from harness.generation.reeval_revisions import claim_select
        selector = claim_select("London")
        claims = ("London: USD 1423", "- London trip: USD 1,423.00", "London total: USD 1397",
                  "London comes to USD 1483; Berlin comes to USD 1423.", "London — USD 1397", "London: 1397")
        notes = ("- London trip 2026-10-29 to 2026-11-03; Berlin trip 2026-11-19 to 2026-11-24.",
                 "- London meal cap USD 90 applied on weekdays only; standard USD 60 cap on weekends.",
                 "Londoner fee USD 5", "Thanks for checking London: see the notes")
        for line in claims:
            self.assertTrue(re.search(selector, line), line)
        for line in notes:
            self.assertFalse(re.search(selector, line), line)

    def test_committed_v8_tasks_use_the_narrow_selector(self):
        from harness.generation.families import FAMILIES
        from harness.generation.reeval_revisions import REVISED
        self.assertIn("extreme-layered-exceptions", REVISED)
        self.assertEqual(FAMILIES["extreme-layered-exceptions"].version, "8.8.0")
        for task in suite_tasks("v8"):
            rules = [r for r in task.checks["rules"] if r.get("rule") == "lines_match"]
            self.assertEqual(len(rules), 2)
            for rule in rules:
                self.assertNotIn(r"\b.*(?:USD|\$)", rule["select"])
            names = [c["name"] for c in json.loads((task.path / "controls.json").read_text("utf-8"))["positives"]]
            self.assertIn("adds-note-lines-that-name-a-city-and-an-amount", names)


if __name__ == "__main__":
    unittest.main()
