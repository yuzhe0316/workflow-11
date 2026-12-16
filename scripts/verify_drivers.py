"""Only starts this file in fixture mode. Never reads the user's CLI allowlist."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


def fixture(action):
    task = json.load(sys.stdin)
    if action == "hang":
        time.sleep(10)
    elif action == "noise":
        print("x" * 300000)
    elif action == "fail":
        print("private-error", file=sys.stderr)
        sys.exit(1)
    elif action == "broken":
        print("private-error")
    elif action == "error":
        print('{"error":"private-error"}')
    elif action == "secret":
        print('{"meta":{"api_key":"private-error"}}')
    elif task["payload"]["kind"] == "connection_check":
        print('{"ok":true}')
    else:
        print("private progress")
        print(json.dumps({"data": {
            "answer": "本机答复", "cwd": os.getcwd(), "home": os.environ["HOME"],
            "inherited": [k for k in ("DEEPSEEK_API_KEY", "GIT_DIR", "UNRELATED") if k in os.environ],
            "model": task["model"], "argc": len(sys.argv), "input": task["payload"],
            "instruction": task["instruction"], "reasoning_content": "private data",
        }}))


if __name__ == "__main__" and sys.argv[1:2] == ["fixture"]:
    fixture(sys.argv[2])
    sys.exit()


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow import local_driver
from workflow.control_store import ControlStore
from workflow.model_hub import ModelHub
from workflow.provider import DemoProvider, ProviderError


class DriverTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "drivers.json"
        allowlist = patch.object(local_driver, "DRIVER_FILE", self.path)
        allowlist.start()
        self.addCleanup(allowlist.stop)
        self.store = ControlStore(self.path.with_name("test.db"))
        self.hub = ModelHub(self.store, DemoProvider())
        argv = [sys.executable, "-I", "-X", "utf8", str(Path(__file__).resolve()), "fixture"]
        commands = [{"id": key, "name": "本机测试", "argv": [*argv, key]}
                    for key in ("ok", "noise", "fail", "hang", "broken", "error", "secret")]
        self.path.write_text(json.dumps([*commands, {"id": "bad", "name": "bad", "argv": ["relative"]}]),
                             encoding="utf-8")
        self.service = dict(transport="cli", driver="ok", name="仅限本机", model="fixture; just a string")

    def test_seat_memory_isolation_and_revocation(self):
        public = self.hub.action(dict(action="save", **self.service, make_default=True))
        self.assertNotIn("bad", [x["id"] for x in public["drivers"]])
        self.assertTrue(public["custom_ready"])
        service = public["services"][0]
        self.assertFalse(service["has_key"])
        self.assertNotIn("argv", str(public))
        self.assertNotIn(sys.executable, str(public))
        self.assertTrue(self.hub.action(dict(action="probe", id=service["id"]))["test"])
        self.hub.action(dict(action="bind", id="planning.pm", memory="验收范围", prompt="角色说明"))
        stored = ModelHub(self.store, DemoProvider())
        self.assertEqual(next(r for r in stored.public()["roles"] if r["id"] == "planning.pm")["memory"], "验收范围")
        payload = {"node": "planning", "kind": "web_project"}
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "redacted", "UNRELATED": "private", "GIT_DIR": "/none"}):
            first = stored.generate("pm", "执行", payload, "strong")
            second = stored.generate("scheduler", "排期", payload, "balanced")
        self.assertNotIn("role_memory", payload)
        self.assertEqual(first["data"]["input"]["role_memory"], "验收范围")
        self.assertIn("角色说明", first["data"]["instruction"])
        self.assertNotIn("role_memory", second["data"]["input"])
        self.assertNotEqual(first["data"]["cwd"], second["data"]["cwd"])
        self.assertNotIn("private", str(first))
        self.assertEqual(first["usage"]["source"], "local_cli")
        for record in (first["data"], second["data"]):
            self.assertEqual(record["model"], self.service["model"])
            self.assertEqual(record["argc"], 3)
            self.assertEqual(record["inherited"], [])
            self.assertFalse(Path(record["cwd"]).exists())
            self.assertEqual(Path(record["home"]), Path(record["cwd"]))
        self.path.unlink()
        self.assertFalse(stored.custom_ready)
        with self.assertRaises(ProviderError):
            stored.generate("planning.pm", "", {"kind": "consult"}, "balanced")

    def test_only_preapproved_commands(self):
        for bad in ({"cwd": "/tmp"}, {"argv": [sys.executable]}, {"driver": "missing"},
                    {"env": {"KEY": "unsafe"}}, {"key": "credentials"}):
            with self.assertRaises(ValueError):
                self.hub.action({**self.service, **bad, "action": "save"})
        with self.assertRaises(ValueError):
            self.hub.action(dict(action="bind", id="planning.pm", memory="x" * 2001))
        with self.assertRaises(ValueError):
            ModelHub(self.store, DemoProvider(), offline=True).action({**self.service, "action": "probe"})
        old = self.hub.action(dict(action="save", model="test", name="HTTP", url="http://127.0.0.1", key="example"))
        mixed = dict(action="save", id=old["services"][0]["id"], **self.service)
        with self.assertRaises(ValueError):
            self.hub.action(mixed)
        changed = self.hub.action(dict(mixed, clear_key=True))
        self.assertFalse(changed["services"][0]["has_key"])
        self.path.write_text("invalid", encoding="utf8")
        self.assertEqual(self.hub.public()["drivers"], [])

    def test_bounded_failures(self):
        for key in ("hang", "noise", "fail", "broken", "error", "secret"):
            with self.subTest(key=key):
                client = local_driver.LocalDriver(key, "test", 0.25 if key == "hang" else 4)
                start = time.monotonic()
                with self.assertRaises(ProviderError) as err:
                    client.generate("pm", "", {"kind": "consult"}, "balanced")
                self.assertNotIn("private", str(err.exception))
                self.assertLess(time.monotonic() - start, 5)
                if key == "hang":
                    self.assertIn("超时", str(err.exception))


if __name__ == "__main__":
    unittest.main()
