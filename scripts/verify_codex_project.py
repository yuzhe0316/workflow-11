"""Offline Codex project tests. Only this Python script is launched as a stand-in."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


def fixture():
    flags = sys.argv[2:]
    request = json.load(sys.stdin)
    mode = flags[flags.index("--sandbox") + 1]
    assert mode in ("read-only", "workspace-write")
    assert "--ignore-user-config" in flags and "--ephemeral" in flags
    assert ("shell_tool" in flags) == (mode == "read-only")
    assert not any(k.endswith("_API_KEY") or k == "PRIVATE_TOKEN" for k in os.environ)
    assert Path.cwd() == Path(os.environ["HOME"])
    files = {p.as_posix(): p.read_text("utf-8") for p in Path(".").rglob("*")
             if p.is_file() and p.suffix in (".html", ".js", ".css", ".py", ".env")}
    if mode == "workspace-write":
        Path("index.html").write_text("changed on disk only", encoding="utf-8")
    print(json.dumps(dict(summary="fixture", flags=flags, files=files, cwd=os.getcwd(),
                          instruction=request["instruction"], memory=request["payload"].get("role_memory"))))


if __name__ == "__main__" and sys.argv[1:2] == ["fixture"]:
    fixture()
    sys.exit()

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow import local_driver, native_agents
from workflow.control_store import ControlStore
from workflow.model_hub import ModelHub, WEB_ROLES
from workflow.provider import DemoProvider, ProviderError


MODEL = "gpt-6.3-astra"
DRIVER = "native-codex-0123456789abcdef"
EFFORTS = ["low", "medium", "high", "xhigh", "ultra"]
TASK = {"kind": "web_project", "node": "coding", "seat": "logic"}


class CodexProject(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = root / "models_cache.json"
        self.cache.write_text(json.dumps({"private": "must-not-leak", "models": [
            {"slug": "gpt-other", "visibility": "list", "supported_reasoning_levels": [{"effort": "low"}]},
            {"slug": MODEL, "visibility": "list", "supported_reasoning_levels":
             [{"effort": x} for x in ["max", *EFFORTS, "persistent"]]},
            {"slug": "gpt-hidden", "visibility": "hide"}, {"slug": "--danger", "visibility": "list"},
        ]}), encoding="utf-8")
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(root), "OPENAI_API_KEY": "should-not-pass",
                                                "PRIVATE_TOKEN": "should-not-pass"}))
        self.enterContext(patch.object(local_driver, "DRIVER_FILE", root / "missing.json"))
        standin = [sys.executable, "-I", "-X", "utf8", str(Path(__file__).resolve()), "fixture"]
        self.drivers = {DRIVER: {"native": "codex", "name": "fixture", "argv": standin}}
        self.enterContext(patch.object(local_driver, "native_drivers", return_value=self.drivers))
        self.enterContext(patch("workflow.provider._open_request", side_effect=AssertionError("unexpected HTTP")))
        self.hub = ModelHub(ControlStore(root / "models.sqlite3"), DemoProvider())

    def test_cache_and_preflight(self):
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
            info = self.hub.public()["codex"]
            self.assertTrue(info["available"])
            self.assertEqual(info["models"], ["gpt-other", MODEL])
            self.assertEqual(info["efforts"][MODEL], EFFORTS)
            self.assertNotIn("must-not-leak", str(info))
            self.assertEqual(self.hub.for_run("@codex", "").selected_model, MODEL)
            for name, level, permission in [("gpt-hidden", "", ""), (MODEL, "max", ""), ("gpt-other", "ultra", ""),
                                            (MODEL, "", "all"), ("--model", "", ""), (MODEL, "high;echo", ""),
                                            (MODEL, "", " full "), (MODEL, " high ", ""), (MODEL, None, "")]:
                with self.assertRaises(ValueError):
                    self.hub.for_run("@codex", name, reasoning=level, permission=permission)
            self.cache.write_text("{", encoding="utf-8")
            self.assertEqual(self.hub.public()["codex"]["models"], ["default"])
            self.assertEqual(self.hub.for_run("@codex", "").selected_model, "default")
            with self.assertRaises(ValueError):
                self.hub.for_run("@codex", MODEL)
            self.drivers.clear()
            self.assertFalse(self.hub.public()["codex"]["available"])
            with self.assertRaises(ValueError):
                self.hub.for_run("@codex", "default")

    def test_all_seats_pinned_with_memory_and_temporary_files(self):
        saved = self.hub.action(dict(action="save", name="fixture", url="https://fixture.invalid",
                                     key="fixture-key", model="other", make_default=True))
        sid = saved["services"][0]["id"]
        self.hub.action(dict(action="bind", id="coding.logic", service=sid, prompt="自测", memory="演示记忆"))
        self.hub.action(dict(action="toggle", id=sid, enabled=False))
        hub = self.hub.for_run("@codex", MODEL, reasoning="ultra", permission="project")
        self.assertTrue(hub.custom_ready)
        self.assertFalse(self.hub.custom_ready)
        for seat in WEB_ROLES:
            node, role = seat.split(".")
            client = hub._resolve(role, "", {**TASK, "node": node})[0]
            self.assertEqual(client.driver, DRIVER)
        files = {"frontend/index.html": "page", "frontend/style.css": "style", "frontend/app.js": "app",
                 "backend/server.py": "server", "backend/checks.py": "checks"}
        result = hub.generate("logic", "code", {**TASK,
            "sources": {"markup": "body", "style": "css", "logic": "js"},
            "project_files": {**files, ".env": "secret", "nested/evil.py": "bad", "app.js": "direct"},
        }, "balanced")
        data, usage = result["data"], result["usage"]
        self.assertEqual(data["files"], {**files, "index.html": "body", "style.css": "css", "app.js": "direct"})
        self.assertEqual((usage["permission"], usage["reasoning_effort"]), ("project", "ultra"))
        self.assertFalse(Path(data["cwd"]).exists())
        self.assertEqual(data["memory"], "演示记忆")
        self.assertIn("自测", data["instruction"])
        self.assertIn('model_reasoning_effort="ultra"', data["flags"])
        self.assertIn("workspace-write", data["flags"])
        self.assertIn(MODEL, data["flags"])

    def test_role_boundaries_and_signatures(self):
        signatures = set()
        for effort in EFFORTS:
            hub = self.hub.for_run("@codex", MODEL, reasoning=effort, permission="project")
            signatures.add(hub.prepare_web_job("logic", "test", TASK)[1])
            args, _ = native_agents.prepare("codex", MODEL, ".", reasoning=effort, permission="project")
            self.assertIn(f'model_reasoning_effort="{effort}"', args)
        signatures.add(self.hub.for_run("@codex", MODEL, reasoning="high").prepare_web_job("logic", "test", TASK)[1])
        self.assertEqual(len(signatures), 6)
        with patch.object(local_driver, "_invoke", return_value=b'{"summary":"ok"}') as invoke:
            for node, role in (("coding", "logic"), ("review", "security"), ("api_test", "markup"),
                               ("spec", "designer"), ("e2e_test", "flows"), ("design_review", "reviewer")):
                usage = hub.generate(role, "test", {**TASK, "node": node}, "balanced")["usage"]
                tools = node in ("coding", "review", "api_test")
                self.assertEqual(usage["permission"], "project" if tools else "structured")
                self.assertEqual(invoke.call_args.args[2], 900 if tools else 300)
        data = hub.generate("coding.logic", "ask", {"kind": "consult", "node": "coding",
                                                     "sources": {"logic": "ignored"}}, "balanced")["data"]
        self.assertIn("read-only", data["flags"])
        self.assertEqual(data["files"], {})
        self.drivers[DRIVER].pop("native")
        with self.assertRaises(ProviderError):
            hub.generate("logic", "test", TASK, "balanced")

    def test_full_flags_only_never_execute(self):
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
            args, _ = native_agents.prepare("codex", MODEL, ".", permission="full")
            self.assertEqual(args[args.index("--sandbox") + 1], "danger-full-access")
            self.assertFalse(any("bypass" in flag or "approval" in flag or "yolo" in flag for flag in args))
            self.assertIn("--ignore-user-config", args)
            normal, _ = native_agents.prepare("codex", MODEL, ".")
            self.assertIn("read-only", normal)
            self.assertIn("shell_tool", normal)


if __name__ == "__main__":
    unittest.main()
