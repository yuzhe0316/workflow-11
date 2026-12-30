"""Offline discovery checks. No local profiles, network calls, CLI, or real credentials."""
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workflow import model_discovery as discovery
from workflow.model_hub import ModelHub
from workflow.provider import DemoProvider


SECRET = "credential-for-test"
CODEX = "native-codex-0123456789abcdef"


class FakeStore:
    def __init__(self):
        self.state = {}

    def read(self):
        return deepcopy(self.state)

    def update(self, callback):
        data = self.read()
        callback(data)
        self.state = data


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.store = FakeStore()
        self.hub = ModelHub(self.store, DemoProvider())
        self.available = {}
        self.responses = {}
        self.requests = []
        self.files = {}
        self.reads = []
        responses, requests = self.responses, self.requests
        files, reads = self.files, self.reads

        class FakeConnection:
            def __init__(self, host, port, timeout):
                assert host == "127.0.0.1" and port in (11434, 1234) and 0 < timeout < 1
                self.port = port

            def request(self, method, path, headers):
                assert method == "GET" and "Authorization" not in headers
                requests.append((self.port, path))

            def getresponse(self):
                if self.port not in responses:
                    raise TimeoutError
                status, body = responses[self.port]
                response = BytesIO(body)
                response.status = status
                return response

            def close(self):
                pass

        def read(path, mode):
            assert mode == "rb" and path.name in ("config.toml", "settings.json", "models_cache.json")
            reads.append(path.name)
            try:
                return BytesIO(files[path.name])
            except KeyError:
                raise FileNotFoundError from None

        for hook in (
                patch.dict(os.environ, {}, clear=True),
                patch.object(discovery, "HTTPConnection", FakeConnection),
                patch.object(discovery, "drivers", return_value=self.available),
                patch("workflow.model_hub.drivers", return_value=self.available),
                patch("workflow.model_hub._client", side_effect=AssertionError("unexpected model call")),
                patch.object(Path, "home", return_value=Path.cwd() / "test-home"),
                patch.object(Path, "is_file", return_value=True),
                patch.object(Path, "is_symlink", return_value=False),
                patch.object(Path, "open", read)):
            hook.start()
            self.addCleanup(hook.stop)

    def items(self):
        data = discovery.discover_models(self.hub.public())
        self.assertNotIn(SECRET, json.dumps(data))
        return data["items"]

    def add(self, row, **fields):
        result = self.hub.action(dict(action="import", candidate=row["id"], **fields))
        self.assertNotIn(SECRET, json.dumps(result))
        return result

    def test_codex_profile_becomes_explicit_model(self):
        self.available[CODEX] = {"native": "codex", "name": "Codex"}
        self.files["config.toml"] = (f'model="gpt-main"\nprofile="work"\napi_key="{SECRET}"\n'
                                     '[profiles.work]\nmodel="gpt-desktop"').encode()
        row, = self.items()
        self.assertEqual((row["kind"], row["model"], row["driver"]), ("cli", "gpt-desktop", CODEX))
        result = self.add(row)
        self.assertEqual(result["mode"], "demo")
        self.assertFalse(result["default"])
        self.assertEqual(result["services"][0]["model"], "gpt-desktop")
        self.assertFalse(result["services"][0]["has_key"])
        self.assertTrue(self.items()[0]["registered"])
        self.assertEqual(len(self.add(row)["services"]), 1)
        self.assertEqual(set(self.reads), {"config.toml", "models_cache.json"})
        self.assertNotIn(SECRET, json.dumps(self.store.state))
        self.available.clear()
        self.assertFalse(self.items()[0]["available"])
        with self.assertRaises(ValueError):
            self.add(row)

    def test_invalid_configuration_and_custom_provider(self):
        self.available[CODEX] = {"native": "codex", "name": "Codex"}
        for raw in (b"not toml", b"\xff", b"x" * (discovery._LIMIT + 1),
                    b'model="sk-secret"', b'model="/home/user/foo"'):
            self.files["config.toml"] = raw
            self.assertEqual(self.items()[0]["model"], "default")
        self.files["config.toml"] = f'model="gpt-local"\nmodel_provider="{SECRET}"'.encode()
        row, = self.items()
        self.assertFalse(row["available"])
        with self.assertRaises(ValueError):
            self.add(row)
        self.files["config.toml"] = b'model = "gpt-test"\n[project]\nmodel="project-only"'
        with patch.object(discovery, "tomllib", None):
            self.assertEqual(self.items()[0]["model"], "gpt-test")

    def test_cli_requirements(self):
        for name in ("claude", "gemini", "pi"):
            self.available[f"native-{name}-0123456789abcdef"] = {"native": name, "name": name}
        self.files["settings.json"] = json.dumps(
            {"model": {"name": "sample"}, "defaultModel": "pi-test", "secret": SECRET}).encode()
        claude, gemini, pi = self.items()
        self.assertFalse(claude["available"] or gemini["available"])
        self.assertTrue(pi["available"])
        self.assertEqual(pi["model"], "pi-test")
        os.environ["HELIU_CLAUDE_API_KEY"] = SECRET
        self.assertTrue(self.items()[0]["available"])
        self.assertFalse(self.add(claude)["services"][0]["has_key"])

    def test_environment_import_has_no_side_effects_on_bindings(self):
        os.environ.update(OPENAI_API_KEY=SECRET, OPENAI_MODEL="gpt-private", DEEPSEEK_API_KEY="second")
        ai, ds = self.items()
        self.assertEqual(ai["url"], "https://api.openai.com/v1")
        self.assertEqual(ds["url"], "https://api.deepseek.com")
        self.assertEqual(self.store.state, {})
        result = self.add(ds, make_default=True)
        default = result["default"]
        self.hub.action(dict(action="bind", id="planning.pm", service=default, memory="test"))
        self.add(ai)
        self.requests.clear()
        os.environ["OPENAI_API_KEY"] = "replacement"
        repeated = self.add(ai)
        self.assertEqual(self.requests, [])
        self.assertEqual(repeated["default"], default)
        self.assertEqual(len(repeated["services"]), 2)
        self.assertEqual(self.store.state["models"]["services"][1]["key"], SECRET)
        role = next(r for r in repeated["roles"] if r["id"] == "planning.pm")
        self.assertEqual((role["service"], role["memory"]), (default, "test"))
        service = repeated["services"][1]["id"]
        self.hub.action(dict(action="toggle", id=service, enabled=False))
        self.assertFalse(self.add(ai)["services"][1]["enabled"])
        with self.assertRaises(ValueError):
            self.add(ai, make_default=True)

    def test_missing_model_and_custom_url(self):
        os.environ["OPENAI_API_KEY"] = SECRET
        ai, = self.items()
        self.assertEqual(ai["model"], "")
        with self.assertRaises(ValueError):
            self.add(ai)
        self.assertEqual(self.add(ai, model="gpt-approved")["services"][0]["model"], "gpt-approved")
        for url in ["https://example.invalid/v1", "http://127.0.0.1:11434/v1",
                    f"https://api.openai.com/v1?key={SECRET}", "https://api.openai.com@x.invalid/v1"]:
            os.environ["OPENAI_BASE_URL"] = url
            row, = self.items()
            self.assertFalse(row["available"])
            self.assertEqual(row["url"], "")
            for candidate in (ai, row):
                with self.assertRaises(ValueError):
                    self.add(candidate, model="gpt-approved")

    def test_reject_browser_supplied_destination_or_key(self):
        os.environ.update(OPENAI_API_KEY=SECRET, OPENAI_MODEL="gpt-test")
        ai, = self.items()
        for fields in ({"url": "https://x.invalid"}, {"transport": "cli"}, {"key": "browser"},
                       {"driver": CODEX}, {"command": ["exec"]}, {"id": "new"}, {"make_default": 1},
                       {"model": "--dangerous"}, {"model": SECRET}, {"model": "https://x.invalid"}):
            with self.assertRaises(ValueError):
                self.add(ai, **fields)
        self.assertEqual(self.store.state, {})

    def test_loopback_metadata_only_deduplication_and_expiry(self):
        self.responses.update({11434: (200, b'{"models":[{"name":"demo:7b"},{"name":"demo:7b"}]}'),
                               1234: (200, b'{"data":[{},null,{"id":"repo/local-name"}]}')})
        ollama, lm = self.items()
        self.assertEqual(set(self.requests), {(11434, "/api/tags"), (1234, "/v1/models")})
        self.assertEqual((ollama["kind"], ollama["model"]), ("local", "demo:7b"))
        self.assertEqual(lm["model"], "repo/local-name")
        service, = self.add(lm)["services"]
        self.assertEqual(service["url"], "http://127.0.0.1:1234/v1")
        self.assertFalse(service["has_key"])
        self.responses.clear()
        with self.assertRaises(ValueError):
            self.add(ollama)

    def test_redirect_bad_json_and_empty_catalog(self):
        self.responses.update({11434: (302, b'{"models":[{"name":"not-real"}]}'),
                               1234: (200, b'{"data":[]}')})
        item, = self.items()
        self.assertFalse(item["available"])
        self.assertEqual(len(self.requests), 2)
        self.responses.update({11434: (200, b'{"models":false}'), 1234: (200, b'not json')})
        self.assertEqual(self.items(), [])


if __name__ == "__main__":
    unittest.main()
