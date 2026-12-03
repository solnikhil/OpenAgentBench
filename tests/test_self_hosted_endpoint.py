"""Self-hosted OpenAI-compatible endpoints (a Colab tunnel in front of vLLM): URL, model and token from env."""
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from harness.agent.providers import LocalProvider
from harness.multirun import build_run_manifest, endpoint_ready, endpoint_url, execute_run_manifest

TOKEN = "colab-test-token-1234567890"
MODEL = "Qwen/Qwen-test-7B-Instruct"


class _Endpoint:
    """A loopback vLLM-like server that checks the bearer token and can be taken down."""

    def __init__(self):
        self.requests, self.unauthorized, self.up = 0, 0, True
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return None

            def _send(self, code, body):
                data = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _authorized(self):
                if self.headers.get("Authorization") != "Bearer " + TOKEN:
                    endpoint.unauthorized += 1
                    self._send(401, {"error": "unauthorized"})
                    return False
                return True

            def do_GET(self):  # noqa: N802
                if not endpoint.up:
                    self._send(502, {"error": "tunnel offline"})
                elif self._authorized():
                    self._send(200, {"data": [{"id": MODEL}]})

            def do_POST(self):  # noqa: N802
                self.rfile.read(int(self.headers["Content-Length"]))
                if not endpoint.up:
                    self._send(502, {"error": "tunnel offline"})
                    return
                if not self._authorized():
                    return
                endpoint.requests += 1
                self._send(200, {"model": MODEL, "choices": [{"message": {"role": "assistant", "content": "Done."},
                                                              "finish_reason": "stop"}],
                                 "usage": {"prompt_tokens": 50, "completion_tokens": 5}})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


SPEC = {"name": "colab-dry-run", "selections": ["selections/endurance.json"], "repeats": 1,
        "framing": "neutral", "timeout_s": 60, "call_timeout_s": 30, "provider_retries": 1,
        "max_output_tokens_per_call": 128, "record": False,
        "models": [{"label": "colab", "provider": "local", "model_env": "OAB_TEST_MODEL",
                    "base_url_env": "OAB_TEST_BASE_URL", "api_key_env": "OAB_TEST_TOKEN",
                    "input_per_mtok": 0.0, "output_per_mtok": 0.0}]}


class SelfHostedEndpointTests(unittest.TestCase):
    def setUp(self):
        self.endpoint = _Endpoint()
        self.addCleanup(self.endpoint.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = {"OAB_TEST_BASE_URL": self.endpoint.url, "OAB_TEST_MODEL": MODEL, "OAB_TEST_TOKEN": TOKEN}

    def test_manifest_records_variable_names_and_the_model_but_not_url_or_token(self):
        with mock.patch.dict(os.environ, self.env):
            manifest = build_run_manifest(SPEC)
        [model] = manifest["models"]
        self.assertEqual(model["model"], MODEL)
        self.assertIsNone(model["base_url"])
        self.assertEqual((model["base_url_env"], model["api_key_env"]), ("OAB_TEST_BASE_URL", "OAB_TEST_TOKEN"))
        text = json.dumps(manifest)
        self.assertNotIn(self.endpoint.url, text)
        self.assertNotIn(TOKEN, text)

    def test_missing_variables_are_refused(self):
        with mock.patch.dict(os.environ, {"OAB_TEST_BASE_URL": self.endpoint.url}, clear=False):
            os.environ.pop("OAB_TEST_MODEL", None)
            with self.assertRaises(ValueError):
                build_run_manifest(SPEC)
        with self.assertRaises(ValueError):
            endpoint_url({"base_url_env": "OAB_TEST_UNSET_URL", "base_url": None})
        bad = json.loads(json.dumps(SPEC))
        bad["models"][0]["base_url"] = "http://example.invalid/v1"
        with mock.patch.dict(os.environ, self.env), self.assertRaises(ValueError):
            build_run_manifest(bad)

    def test_private_endpoint_host_never_reaches_the_run_config(self):
        provider = LocalProvider(MODEL, self.endpoint.url, private_endpoint=True)
        self.assertEqual(provider.describe()["base_url_host"], "private-endpoint")
        self.assertIsNone(provider.describe()["base_url_port"])

    def test_readiness_check_uses_the_token_and_backs_off_when_down(self):
        sleeps = []
        with mock.patch.dict(os.environ, self.env):
            self.assertTrue(endpoint_ready(self.endpoint.url, "OAB_TEST_TOKEN", sleep=sleeps.append))
            self.assertEqual(sleeps, [])
            self.endpoint.up = False
            self.assertFalse(endpoint_ready(self.endpoint.url, "OAB_TEST_TOKEN", waits=(1, 2), sleep=sleeps.append))
        self.assertEqual(sleeps, [1, 2])
        self.assertEqual(self.endpoint.unauthorized, 0)

    def test_dry_run_stops_cleanly_when_the_tunnel_drops_and_resumes(self):
        out = Path(self.tmp.name) / "runs"
        calls = {"n": 0}
        real_ready = endpoint_ready

        def flaky_ready(url, key_env):
            calls["n"] += 1
            if calls["n"] == 2:
                self.endpoint.up = False  # the tunnel drops before the second attempt
            return real_ready(url, key_env, waits=(), sleep=lambda s: None)

        with mock.patch.dict(os.environ, self.env), mock.patch("harness.agent.loop.time.sleep"), \
                mock.patch("harness.multirun.endpoint_ready", side_effect=flaky_ready):
            manifest = build_run_manifest(SPEC)
            first = execute_run_manifest(manifest, out)
        self.assertEqual(first["endpoint_unavailable_models"], ["colab"])
        self.assertFalse(first["all_completed"])
        batch = json.loads(next(out.rglob("batch.json")).read_text(encoding="utf-8"))
        self.assertEqual(batch["stop_reason"], "endpoint_unavailable")
        self.assertTrue(any(a.get("reason") == "endpoint_unavailable" for a in batch["attempts"]))
        self.assertFalse(any(a.get("status") == "provider_error" for a in batch["attempts"]))

        self.endpoint.up = True
        with mock.patch.dict(os.environ, self.env), mock.patch("harness.agent.loop.time.sleep"):
            second = execute_run_manifest(manifest, out, resume=True)
        self.assertTrue(second["all_completed"])
        self.assertEqual(second["endpoint_unavailable_models"], [])
        # Neither the tunnel URL, its host:port nor the token appears in any artifact.
        host_port = self.endpoint.url.split("//", 1)[1].split("/", 1)[0]
        for path in out.rglob("*"):
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="ignore")
                self.assertNotIn(TOKEN, text, path)
                self.assertNotIn(host_port, text, path)


class SlotOrderTests(unittest.TestCase):
    def test_group_first_order_is_recorded_and_validated(self):
        spec = {"selections": ["selections/endurance.json"], "slot_order": "group-first",
                "models": [{"provider": "mock", "model": "reference"}]}
        self.assertEqual(build_run_manifest(spec)["slot_order"], "group-first")
        default = build_run_manifest({**spec, "slot_order": "model-first"})
        self.assertNotIn("slot_order", default)
        with self.assertRaises(ValueError):
            build_run_manifest({**spec, "slot_order": "random"})


if __name__ == "__main__":
    unittest.main()
