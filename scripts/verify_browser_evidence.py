"""离线浏览器验收回归。加 --edge 可在临时目录中运行真实脚本与核验器。"""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workflow.whitebox.browser_evidence import VIEWPORTS, current_evidence, evaluate_report


def digest(data):
    return sha256(data.encode()).hexdigest()


def fixture():
    requirements = [dict(id="R1", element="add"), dict(id="R2", element="name")]
    plan = [
        dict(requirement_id="R1", steps=[dict(op="click", id="add")],
             expect=dict(kind="text", id="add", contains="1")),
        dict(requirement_id="R2", steps=[dict(op="fill", id="name", value="合流")],
             expect=dict(kind="text", id="message", contains="你好，合流")),
    ]
    state = dict(variant="custom", package=dict(manifest="fixture"), spec=dict(requirements=requirements),
                 browser_plan=dict(probes=plan))
    dom = {r["id"]: dict(id=r["element"], count=1, visible=True) for r in requirements}
    result = dict(passed=True, failures=[], overflow_px=0, collapsed_inputs=[])
    layouts = [dict(deepcopy(result), width=w, height=h, dom=deepcopy(dom)) for w, h in VIEWPORTS]
    steps = ['[["click","add",null]]', '[["fill","name","合流"]]']
    probes = [dict(deepcopy(result), width=1280, height=900, index=i, requirement_id=p["requirement_id"],
                   entry_hits=[True, i == 1],
                   expect=deepcopy(p["expect"]), steps_sha256=digest(steps[i-1]), before_contains=[False],
                   actual=p["expect"]["contains"]) for i, p in enumerate(plan, 1)]
    return state, dict(passed=True, manifest_sha256=digest("fixture"), browser="159.0", layouts=layouts,
                       probes=probes, probes_passed=2)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.state, self.report = fixture()

    def verify(self):
        return evaluate_report(self.state, self.report, digest("fixture"))

    def test_full(self):
        result = self.verify()
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["covered"], ["R1", "R2"])
        self.assertEqual(result, json.loads(json.dumps(result)))

    def test_current_receipt_by_run_spec_plan_and_package(self):
        self.state["package"].update(verified=True, sha256=digest("zip"))
        self.state["browser_evidence"] = dict(self.verify(), package_sha256=digest("zip"), report=self.report)
        self.assertTrue(current_evidence(self.state))
        for mutate in (
                lambda s: s.update(id="another"),
                lambda s: s["spec"]["requirements"][0].update(acceptance="新的规则"),
                lambda s: s["browser_plan"].update(rejected=1),
                lambda s: s["package"].update(sha256=digest("other")),
                lambda s: s["package"].update(verified=False),
                lambda s: s["browser_evidence"].update(covered=["R1"]),
                lambda s: s["browser_evidence"].pop("report"),
                lambda s: s["browser_evidence"]["report"]["layouts"].pop()):
            state = deepcopy(self.state)
            mutate(state)
            self.assertFalse(current_evidence(state))

    def test_rejected_probes_need_replacement(self):
        self.state["browser_plan"]["rejected"] = 1
        self.assertEqual(self.verify()["status"], "incomplete")

    def test_echo_and_mislabeled_numeric_match(self):
        self.report["probes"][0].update(actual="11")
        with self.assertRaises(ValueError):
            self.verify()
        self.report["probes"][0].update(actual="1")
        echo = dict(kind="value", id="name", contains="合流")
        self.state["browser_plan"]["probes"][1]["expect"] = echo
        self.report["probes"][1].update(expect=echo, actual="合流", entry_hits=[True, True])
        with self.assertRaisesRegex(ValueError, "回读"):
            self.verify()

    def test_layout_only_and_partial(self):
        for count in (0, 1):
            self.state, self.report = fixture()
            self.state["browser_plan"]["probes"] = self.state["browser_plan"]["probes"][:count]
            self.report.update(probes=self.report["probes"][:count], probes_passed=count)
            result = self.verify()
            self.assertEqual(result["status"], "incomplete")
            self.assertEqual(result["missing"], ["R1", "R2"][count:])

    def test_one_failure_disqualifies_whole_requirement(self):
        test = deepcopy(self.state["browser_plan"]["probes"][0])
        test["expect"]["contains"] = "2"
        self.state["browser_plan"]["probes"].append(test)
        row = dict(self.report["probes"][0], index=3, expect=test["expect"], passed=False,
                   failures=["实际为 1"])
        self.report["probes"].append(row)
        self.report["passed"] = False
        result = self.verify()
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["covered"], ["R2"])
        self.assertIn("R1 用例 #3", result["failures"][0])

    def test_layout_failure_cannot_be_offset_by_successful_probes(self):
        self.report["layouts"][1].update(passed=False, overflow_px=120, failures=["水平溢出"])
        self.report["passed"] = False
        self.assertEqual(self.verify()["status"], "failed")

    def test_old_or_fabricated_evidence(self):
        for field, value in [
            ("manifest_sha256", digest("old")), ("browser", ""), ("layouts", []), ("probes", []),
            ("probes_passed", 1), ("passed", 1), ("passed", False), ("error", "失败")
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.state, self.report = fixture()
                self.report[field] = value
                self.verify()
        self.state, self.report = fixture()
        self.state["package"]["manifest"] = "new package"
        with self.assertRaises(ValueError):
            self.verify()

    def test_no_wrong_probe_can_pass(self):
        for field, value in [
            ("width", 1600), ("index", True), ("index", 2), ("requirement_id", "R2"),
            ("expect", dict(kind="text", id="add", contains="0")), ("steps_sha256", digest("other")),
            ("actual", 1), ("actual", "0"), ("actual", None), ("before_contains", [True]),
            ("before_contains", []), ("before_contains", [0]), ("passed", False), ("height", 800),
            ("entry_hits", []), ("entry_hits", [False, False]), ("entry_hits", [True, 1]),
            ("failures", ["页面错误"]), ("overflow_px", 8), ("collapsed_inputs", [dict(id="name")])
        ]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.state, self.report = fixture()
                self.report["probes"][0][field] = value
                self.verify()

    def test_layout_evidence_is_mandatory(self):
        for change in (dict(width=1280), dict(dom={}), dict(overflow_px=3), dict(collapsed_inputs=None)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.state, self.report = fixture()
                self.report["layouts"][1].update(change)
                self.verify()
        for change in (dict(id="wrong"), dict(count=True), dict(count=2), dict(visible="true")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.state, self.report = fixture()
                self.report["layouts"][1]["dom"]["R1"].update(change)
                self.verify()


def check_edge():
    state, _ = fixture()
    files = {
        "solution/index.html": '<button id="add">0</button><input id="name"><output id="message"></output><script src="app.js"></script>',
        "solution/app.js": ("document.querySelector('input').oninput=e=>document.querySelector('output').textContent='你好，'+e.target.value;"
                            "document.querySelector('button').onclick=e=>e.target.textContent='1'"),
        "artifacts/traceability.json": json.dumps(state["spec"]),
        "artifacts/browser-checks.json": json.dumps(state["browser_plan"]),
    }
    script = Path(__file__).resolve().with_name("verify_delivery_browser.cjs")
    with tempfile.TemporaryDirectory() as root:
        for expected in ("passed", "failed"):
            if expected == "failed":
                files["solution/app.js"] = files["solution/app.js"].replace(".onclick=e=>e.target", "")
            manifest = ""
            for name, data in files.items():
                path = Path(root) / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(data.encode())
                manifest += f"{digest(data)}  {name}\n"
            state["package"]["manifest"] = manifest
            (Path(root) / "MANIFEST.sha256").write_bytes(manifest.encode())
            proc = subprocess.run(["node", str(script), root], timeout=60, capture_output=True)
            report = json.loads(proc.stdout)
            result = evaluate_report(state, report, digest(manifest))
            if result["status"] != expected or proc.returncode != int(expected == "failed"):
                raise AssertionError(result)
            print(result["browser"], result["summary"])


if __name__ == "__main__":
    if "--edge" in sys.argv:
        sys.argv.remove("--edge")
        check_edge()
    unittest.main()
