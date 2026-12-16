"""Pure planning fixtures and mocked worktree calls. Never runs Git or a workbench."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from subprocess import CompletedProcess
import unittest
from unittest.mock import patch

import heliu_worktrees as wt


PROJECT = {
    "id": "wb-test", "version": 17, "flow": "whitebox", "variant": "custom",
    "work_plan": [
        {"id": "markup", "path": "index.html"},
        {"id": "style", "path": "style.css", "depends_on": ["markup"]},
        {"id": "logic", "path": "app.js", "depends_on": ["markup"]},
    ],
}


class Waves(unittest.TestCase):
    def test_deps_roles_and_scope(self):
        self.assertEqual(wt.plan(PROJECT, [])["waves"], [["markup"], ["style", "logic"]])
        tasks = [
            {"id": "D", "role": "qa", "depends_on": ["B", "C"], "path": "tests/x"},
            {"id": "A", "role": "architect", "write_scope": ["Src"]},
            {"id": "B", "role": "developer", "path": "src/user.py"},
            {"id": "C", "role": "architect", "path": "docs/target.md"},
            {"id": "E", "role": "designer", "path": "src2/index.html"},
        ]
        self.assertEqual(wt.plan({"version": 1, "work_plan": tasks}, [])["waves"],
                         [["A", "E"], ["B", "C"], ["D"]])

    def test_templates_and_kernel(self):
        tasks = [{"id": "T1", "role": "backend"}, {"id": "T2", "role": "frontend", "depends_on": ["T1"]}]
        plan = wt.plan({**PROJECT, "variant": "web", "work_plan": tasks}, [])
        self.assertIn("index.html", plan["tasks"]["T2"]["write_scope"])
        kernel = {"version": 1, "plan": {"tasks": [{"task_id": "gate", "kind": "decision", "write_scope": []}]}}
        self.assertEqual(wt.plan(kernel, [])["tasks"]["gate"]["write_scope"], [])
        with self.assertRaises(wt.CliError):
            wt.plan(kernel, ["gate=src"])
        legacy = {"version": 5, "work_plan": [{"id": "W1", "role": "technology"}]}
        task = wt.plan(legacy, ["W1=docs/a.md", "W1=docs/b.md"])["tasks"]["W1"]
        self.assertEqual(task["write_scope"], ["docs/a.md", "docs/b.md"])

    def test_invalid_scope_and_graph(self):
        for value in ("", ".", "../file", "a/../file", "a\\.git\\hooks", "/etc", "C:\\src", "*.py"):
            with self.subTest(value=value), self.assertRaises(wt.CliError):
                wt.scope_path(value)
        for tasks in ([], [{"id": "x"}, {"id": "x"}], [{"id": "x", "depends_on": ["missing"]}],
                      [{"id": "x", "depends_on": ["y"]}, {"id": "y", "depends_on": ["x"]}]):
            with self.subTest(tasks=tasks), self.assertRaises(wt.CliError):
                wt.plan({"version": 1, "work_plan": tasks}, [])


class WorktreeCommands(unittest.TestCase):
    def setUp(self):
        # Synthetic rooted paths even on Windows, all file probes replaced below.
        self.home = Path(Path(__file__).anchor) / "mock-home"
        self.repo = self.home / "demo"
        self.base = "a" * 40
        self.calls = []
        self.branches = {}
        for replacement in (
            patch.object(wt.Client, "request", return_value=PROJECT),
            patch.object(wt.subprocess, "run", side_effect=self.fake_git),
            patch.object(wt.Path, "resolve", lambda path, **kwargs: path),
            patch.object(wt.Path, "home", return_value=self.home),
            patch.object(wt.os.path, "lexists", return_value=False),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)

    def fake_git(self, cmd, **kwargs):
        self.assertFalse(kwargs["shell"])
        self.assertEqual(kwargs["env"]["GIT_OPTIONAL_LOCKS"], "0")
        self.assertIn("core.fsmonitor=false", cmd)
        self.assertIn("protocol.allow=never", cmd)
        self.calls.append(cmd)
        path = cmd[cmd.index("-C") + 1]
        if "worktree" in cmd:
            self.assertIn("filter.lfs.smudge=", cmd)
            self.assertIn("add", cmd)
            self.assertIn("-b", cmd)
            self.assertEqual(cmd[-1], self.base)
            self.branches[cmd[-2]] = cmd[cmd.index("-b") + 1]
            answer = ""
        elif "config" in cmd:
            answer = "filter.lfs.smudge\0filter.lfs.clean\0"
        elif "--show-toplevel" in cmd:
            answer = path
        elif "--git-common-dir" in cmd:
            answer = str(self.repo / ".git")
        elif "HEAD^{commit}" in cmd:
            answer = self.base
        elif "symbolic-ref" in cmd:
            answer = self.branches[path]
        elif "diff" in cmd:
            self.assertIn("--no-ext-diff", cmd)
            self.assertIn("--no-textconv", cmd)
            self.assertIn("--no-renames", cmd)
            self.assertIn("a" * 40, cmd)
            answer = "M\0style.css\0D\0index.html\0"
        elif "ls-files" in cmd:
            answer = "新 文件.js\0"
        else:
            self.fail(f"unexpected command: {cmd}")
        return CompletedProcess(cmd, 0, stdout=answer.encode("utf8"), stderr=b"")

    def cli(self, operation, *tokens, expected=0):
        out, err = StringIO(), StringIO()
        args = [operation, PROJECT["id"]]
        if operation != "plan":
            args.extend(["--repo", str(self.repo)])
        with redirect_stdout(out), redirect_stderr(err):
            code = wt.main([*args, *tokens])
        self.assertEqual(code, expected, err.getvalue() or out.getvalue())
        return json.loads(out.getvalue() or err.getvalue())

    def test_preview_and_refusal(self):
        self.cli("plan")
        self.assertFalse(self.calls)
        preview = self.cli("add", "--task", "style", "--task", "logic")
        self.assertFalse(preview["applied"])
        self.assertNotEqual(*[t["path"] for t in preview["worktrees"]])
        self.cli("add", "--task", "style", "--task", "markup", "--apply", expected=1)
        self.cli("add", "--task", "invalid", "--apply", expected=1)
        with patch.object(wt.os.path, "lexists", return_value=True):
            self.cli("add", "--task", "style", "--apply", expected=1)
        self.assertFalse(self.branches)

    def test_add_and_audit(self):
        result = self.cli("add", "--task", "style", "--task", "logic", "--apply")
        self.assertTrue(result["applied"])
        self.assertEqual(len(self.branches), 2)
        for path, branch in self.branches.items():
            self.assertEqual(Path(path).parent.parent, self.home / ".codex" / "worktrees")
            self.assertEqual(Path(path).name, self.repo.name)
            self.assertTrue(branch.startswith("codex/"))
        self.base = "b" * 40
        row = self.cli("report", "--task", "style", expected=4)["worktrees"][0]
        self.assertEqual(row["base"], "a" * 40)
        self.assertEqual(row["out_of_scope"], ["index.html", "新 文件.js"])
        self.assertEqual(len(row["changes"]), 3)
        self.branches[row["path"]] = "unexpected"
        self.cli("report", "--task", "style", expected=1)


if __name__ == "__main__":
    unittest.main()
