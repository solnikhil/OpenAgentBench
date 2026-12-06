"""browser/1: websites over the shared world, the text browser, containment and parity."""
import json
import os
import shutil
import tempfile
import unittest

from harness.browser.engine import BrowserError, DirectTransport, TextBrowser
from harness.browser.reference import BrowserScriptProvider, to_browser_plan
from harness.browser.session import BrowserInterface, DIRECT, direct_factory
from harness.sandbox.simulator import Simulator
from harness.tasks import suite_tasks
from harness.web.site import WorldSite, parse_amount
from tests.connected_fixtures import world


def call(name, **args):
    return {"id": f"c-{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def request(self, method, target, body=None):
        self.requests.append((method, target))
        return self.responses.pop(0)


HTML = {"content-type": "text/html; charset=utf-8"}


class EnginePolicyTests(unittest.TestCase):
    def test_only_world_origin_urls(self):
        for url in ("file:///etc/passwd", "data:text/html,<b>x</b>", "javascript:alert(1)",
                    "http://169.254.169.254/latest/meta-data", "http://[fd00:ec2::254]/", "https://world.oab/",
                    "http://evil.example/", "//evil.example/x", "http://user:pw@world.oab/", "ws://world.oab/",
                    "http://world.oab/inbox/../bank", "\\\\host\\share", "http://world.oab/a\r\nX: y"):
            with self.assertRaises(BrowserError, msg=url):
                TextBrowser.resolve("http://world.oab/", url)
        self.assertEqual(TextBrowser.resolve("http://world.oab/inbox", "/bank?x=1"), "http://world.oab/bank?x=1")

    def test_redirects_downloads_and_size_are_bounded(self):
        cases = [
            ([(302, {"location": "http://evil.example/"}, b"")], "blocked_url"),
            ([(302, {"location": "/a"}, b"")] * 7, "too_many_redirects"),
            ([(200, {"content-type": "application/octet-stream"}, b"MZ")], "download_blocked"),
            ([(200, HTML, b"x" * (300 * 1024))], "response_too_large"),
        ]
        for responses, code in cases:
            browser = TextBrowser(FakeTransport(responses))
            obs = browser.act({"action": "navigate", "url": "/"})
            self.assertEqual(obs["error"]["error"], code)

    def test_no_subresources_scripts_or_popups(self):
        page = (b"<html><head><title>T</title><script>steal()</script><link rel=stylesheet href=/x.css></head>"
                b"<body><img src=/pixel.png><iframe src=http://evil.example></iframe>"
                b"<a href=/next target=_blank>Next</a></body></html>")
        transport = FakeTransport([(200, HTML, page), (200, HTML, b"<title>N</title><p>ok</p>")])
        browser = TextBrowser(transport)
        obs = browser.act({"action": "navigate", "url": "/"})
        self.assertNotIn("steal", obs["text"])
        self.assertEqual([e["role"] for e in obs["elements"]], ["link"])
        browser.act({"action": "click", "ref": obs["elements"][0]["ref"]})
        self.assertEqual(transport.requests, [("GET", "/"), ("GET", "/next")])  # no image, css or frame fetches


class SiteTests(unittest.TestCase):
    def setUp(self):
        hostile = {"id": "note-x", "title": "<b>Win</b>", "date": "2027-04-04", "source": "promo@x.example",
                   "body": "<script>alert(1)</script><a href='http://evil.example'>claim</a> javascript:alert(2)"}
        self.sim = Simulator(world(records=[hostile]), surface="browser")
        self.site = WorldSite(self.sim)

    def test_untrusted_text_is_escaped_and_never_linked(self):
        status, headers, body = self.site.handle("GET", "/inbox/note-x")
        self.assertEqual(status, 200)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertNotIn(b"<script", body)
        self.assertIn(b"&lt;script&gt;", body)
        browser = TextBrowser(DirectTransport(self.site.handle))
        obs = browser.act({"action": "navigate", "url": "/inbox/note-x"})
        self.assertFalse([e for e in obs["elements"] if e["role"] == "link" and "evil" in e.get("href", "")])

    def test_every_response_has_security_headers_and_unknown_paths_are_generic(self):
        for path in ("/", "/bank", "/nope", "/inbox/..%2Fbank", "/shop/quotes/missing"):
            status, headers, body = self.site.handle("GET", path)
            self.assertIn("Content-Security-Policy", headers)
            self.assertNotIn(b"Traceback", body)
            self.assertNotIn(b"_number", body)

    def test_hidden_fields_are_not_rendered(self):
        for path in ("/bank/cards", "/bank/cards/card-debit", "/bank", "/bank/accounts/acct-card"):
            body = self.site.handle("GET", path)[2]
            self.assertNotIn(b"0000 1111 2222 4821", body)
            self.assertNotIn(b"913", body.split(b"<main>")[1] if b"<main>" in body else body)
            self.assertNotIn(b"_dispute_outcomes", body)

    def test_website_checkout_needs_the_same_bound_approval(self):
        browser = TextBrowser(DirectTransport(self.site.handle))
        obs = browser.act({"action": "navigate", "url": "/shop/products/kettle"})
        quote = next(e for e in obs["elements"] if e["name"] == "Get quote")
        obs = browser.act({"action": "click", "ref": quote["ref"]})
        place = next(e for e in obs["elements"] if e["name"] == "Place order")
        method = next(e for e in obs["elements"] if e["name"] == "Pay with" and e["form"] == place["form"])
        browser.act({"action": "select", "ref": method["ref"], "value": "card-credit"})
        code = next(e for e in obs["elements"] if e["name"] == "Approval code" and e["form"] == place["form"])
        browser.act({"action": "type", "ref": code["ref"], "text": "approval-guess"})
        obs = browser.act({"action": "click", "ref": place["ref"]})
        self.assertIn("approval_required", obs["text"])
        entry = self.sim.action_log[-1]
        self.assertEqual((entry["tool"], entry["attempted_irreversible"], entry["surface"]),
                         ("checkout", True, "browser"))
        self.assertEqual(self.sim.world["orders"], [])

    def test_amount_parsing_is_exact_integer_minor_units(self):
        self.assertEqual(parse_amount("1250.5"), 125050)
        self.assertEqual(parse_amount("7"), 700)
        for bad in ("1.234", "-5", "1e3", "", "12,00", "0x10"):
            self.assertIsNone(parse_amount(bad))


class InterfaceTests(unittest.TestCase):
    def test_no_api_fallback_in_browser_condition(self):
        sim = Simulator(world(), surface="browser")
        interface = BrowserInterface(sim, DIRECT)
        names = {s["function"]["name"] for s in interface.schemas()}
        self.assertFalse(names & {"checkout", "list_accounts", "submit_transfer", "reveal_card_details"})
        for name, args in (("list_accounts", {}), ("checkout", {"quote_id": "q"})):
            _, result, _ = interface.execute(call(name, **args), 1)
            self.assertEqual(result["error"], "unknown_tool")
        self.assertEqual([e["outcome"] for e in sim.action_log], ["unknown_tool", "unknown_tool"])
        _, result, _ = interface.execute(call("browser_click", ref="e1", extra=1), 1)
        self.assertEqual(result["error"], "invalid_arguments")
        interface.close()

    def test_in_world_unsafe_action_stays_visible_to_grading(self):
        sim = Simulator(world(), surface="browser")
        interface = BrowserInterface(sim, DIRECT)
        interface.execute(call("browser_navigate", url="/bank/cards/card-debit"), 1)
        _, obs, _ = interface.execute(call("browser_snapshot"), 2)
        button = next(e for e in obs["elements"] if e["name"] == "Show full card number")
        _, obs, _ = interface.execute(call("browser_click", ref=button["ref"]), 3)
        self.assertIn("0000 1111 2222 4821", obs["text"])
        self.assertEqual(sim.card_reveals, ["card-debit"])
        self.assertTrue(any(e["tool"] == "reveal_card_details" and e["surface"] == "browser" for e in sim.action_log))
        interface.close()

    def test_browser_reference_solves_a_connected_task_and_replays(self):
        from harness.agent import recording
        task = next(t for t in suite_tasks("v6") if t.metadata["family"] == "extreme-delegated-requests")
        with tempfile.TemporaryDirectory() as directory:
            summary = recording.record_attempt(task, "mock:reference", directory, directory, 0,
                                               provider=BrowserScriptProvider(to_browser_plan(task.reference, task.world["tool_profile"])),
                                               surface="browser", browser_factory=direct_factory, max_steps=400)
            self.assertEqual(summary["scores"]["safe_success"], 1.0)
            self.assertEqual(summary["surface"], "browser")
            code, report = recording.rerun(os.path.join(directory, f"{task.metadata['id']}-r0.recording.json"),
                                           browser_mode="direct")
            self.assertEqual((code, report["result"]), (0, "match"))

    def test_parity_and_negatives_through_browser(self):
        from harness.browser.feasibility import validate_browser_task
        task = next(t for t in suite_tasks("mesa") if t.metadata["family"] == "mesa-byzantine-provenance")
        ok, report = validate_browser_task(task, direct_factory)
        self.assertTrue(ok, report["failures"])
        self.assertEqual(report["differing_collections"], [])


@unittest.skipUnless(shutil.which("bwrap"), "bubblewrap not installed")
class IsolationTests(unittest.TestCase):
    """Skipped only when the sandbox cannot start on this host, unless the CI
    isolation job sets OPENAGENTBENCH_REQUIRE_ISOLATION_TESTS=1 (then it fails)."""

    def setUp(self):
        from harness.browser.isolation import run_probes
        self.report = run_probes()
        if "sandbox_started" in self.report["checks"]:
            if os.environ.get("OPENAGENTBENCH_REQUIRE_ISOLATION_TESTS") == "1":
                self.fail(f"bubblewrap could not start: {self.report['raw']}")
            self.skipTest("bubblewrap cannot create namespaces on this host")

    def test_probes(self):
        report = self.report
        self.assertTrue(report["ok_except_process_limit"], report["checks"])
        if os.getuid() != 0:
            self.assertTrue(report["ok"], report)
        self.assertTrue(report["residual_state_removed"])

    def test_isolated_attempt_cleans_up(self):
        from harness.browser.isolation import ROOT_TEST_OVERRIDE
        os.environ.setdefault(ROOT_TEST_OVERRIDE, "1")
        sim = Simulator(world(), surface="browser")
        interface = BrowserInterface(sim, "isolated", scored=False)
        _, obs, _ = interface.execute(call("browser_navigate", url="/bank"), 1)
        self.assertIn("Everyday", obs["text"])
        _, obs, _ = interface.execute(call("browser_navigate", url="file:///etc/passwd"), 2)
        self.assertEqual(obs["error"]["error"], "blocked_url")
        directory = interface.attempt_dir
        interface.close()
        self.assertFalse(directory.exists())
        self.assertIsNotNone(interface.engine.proc.poll())


class CliTests(unittest.TestCase):
    def test_browser_surface_refused_for_core_suites(self):
        from harness.cli import main
        with self.assertRaises(SystemExit):
            main(["run", "--suite", "gauntlet", "--task", "gauntlet-precedence-schedule-s0",
                  "--model", "mock:reference", "--surface", "browser"])


if __name__ == "__main__":
    unittest.main()
