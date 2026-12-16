"""Exercise agent handoffs with in-memory runs and sealed ZIP fixtures."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workflow import agent_access
from workflow.agent_handoff import build_handoff, handoff_brief, handoff_preview
from workflow.whitebox import content


AGENT = {"id": "example", "name": "测试 Agent", "category": "terminal", "command": "outside"}
BASE = {"id": "wb-demo", "version": 13, "title": "需求看板", "idea": "实现一个看板",
        "flow": "whitebox", "variant": "web", "status": "completed"}


def sealed(entries):
    data = BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name, payload in entries.items():
            bundle.writestr(name, payload)
    raw = data.getvalue()
    return dict(BASE, package={"verified": True, "sha256": sha256(raw).hexdigest()},
                _handoff_package=raw)


def unpack(run, key=""):
    with zipfile.ZipFile(BytesIO(build_handoff(run, AGENT, key))) as bundle:
        assert bundle.testzip() is None
        files = {name: bundle.read(name) for name in bundle.namelist()}
    brief = files.pop("TASK.md").decode("utf-8")
    data = json.loads(files.pop("handoff.json"))
    assert brief == handoff_brief(run, AGENT, key)
    assert handoff_preview(run, AGENT, key) == {"brief": brief, "files": sorted(files)}
    assert data["files"] == sorted(files)
    assert data["sha256"] == {name: sha256(raw).hexdigest() for name, raw in files.items()}
    return brief, data, files


class Handoff(unittest.TestCase):
    def test_include_source_requires_explicit_opt_in(self):
        run = sealed({"solution/index.html": "<main>snapshot</main>"})
        raw = run.pop("_handoff_package")
        run["package"]["size"] = len(raw)
        server = SimpleNamespace(whitebox=SimpleNamespace(
            get_run=lambda key: run, package_bytes=lambda key: (raw, None)))
        query = {"agent": ["codex"], "version": ["13"]}
        for value in (None, "0", "1"):
            args = dict(query, source=[value]) if value else query
            preview = agent_access.handoff(server, "wb-demo", args, "handoff")
            archive = agent_access.handoff(server, "wb-demo", args, "handoff.zip")
            with zipfile.ZipFile(BytesIO(archive)) as bundle:
                actual = [name for name in bundle.namelist() if name.startswith("solution/")]
                self.assertEqual(actual, preview["files"])
                self.assertEqual(actual, ["solution/index.html"] if value == "1" else [])

    def test_terminal_snapshot_uses_fixed_shell_and_isolated_directory(self):
        run = sealed({"solution/index.html": "<main>snapshot</main>"})
        archive = build_handoff(run, AGENT)
        with TemporaryDirectory() as temp:
            home = Path(temp)
            root = home / "Windows"
            env = {"SystemRoot": str(root), "PATH": "test-bin", "HELIU_CLAUDE_API_KEY": "private"}
            with (patch.object(agent_access, "os", SimpleNamespace(name="nt", environ=env)),
                  patch.object(Path, "home", return_value=home),
                  patch.object(agent_access, "subprocess") as process):
                first = Path(agent_access.open_terminal(archive)["folder"])
                second = Path(agent_access.open_terminal(archive)["folder"])
                self.assertNotEqual(first, second)
                self.assertEqual(process.Popen.call_count, 2)
                for folder, call in zip((first, second), process.Popen.call_args_list):
                    self.assertEqual(folder.parent, home / "Heliu-Handoffs")
                    self.assertTrue(folder.name.startswith("task-"))
                    self.assertEqual(call.args, ([str(root / "System32/WindowsPowerShell/v1.0/powershell.exe"),
                                                  "-NoLogo", "-NoProfile", "-NoExit"],))
                    self.assertEqual(call.kwargs, {"cwd": folder, "creationflags": process.CREATE_NEW_CONSOLE,
                                                   "env": {"SystemRoot": str(root), "PATH": "test-bin"}})
                    with zipfile.ZipFile(BytesIO(archive)) as package:
                        for name in package.namelist():
                            self.assertEqual((folder / name).read_bytes(), package.read(name))

    def test_invalid_terminal_input_never_launches_shell(self):
        with (TemporaryDirectory() as temp,
              patch.object(Path, "home", return_value=Path(temp)),
              patch.object(agent_access, "subprocess") as process):
            with patch.object(agent_access, "os", SimpleNamespace(name="posix")):
                with self.assertRaises(ValueError):
                    agent_access.open_terminal(build_handoff(BASE, AGENT))
            with patch.object(agent_access, "os", SimpleNamespace(name="nt", environ={"SystemRoot": temp})):
                for name in ("../outside.txt", "solution/../outside.txt", "TASK.md:stream", "..\\outside.txt"):
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        agent_access.open_terminal(sealed({name: "invalid"})["_handoff_package"])
            process.Popen.assert_not_called()
            self.assertFalse((Path(temp) / "Heliu-Handoffs/outside.txt").exists())

    def test_transitive_upstream_and_filtered_requirements(self):
        spec = content.spec_data(BASE["idea"])
        run = dict(BASE, spec=spec, work_plan=content.plan_tasks(spec))
        before = json.dumps(run)
        brief, data, files = unpack(run, "T5")
        self.assertFalse(files)
        self.assertIn("仅处理 T5", brief)
        self.assertEqual([t["id"] for t in data["tasks"]], ["T1", "T2", "T3", "T5"])
        self.assertEqual([t["id"] for t in data["tasks"] if not t["prerequisite"]], ["T5"])
        self.assertEqual([r["id"] for r in unpack(run, "T4")[1]["requirements"]], ["R1", "R3"])
        self.assertEqual(len(unpack(run)[1]["tasks"]), 6)
        self.assertEqual(before, json.dumps(run))
        with self.assertRaises(ValueError):
            handoff_brief(run, AGENT, "unknown")

    def test_legacy_and_before_planning(self):
        self.assertIn("暂未编排", unpack(dict(BASE, status="ready"))[0])
        old = dict(sealed({"solution/index.html": "unrelated"}), flow="legacy", artifacts=[
            {"kind": "baseline", "content": {"requirements": [
                {"id": "REQ-1", "title": "录入", "acceptance": "可以保存", "internal": "private"}
            ]}},
            {"kind": "implementation", "content": {"secret": "private"}},
        ], events=[{"title": "private"}], attempts=[{"raw": "private"}],
            work_plan=[{"id": "task", "title": "评估", "depends_on": []}])
        brief, data, files = unpack(old, "task")
        self.assertFalse(files)
        self.assertIn("模拟", brief)
        self.assertIn("可以保存", brief)
        self.assertNotIn("private", json.dumps(data))

    def test_verified_sources_only(self):
        entries = {"solution/" + path: text for path, text in content.files_for_coding().items()}
        entries["solution/index.html"] = "<p>ok</p>"
        run = sealed({**entries, "solution/.env": "private", "solution/../app.py": "private",
                      "solution/test-output.txt": "private", "artifacts/log.json": "private",
                      "solution/AGENTS.md": "private", "solution/.git/config": "private",
                      "solution/app.js": "private", "solution/vscode/tasks.json": "private"})
        self.assertEqual(unpack(run)[2], {name: src.encode() for name, src in entries.items()})
        self.assertFalse(unpack(dict(run, status="running"))[2])
        self.assertFalse(unpack(dict(run, package={"verified": False}))[2])
        self.assertFalse(unpack(dict(run, _handoff_package=None))[2])
        with self.assertRaises(ValueError):
            build_handoff(dict(run, _handoff_package=b"bad"), AGENT)

    def test_custom_snapshot(self):
        run = dict(sealed({"solution/style.css": "body{}", "solution/index.html": "<main/>",
                           "solution/app.js": "void 0", "solution/reqboard/core.py": "# private"}),
                   variant="custom", sources={"logic": "not a sealed version"},
                   spec={"requirements": [{"id": "R1", "element": "counter", "title": "计数"}]},
                   work_plan=[{"id": "logic", "path": "app.js", "title": "交互", "guidance": ["记住状态"]}])
        brief, data, files = unpack(run, "logic")
        self.assertEqual(len(files), 3)
        self.assertEqual(files["solution/app.js"], b"void 0")
        self.assertIn("app.js", brief)
        self.assertIn("counter", brief)
        self.assertIn("记住状态", brief)
        self.assertEqual(data["tasks"][0]["write_scope"], ["app.js"])

    def test_reject_unsafe_source_and_secrets(self):
        link = zipfile.ZipInfo("solution/index.html")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for run in (sealed({link: "bad"}), sealed({"solution/index.html": "x" * (1024 ** 2 + 1)}),
                    sealed({"solution/README.md": "API_KEY=private_test_1234"}),
                    dict(BASE, idea="Authorization: Bearer token_for_testing"),
                    dict(BASE, title="sk-" + "x" * 20)):
            with self.assertRaises(ValueError):
                build_handoff(run, AGENT)


if __name__ == "__main__":
    unittest.main()
