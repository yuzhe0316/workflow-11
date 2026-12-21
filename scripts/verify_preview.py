"""Offline preview export checks. Only temporary runs and sample files are used."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.store import RunStore
from workflow.whitebox import WhiteboxEngine, custom, finance, preview


SECRET = "sk-preview-sentinel-DO-NOT-INCLUDE"


def inventory(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in root.rglob("*")}


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.root = self.temp / "run"
        self.state = dict(variant="custom", stage="review", status="failed", error=SECRET,
                          title=SECRET, idea=SECRET, artifacts=[], agent_runs=[{"summary": SECRET}],
                          nodes=[dict(id="coding", status="completed"),
                                 dict(id="review", status="failed", error=SECRET, title=SECRET)])
        sources = custom.sources({"spec": {"title": "本机样例"},
                                  "sources": {"markup": "<main>草稿</main>", "style": "main{color:red}",
                                              "logic": "console.log(1)\n"}})
        for name, text in sources.items():
            self.write("solution/" + name, text)

    def write(self, relative, text, stage="coding"):
        data = text.encode()
        path = self.root / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
        self.state["artifacts"].append(dict(path=relative, kind="code", node=stage, size=len(data),
                                            byte_exact=True, sha256=sha256(data).hexdigest()))

    def inspect(self, payload, paths, code):
        with ZipFile(BytesIO(payload)) as archive:
            expected = {"solution/" + name for name in paths} | {"PREVIEW.md"}
            self.assertCountEqual(archive.namelist(), expected | {"MANIFEST.sha256"})
            self.assertIsNone(archive.testzip())
            digest = "".join(f"{sha256(archive.read(n)).hexdigest()}  {n}\n" for n in sorted(expected))
            self.assertEqual(archive.read("MANIFEST.sha256"), digest.encode())
            note = archive.read("PREVIEW.md").decode()
            self.assertIn("未验收", note)
            self.assertIn(code, note)
            for name in archive.namelist():
                self.assertNotIn(SECRET.encode(), archive.read(name))
            return note

    def test_repaired_custom_source_ignores_private_files_and_events(self):
        self.write("solution/app.js", "console.log(2)", "review")
        for relative in ("solution/.env", "solution/README.md", "solution/启动财务.cmd",
                         "solution/backend/server.py", "artifacts/private.log", ".versions/original"):
            self.write(relative, SECRET)
        (self.root / "solution/private.sqlite3").write_bytes(SECRET.encode())
        self.state["artifacts"].append(dict(path="solution/../secret.txt", sha256="bad"))
        state, disk = deepcopy(self.state), inventory(self.root)
        payload, name = preview.export(self.state, self.root)
        self.assertEqual(name, "Heliu-custom-preview.zip")
        self.inspect(payload, custom.FILES.values(), "WB09")
        with ZipFile(BytesIO(payload)) as archive:
            self.assertEqual(archive.read("solution/app.js"), b"console.log(2)")
        self.assertEqual(preview.export(self.state, self.root), (payload, name))
        self.assertEqual(state, self.state)
        self.assertEqual(disk, inventory(self.root))

    def test_legacy_and_missing_browser_evidence(self):
        self.state.update(stage="release", status="completed", delivery_status="preview",
                          browser_evidence={"status": "failed", "summary": SECRET})
        self.state["artifacts"][-1].pop("byte_exact")
        (self.root / "solution/app.js").write_bytes(b"console.log(1)\r\n")
        payload, _ = preview.export(self.state, self.root)
        self.assertIn("浏览器", self.inspect(payload, custom.FILES.values(), "WB10"))

    def test_no_fallback_for_tampering_or_incomplete_registrations(self):
        for patch in (dict(variant="web"), dict(status="running"), dict(delivery_status="verified"),
                      dict(nodes=[]), dict(artifacts=self.state["artifacts"][:-1])):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                preview.export({**self.state, **patch}, self.root)
        path = self.root / "solution/app.js"
        self.write("solution/app.js", "console.log(2)", "review")
        path.write_bytes(b"console.log(1)\n")
        with self.assertRaises(ValueError):
            preview.export(self.state, self.root)
        path.unlink()
        with self.assertRaises(ValueError):
            preview.export(self.state, self.root)

    def test_registered_credentials_rejected(self):
        self.write("solution/app.js", f"const apiKey = '{SECRET}'")
        with self.assertRaises(ValueError) as caught:
            preview.export(self.state, self.root)
        self.assertNotIn(SECRET, str(caught.exception))

    def test_hard_link_rejected_with_matching_digest(self):
        try:
            os.link(self.root / "solution/index.html", self.temp / "external.html")
        except PermissionError:
            self.skipTest("Hard links unavailable in this environment")
        with self.assertRaises(ValueError):
            preview.export(self.state, self.root)

    def test_linked_folder_rejected_with_matching_digest(self):
        linked = self.temp / "linked"
        linked.mkdir()
        try:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(self.root / "solution"), str(linked / "solution"))
            else:
                (linked / "solution").symlink_to(self.root / "solution", target_is_directory=True)
        except OSError as exc:
            self.skipTest("Directory symlinks unavailable: " + str(exc.errno))
        with self.assertRaises(ValueError):
            preview.export(self.state, linked)

    def test_real_finance_after_coding(self):
        engine = WhiteboxEngine(RunStore(self.temp / "local.db"))
        run = engine.create_run("样板", "校园财务系统，支持学院经费审批和对账。", variant="finance")
        for _ in range(6):
            state = engine.step(run["id"])
        self.assertEqual((state["status"], state["stage"]), ("ready", "api_test"))
        state = engine._load(run["id"])
        workspace = engine._workspace(state)
        disk = inventory(workspace)
        payload, name = preview.export(state, workspace)
        self.assertEqual(name, "Heliu-finance-preview.zip")
        self.inspect(payload, finance.FILES, "WB07")
        self.assertEqual(engine._load(run["id"]), state)
        self.assertEqual(inventory(workspace), disk)


if __name__ == "__main__":
    unittest.main(verbosity=2)
