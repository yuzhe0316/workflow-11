"""Offline discovery and actual subprocess checks with fake agent executables."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


def fixture(agent, flags):
    request = json.load(sys.stdin)
    assert "DO_NOT_PASS_AS_ARG" not in str(flags)
    assert "DEEPSEEK_API_KEY" not in os.environ
    assert not any(key.startswith("HELIU_") for key in os.environ)
    assert Path.cwd() == Path(os.environ["HOME"])
    assert not any("bypass" in opt or "yolo" in opt for opt in flags)
    if agent == "codex":
        if os.name == "nt":
            assert "features.respect_system_proxy=true" in flags
        assert os.environ["CODEX_HOME"] == "mock-codex-profile"
        assert "--ephemeral" in flags and flags[flags.index("--sandbox")+1] == "read-only"
        assert "--ignore-user-config" in flags and "shell_tool" in flags and flags[-1] == "-"
    if agent == "pi":
        assert os.environ["PI_CODING_AGENT_DIR"] == "mock-pi-profile"
        assert {"--no-tools", "--no-session", "--no-extensions", "-p"} <= set(flags)
    if agent == "claude":
        assert os.environ["ANTHROPIC_API_KEY"] == "fixture-secret"
        assert flags[flags.index("--tools")+1] == "" and "--strict-mcp-config" in flags
    if agent == "gemini":
        assert os.environ["GEMINI_API_KEY"] == "fixture-gemini-key"
        assert 'decision = "deny"' in Path(flags[flags.index("--admin-policy")+1]).read_text()
    if agent == "antigravity":
        assert "--no-server" in flags and "--disable-slash-commands" in flags
        assert flags[flags.index("--output-format") + 1] == "json"
        settings = json.loads(Path(flags[flags.index("--settings") + 1]).read_text(encoding="utf-8"))
        assert settings["toolPermission"] == "strict" and settings["disableSlashCommands"] is True
        assert {"command(*)", "unsandboxed(*)", "read_file(*)", "write_file(*)",
                "read_url(*)", "execute_url(*)", "mcp(*)"} <= set(settings["permissions"]["deny"])
    if agent in ("codex", "antigravity") and request["payload"].get("simulate"):
        failure = request["payload"]["simulate"]
        if agent == "antigravity" and failure == "status_error":
            print(json.dumps({"status": "ERROR", "error": "invalid model selection: bad"}))
            return
        print("simulated-private-token " * 8000, file=sys.stderr)
        print(failure, file=sys.stderr, flush=True)
        if failure == "connection refused":
            import time
            time.sleep(20)
        if failure != "success":
            if agent == "antigravity":
                print(json.dumps({"status": "ERROR", "error": failure}))
            sys.exit(1)
    if request["model"] == "default":
        assert "--model" not in flags
    else:
        assert flags[flags.index("--model")+1] == request["model"]
    if request["payload"].get("echo_key"):
        print(json.dumps({"answer": os.environ["ANTHROPIC_API_KEY"]}))
    else:
        body = {"ok": True, "answer": agent, "cwd": os.getcwd()}
        if agent == "antigravity":
            print(json.dumps({"status": "SUCCESS", "response": json.dumps(body)}))
        else:
            print(json.dumps(body))


if __name__ == "__main__" and sys.argv[1:2] == ["fixture"]:
    fixture(sys.argv[2], sys.argv[3:])
    sys.exit()

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow import local_driver, native_agents
from workflow.control_store import ControlStore
from workflow.model_hub import ModelHub
from workflow.provider import DemoProvider, ProviderError


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.suffix = ".exe" if os.name == "nt" else ""
        for override in [
            patch.object(native_agents, "_roots", return_value=[self.root]),
            patch.object(local_driver, "DRIVER_FILE", self.root / "drivers.json"),
            patch.dict(os.environ, {
                "CODEX_HOME": "mock-codex-profile", "PI_CODING_AGENT_DIR": "mock-pi-profile",
                "HELIU_CLAUDE_API_KEY": "fixture-secret", "HELIU_GEMINI_API_KEY": "fixture-gemini-key",
                "DEEPSEEK_API_KEY": "never-inherit",
            }),
        ]:
            override.start()
            self.addCleanup(override.stop)

    def touch(self, name):
        path = self.root / (name + self.suffix)
        path.write_text("stand-in")
        path.chmod(0o700)
        return path

    def test_catalog_only_checks_files(self):
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
            self.assertFalse(any(row["detected"] for row in native_agents.discover().values()))
            for name in "claude codex pi opencode gemini cursor agy kimi hermes".split():
                self.touch(name)
            rows = native_agents.discover()
            self.assertEqual(set(rows), set("claude codex pi opencode gemini cursor antigravity kimi hermes".split()))
            self.assertTrue(all(row["detected"] for row in rows.values()))
            self.assertEqual({k for k, v in rows.items() if v["driver"]},
                             {"codex", "claude", "pi", "gemini", "antigravity"})
            self.assertNotIn(str(self.root), str(rows))
            self.assertNotIn("fixture-secret", str(rows))
            self.assertNotIn("argv", str(rows))
            self.assertEqual(set(local_driver.drivers()), {v["driver"] for v in rows.values() if v["driver"]})

    def test_explicit_service_and_replacement(self):
        exe = self.touch("codex")
        entry = native_agents.discover()["codex"]
        hub = ModelHub(ControlStore(self.root / "check.db"), DemoProvider())
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected process")):
            self.assertFalse(hub.custom_ready)
            public = hub.action(dict(action="save", name="test", transport="cli", model="default",
                                     driver=entry["driver"], make_default=True))
            self.assertTrue(public["custom_ready"])
            self.assertNotIn(str(exe), str(public))
            exe.write_text("binary replaced")
            self.assertFalse(hub.custom_ready)
            with self.assertRaises(ProviderError):
                hub.generate("planning.pm", "test", {"kind": "consult"}, "balanced")

    @unittest.skipUnless(os.name == "nt", "Windows npm wrappers only")
    def test_shims_not_executed(self):
        shim = self.root / "codex.cmd"
        shim.write_text("do not run")
        self.assertEqual(native_agents.discover()["codex"]["driver"], "")
        node = self.touch("node")
        path = self.root / "node_modules/@openai/codex/bin/codex.js"
        path.parent.mkdir(parents=True)
        path.write_text("do not run")
        driver = native_agents.discover()["codex"]["driver"]
        self.assertEqual(local_driver.drivers()[driver]["argv"], [str(node.resolve()), str(path.resolve())])

    def fake(self, agent):
        self.touch("agy" if agent == "antigravity" else agent)
        key = native_agents.discover()[agent]["driver"]
        record = local_driver.drivers()[key]
        # Only this script is executable for these tests, never a real agent.
        record["argv"] = [sys.executable, "-I", "-X", "utf8", str(Path(__file__).resolve()), "fixture", agent]
        override = patch.object(local_driver, "native_drivers", return_value={key: record})
        return key, override

    def test_native_subprocesses(self):
        for agent in ("codex", "pi", "claude", "gemini", "antigravity"):
            key, override = self.fake(agent)
            with self.subTest(agent=agent), override:
                model = "default" if agent in ("codex", "antigravity") else "provider/model-1"
                data = local_driver.LocalDriver(key, model).generate(
                    "test", "DO_NOT_PASS_AS_ARG", {"kind":"consult"}, "balanced")["data"]
                self.assertEqual(data["answer"], agent)
                self.assertFalse(Path(data["cwd"]).exists())

    @unittest.skipUnless(os.name == "nt", "Windows proxy settings")
    def test_windows_codex_network(self):
        from urllib import request
        with patch.object(request, "getproxies_registry") as registry, \
                patch.object(request, "proxy_bypass_registry", return_value=False) as bypass:
            registry.return_value = {"https": "http://127.0.0.1:7890"}
            flags, env = native_agents.prepare("codex", "gpt-test", self.root)
            self.assertIn("features.respect_system_proxy=true", flags)
            self.assertEqual(env["HTTPS_PROXY"], "http://127.0.0.1:7890")
            self.assertNotIn("HTTPS_PROXY", native_agents.prepare("pi", "default", self.root)[1])
            bypass.return_value = True
            self.assertFalse(native_agents._codex_proxy())
            bypass.return_value = False
            for bad in ("http://test:passwd@localhost:7890", "http://example.com:1234", "http://localhost:bad",
                        "socks5://127.0.0.1:7890", "http://localhost:7890/secret", "http://[bad"):
                registry.return_value = {"https": bad}
                self.assertEqual(native_agents._codex_proxy(), {})

    def test_codex_stderr_is_bounded_and_private(self):
        key, override = self.fake("codex")
        with override:
            for message, expected in (("401 Unauthorized", "登录"), ("429 Too Many Requests", "额度"),
                                      ("model_not_found", "模型"), ("connection refused", "超时"),
                                      ("unclassified", "未正常退出")):
                with self.subTest(message=message):
                    driver = local_driver.LocalDriver(key, "default", 3 if message == "connection refused" else 12)
                    with self.assertRaises(ProviderError) as error:
                        driver.generate("test", "", {"simulate": message}, "balanced")
                    self.assertIn(expected, str(error.exception))
                    self.assertNotIn("simulated-private-token", str(error.exception))
            self.assertTrue(driver.generate("test", "", {"simulate": "success"}, "balanced")["data"]["ok"])

    def test_antigravity_errors_are_bounded_and_private(self):
        key, override = self.fake("antigravity")
        with override:
            for message, expected in (("authentication required", "登录"), ("429 quota", "额度"),
                                      ("invalid model selection", "模型"), ("status_error", "模型"),
                                      ("connection refused", "超时"), ("unclassified", "未正常退出")):
                with self.subTest(message=message):
                    driver = local_driver.LocalDriver(key, "default", 3 if message == "connection refused" else 12)
                    with self.assertRaises(ProviderError) as error:
                        driver.generate("test", "", {"simulate": message}, "balanced")
                    self.assertIn(expected, str(error.exception))
                    self.assertNotIn("simulated-private-token", str(error.exception))
            self.assertTrue(driver.generate("test", "", {"simulate": "success"}, "balanced")["data"]["ok"])

    def test_guards(self):
        key, override = self.fake("claude")
        for bad in ("--flag", "test\n", "a;dir", "a --flag", "a&b"):
            with self.assertRaises(ValueError):
                native_agents.validate_model(key, bad)
        with override:
            cli = local_driver.LocalDriver(key, "default")
            with self.assertRaises(ProviderError) as error:
                cli.generate("test", "", {"echo_key": True}, "balanced")
            self.assertNotIn("fixture-secret", str(error.exception))
            with patch.dict(os.environ, {"HELIU_CLAUDE_API_KEY": ""}), patch("subprocess.Popen") as spawn:
                with self.assertRaises(ProviderError):
                    cli.generate("test", "", {}, "balanced")
                spawn.assert_not_called()
        self.assertEqual(local_driver._answer(b'```json\n{"ok": true}\n```', native=True), {"ok": True})
        with self.assertRaises(ValueError):
            local_driver._answer(b'log\n{"ok": true}', native=True)


if __name__ == "__main__":
    unittest.main()
