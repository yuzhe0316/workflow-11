"""Run with python scripts/verify_models.py. No real API keys or external network."""
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.control_store import ControlStore
from workflow.engine import ROLE_LABELS
from workflow.model_discovery import matching_service
from workflow.model_hub import ModelHub, WEB_ROLES
from workflow.provider import DeepSeekProvider, DemoProvider, ProviderError, supports_web_generation


KEY = "local-fixture-credential"


class MockChat(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        self.send_error(400)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path, self.headers.get("Authorization"), body))
        self.server.last_key = self.headers.get("x-api-key")
        self.server.last_version = self.headers.get("anthropic-version")
        model = body["model"]
        if model == "cross-origin":
            self.send_response(302)
            self.send_header("Location", self.server.redirect_url)
            self.end_headers()
            return
        if model in ("redirect", "denied"):
            self.send_response(307 if model == "redirect" else 401)
            self.send_header("Location", "/other")
            self.end_headers()
            self.wfile.write(KEY.encode())
            return
        content = {
            "negative": '{"ok":false}',
            "bad-json": "no valid result",
            "echo": json.dumps({"answer": KEY}),
        }.get(model, '{"ok":true,"answer":"mock reply"}')
        if self.path.endswith("/messages"):
            result = {
                "model": model,
                "content": [{"type": "thinking", "thinking": "never expose reasoning"},
                            {"type": "text", "text": content[:4]},
                            {"type": "text", "text": content[4:]}],
                "stop_reason": {"truncated": "max_tokens", "refusal": "refusal"}.get(model, "end_turn"),
                "usage": {"input_tokens": 4, "output_tokens": 3, "cache_creation_input_tokens": 1,
                          "cache_read_input_tokens": 7},
            }
        else:
            result = {
                "model": model,
                "choices": [{"message": {"content": content, "reasoning_content": "do not expose"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            }
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Ignore proxy environment and OS proxy settings for the loopback fixture.
        env = patch.dict(os.environ, {"NO_PROXY": "*", "no_proxy": "*", "DEEPSEEK_API_KEY": "unused-environment"})
        env.start()
        cls.addClassCleanup(env.stop)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockChat)
        cls.addClassCleanup(cls.server.server_close)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/v1"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = ControlStore(Path(directory.name) / "runs.db")
        self.hub = ModelHub(self.store, DemoProvider())
        self.server.requests = []

    def action(self, action, **fields):
        result = self.hub.action(dict(action=action, **fields))
        self.assertNotIn(KEY, json.dumps(result))
        return result

    def save(self, model, **fields):
        return self.action("save", name="测试接口", model=model, url=self.url, **fields)["services"][-1]["id"]

    def test_probe_storage_and_address_change(self):
        test = self.action("probe", name="本地", model="check", key=KEY, url=self.url)
        self.assertFalse(test["services"])
        self.assertEqual(test["test"]["model"], "check")
        endpoint, auth, body = self.server.requests[-1]
        self.assertEqual(endpoint, "/v1/chat/completions")
        self.assertEqual(auth, "Bearer " + KEY)
        self.assertNotIn(KEY, json.dumps(body))
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertNotIn("thinking", body)
        service = self.save("small", key=KEY)
        self.action("save", id=service, name="改名", key="", json_mode=False)
        self.action("probe", id=service)
        self.assertEqual(self.server.requests[-1][1], "Bearer " + KEY)
        self.assertNotIn("response_format", self.server.requests[-1][2])
        self.assertTrue(ModelHub(ControlStore(self.store.project_path), DemoProvider()).public()["services"][0]["has_key"])
        if os.name == "nt":
            self.assertNotIn(KEY.encode(), self.store.path.read_bytes())
        for action in ("save", "probe"):
            with self.assertRaises(ValueError):
                self.action(action, id=service, url=self.url + "/other")
        self.assertEqual(len(self.server.requests), 2)
        self.action("save", id=service, url=self.url + "/chat/completions", clear_key=True)
        self.action("probe", id=service)
        self.assertEqual(self.server.requests[-1][:2], (endpoint, None))
        self.assertFalse(self.hub.public()["services"][0]["has_key"])

    def test_role_routing_and_consult(self):
        default = self.save("primary", make_default=True)
        alternate = self.save("alternate")
        self.assertTrue(supports_web_generation(self.hub))
        for seat in ("planning.pm", "review.product", "coding.logic", "legacy.user"):
            self.action("bind", id=seat, service=alternate, prompt="custom direction")
        self.assertEqual(len(WEB_ROLES), 18)
        for seat in WEB_ROLES:
            node, role = seat.split(".")
            result = self.hub.generate(role, "工作", {"kind": "web_project", "node": node}, "balanced")
            self.assertEqual(result["model"], "alternate" if seat in
                             ("planning.pm", "review.product", "coding.logic") else "primary")
        for role in ROLE_LABELS:
            result = self.hub.generate(role, "任务", {"kind": "evaluation"}, "strong")
            self.assertEqual(result["model"], "alternate" if role == "user" else "primary")
        repair = self.hub.generate("logic", "修正", {"kind": "web_project", "node": "review"}, "balanced")
        self.assertEqual(repair["model"], "alternate")
        response = self.hub.generate("planning.pm", "回答", {"kind": "consult"}, "balanced")
        self.assertEqual(response["data"]["answer"], "mock reply")
        self.assertEqual(response["model"], "alternate")
        self.assertNotIn("do not expose", str(response))
        self.assertIn("custom direction", self.server.requests[-1][2]["messages"][0]["content"])
        with self.assertRaises(ValueError):
            self.action("delete", id=alternate)
        self.action("toggle", id=alternate, enabled=False)
        self.assertFalse(self.hub.custom_ready)
        with self.assertRaises(ProviderError):
            self.hub.generate("planning.pm", "", {"kind": "consult"}, "balanced")
        restored = self.action("assign_all", id=default)
        self.assertTrue(restored["custom_ready"])
        self.assertTrue(all(not item["service"] for item in restored["roles"]))
        self.assertTrue(any(item["prompt"] for item in restored["roles"]))
        self.action("delete", id=alternate)
        self.action("default", id="")
        self.action("delete", id=default)
        self.assertFalse(self.hub.custom_ready)

    def test_messages_native_probe_and_routing(self):
        for url in (self.url.removesuffix("/v1"), self.url + "/", self.url + "/messages"):
            result = self.action("probe", name="Claude", model="claude-test", url=url, protocol="anthropic", key=KEY)
            self.assertFalse(result["services"])
            endpoint, auth, body = self.server.requests[-1]
            self.assertEqual(endpoint, "/v1/messages")
            self.assertIsNone(auth)
            self.assertEqual(self.server.last_key, KEY)
            self.assertEqual(self.server.last_version, "2023-06-01")
            self.assertNotIn("response_format", body)
            self.assertNotIn(KEY, str(body))
            self.assertIn("json", body["system"])
            self.assertEqual([m["role"] for m in body["messages"]], ["user"])
            self.assertIsInstance(body["max_tokens"], int)
        self.save("base", make_default=True)
        model_id = self.save("claude-test", protocol="anthropic", key=KEY)
        stored = self.action("save", id=model_id, name="Claude 测试")["services"][-1]
        self.assertEqual(stored["protocol"], "anthropic")
        self.assertFalse(stored["json_mode"])
        self.action("bind", id="planning.pm", service=model_id, prompt="review this")
        answer = self.hub.generate("pm", "开始", {"kind": "web_project", "node": "planning"}, "strong")
        self.assertIn("review this", self.server.requests[-1][2]["system"])
        self.assertEqual(answer["data"]["answer"], "mock reply")
        self.assertNotIn("never expose", str(answer))
        self.assertEqual(answer["usage"]["total_tokens"], 15)
        self.assertEqual(answer["usage"]["prompt_cache_hit_tokens"], 7)
        self.assertIsNone(answer["usage"]["estimated_cost_usd"])
        self.hub.generate("scheduler", "开始", {"kind": "web_project", "node": "planning"}, "strong")
        self.assertEqual(self.server.requests[-1][0], "/v1/chat/completions")
        self.assertIsNone(self.server.last_key)

    def test_legacy_protocol_and_credential_isolation(self):
        identifier = self.save("shared", key=KEY)
        self.store.update(lambda state: state["models"]["services"][0].pop("protocol"))
        old, = self.hub.public()["services"]
        self.assertEqual(old["protocol"], "openai")
        self.assertIsNone(matching_service([old], {**old, "protocol": "anthropic"}))
        for action in ("save", "probe"):
            for fields in ({"protocol": "anthropic"}, {"protocol": "other", "key": KEY},
                           {"protocol": "anthropic", "url": self.url + "/chat/completions", "key": KEY},
                           {"protocol": "openai", "url": self.url + "/messages", "key": KEY}):
                with self.assertRaises(ValueError):
                    self.action(action, id=identifier, **fields)
        self.assertFalse(self.server.requests)
        self.action("probe", id=identifier)
        self.assertEqual(self.server.requests[-1][1], "Bearer " + KEY)
        self.action("save", id=identifier, protocol="anthropic", key="replacement")
        self.action("probe", id=identifier)
        self.assertEqual(self.server.last_key, "replacement")
        self.assertIsNone(self.server.requests[-1][1])
        with self.assertRaises(ValueError):
            self.action("probe", id=identifier, protocol="openai")
        self.action("save", id=identifier, protocol="openai", clear_key=True)
        self.action("probe", id=identifier)
        self.assertIsNone(self.server.requests[-1][1])
        self.assertIsNone(self.server.last_key)

    def test_cloud_request_formats_offline(self):
        for url, model, token_field, role in (
                ("https://api.openai.com/v1", "gpt-5.4", "max_completion_tokens", "developer"),
                ("https://api.openai.com/v1/chat/completions", "gpt-4o", "max_completion_tokens", "system"),
                ("https://api.openai.com/v1", "o3-mini", "max_completion_tokens", "developer"),
                ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-test", "max_tokens", "system"),
                ("https://api.deepseek.com", "deepseek-test", "max_tokens", "system")):
            envelope = {"choices": [{"message": {"content": '{"ok":true}'}}]}
            response = io.BytesIO(json.dumps(envelope).encode())
            with self.subTest(model=model), patch("workflow.provider._open_request", return_value=response) as send:
                self.action("probe", name="API", url=url, model=model, key=KEY)
                request, _ = send.call_args.args
                endpoint = url.rstrip("/").removesuffix("/chat/completions") + "/chat/completions"
                self.assertEqual(request.full_url, endpoint)
                self.assertEqual(request.get_header("Authorization"), "Bearer " + KEY)
                self.assertIsNone(request.get_header("X-api-key"))
                body = json.loads(request.data)
                self.assertGreater(body[token_field], 64)
                self.assertEqual(set(body) & {"max_tokens", "max_completion_tokens"}, {token_field})
                self.assertEqual(body["messages"][0]["role"], role)

    def test_web_token_limits(self):
        sid = self.action("save", name="DeepSeek", model="deepseek-flash", key=KEY,
                          url="https://api.deepseek.com/v1")["services"][0]["id"]
        current = self.hub.for_run(sid, "deepseek-flash")

        def send(seat, expected, *, official=True):
            data = {"kind": "web_project", "node": "design_review" if seat == "reviewer" else "review",
                    "seat": seat}
            msg = {"message": {"content": '{"summary":"ok"}'}, "finish_reason": "stop"}
            reply = io.BytesIO(json.dumps({"choices": [msg]}).encode())
            with patch("workflow.provider._open_request", return_value=reply) as call:
                result = current.generate(seat, "test", data, "balanced")
            body = json.loads(call.call_args.args[0].data)
            self.assertEqual(result["usage"]["output_limit"], expected)
            self.assertEqual(body["max_tokens"], expected)
            self.assertEqual(body.get("thinking"), {"type": "disabled"} if official else None)

        send("reviewer", 32768)
        send("logic", 65536)
        for bad in (0, True, "8000", 1023, 131073, 4096.5):
            with self.assertRaises(ValueError):
                self.action("save", id=sid, project_tokens=bad)
        self.action("save", id=sid, project_tokens=48000)
        send("reviewer", 48000)
        self.action("save", id=sid, project_tokens=None)
        send("reviewer", 32768)
        self.action("save", id=sid, url=self.url, key=KEY)
        send("logic", 8192, official=False)

    def test_messages_failures_and_no_redirect(self):
        failures = ("negative", "bad-json", "echo", "redirect", "denied", "truncated", "refusal")
        for model in failures:
            with self.subTest(model=model), self.assertRaises(ValueError) as error:
                self.action("probe", name="Claude", model=model, url=self.url, protocol="anthropic", key=KEY)
            self.assertNotIn(KEY, str(error.exception))
        self.assertEqual(len(self.server.requests), len(failures))
        self.assertFalse(self.hub.public()["services"])

    def test_loopback_ignores_proxy_and_blocks_cross_origin_redirects(self):
        other = ThreadingHTTPServer(("127.0.0.1", 0), MockChat)
        self.addCleanup(other.server_close)
        other.requests = []
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.shutdown)
        proxy = f"http://127.0.0.1:{other.server_port}"
        self.server.redirect_url = proxy + "/elsewhere"
        for protocol in ("openai", "anthropic"):
            fields = dict(name="local", protocol=protocol, url=self.url, key=KEY)
            with patch("urllib.request.getproxies", return_value={"http": proxy}), \
                    patch("urllib.request.proxy_bypass", return_value=False):
                self.action("probe", model="ok", **fields)
            with self.assertRaises(ValueError):
                self.action("probe", model="cross-origin", **fields)
        self.assertEqual(len(self.server.requests), 4)
        self.assertEqual(other.requests, [])

    def test_offline(self):
        service = self.save("model", make_default=True)
        hub = ModelHub(self.store, DeepSeekProvider(api_key=KEY), offline=True)
        self.assertFalse(hub.custom_ready)
        self.assertTrue(all(not r["ready"] for r in hub.public()["roles"]))
        with self.assertRaises(ValueError):
            hub.action({"action": "probe", "id": service})
        with patch("workflow.provider._open_request", side_effect=AssertionError("unexpected call")):
            demo = hub.generate("product", "", {"kind": "brief"}, "balanced")
            self.assertEqual(demo["usage"]["source"], "demo")
            with self.assertRaises(ProviderError):
                hub.generate("planning.pm", "", {"kind": "consult"}, "balanced")
        self.assertFalse(self.server.requests)

    def test_invalid_service_and_failed_probes(self):
        for url in ("http://example.invalid", "https://example.invalid", self.url+"?secret=test",
                    "http://localhost:123456", "https://account@example.invalid"):
            with self.assertRaises(ValueError):
                self.action("save", name="不可用", url=url, model="mock")
        for model in ("negative", "bad-json", "echo", "redirect", "denied"):
            with self.assertRaises(ValueError) as error:
                self.action("probe", name="错误响应", url=self.url, model=model, key=KEY)
            self.assertNotIn(KEY, str(error.exception))
        self.assertEqual(len(self.server.requests), 5)
        self.assertFalse(self.hub.public()["services"])


if __name__ == "__main__":
    unittest.main()
