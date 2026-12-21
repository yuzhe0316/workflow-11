"""Offline tampering, recovery, version and delivery checks for the shared gates."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.store import RunStore
from workflow.whitebox import WhiteboxEngine, quality
from workflow.whitebox.contracts import EvidenceError, _check_delivery


class Contracts(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = WhiteboxEngine(RunStore(Path(folder) / "store.db"))
        self.rid = self.engine.create_run("验收", "离线需求看板", variant="cli", review_policy="strict")["id"]
        self.root = self.engine.root / self.rid
        self.state = self.engine.run_all(self.rid)
        self.assertEqual(self.state["status"], "waiting_human", self.state.get("error"))

    def handoff(self, state):
        node = state["nodes"][5]
        node["proof"] = {"attempt": 1, "passed": False}
        quality.handoff(state, node, self.root)
        return node

    def test_predesign_layers_and_tampering(self):
        layers = self.state["contracts"]["layers"]
        self.assertEqual([x["key"] for x in layers], ["project", "requirements", "architecture", "tasks", "acceptance"])
        self.assertFalse((self.root / "solution").exists())
        self.assertTrue(all(x["tasks"] and not x["evidence"] for x in self.state["contracts"]["trace"]))
        for mutate in (
            lambda s: s.update(idea="替换原始目标"),
            lambda s: s["spec"]["requirements"][0].update(acceptance="改为无需检查"),
            lambda s: s["spec"]["api"].clear(),
            lambda s: s["work_plan"][0].update(role="其他人"),
            lambda s: s.update(design_review={"verdict": "pass"}),
            lambda s: s["nodes"][1]["checks"][0].update(label="替换检查"),
            lambda s: s["nodes"][2]["proof"].pop("contract"),
            lambda s: s["contracts"]["trace"][0].update(tasks=[]),
            lambda s: s["contracts"]["layers"].pop(),
            lambda s: s.pop("contracts"),
        ):
            bad = deepcopy(self.state)
            mutate(bad)
            with self.subTest(mutation=mutate.__code__.co_firstlineno), self.assertRaises(EvidenceError):
                self.handoff(bad)

    def test_in_flight_drift(self):
        node = self.handoff(self.state)
        self.state["plan"]["tasks"][0]["role"] = "更换执行者"
        with self.assertRaisesRegex(EvidenceError, "WB04"):
            quality.contracts.accept_output(self.state, node, self.root)

    def test_old_snapshot_and_inherited_spec(self):
        historical = deepcopy(self.state)
        historical.pop("contracts")
        for n in historical["nodes"][:5]:
            n["proof"].pop("contract")
        self.handoff(historical)
        self.assertEqual({r["origin"] for r in historical["contracts"]["layers"]}, {"legacy"})
        copy = self.engine.create_run("迭代", "", source_id=self.rid, variant="cli", revision="保留验收要求")
        result = self.engine.step(copy["id"])
        self.assertEqual(result["status"], "ready", result["error"])
        origins = [r["origin"] for r in result["contracts"]["layers"]]
        self.assertEqual(origins, ["inherited"] * 3 + ["current"])
        self.assertNotEqual(result["contracts"]["chain"], self.state["contracts"]["chain"])

    def test_restart_between_gate_and_completion(self):
        # Gate was sealed but node.completed was not yet persisted.
        prior = self.state["nodes"][4]
        prior.update(attempt=2, proof={"passed": False, "attempt": 2}, status="running", checks=[])
        quality.handoff(self.state, prior, self.root)
        self.assertEqual(self.state["contracts"]["sealed_node"], "planning")
        self.assertEqual(len(self.state["contracts"]["layers"]), 4)

    def test_corrected_revision_and_stale_receipt(self):
        current = self.engine.command(self.rid, "approve", self.state["version"])
        review = self.engine.run_all(self.rid)
        self.assertEqual(review["status"], "waiting_human", (current["status"], review.get("error")))
        for item in review["contracts"]["trace"]:
            self.assertTrue(any(x["current"] and x["node"] == "review" for x in item["evidence"]))
            self.assertTrue(any(not x["current"] and x["node"] == "coding" for x in item["evidence"]))
        bad = deepcopy(review)
        bad["test_summary"]["api"]["tests"] = 999
        with self.assertRaisesRegex(EvidenceError, "WB07"):
            quality.handoff(bad, bad["nodes"][-1], self.root)
        bad = deepcopy(review)
        bad["defects"][0]["verify_agent_id"] = "not-an-agent"
        with self.assertRaises(EvidenceError):
            quality.check_closures(bad)
        self.engine.command(self.rid, "approve", review["version"])
        delivered = self.engine.run_all(self.rid)
        self.assertEqual(delivered["status"], "completed", delivered.get("error"))
        self.assertEqual(delivered["contracts"]["package_sha256"], delivered["package"]["sha256"])
        self.assertTrue(all(n["proof"]["contract"]["consistency"] for n in delivered["nodes"]))
        path = self.root / delivered["package"]["path"]
        with ZipFile(path) as archive:
            preflight = json.loads(archive.read("artifacts/quality.json"))["contracts"]
        self.assertEqual(preflight, review["contracts"])
        self.assertIsNone(preflight["package_sha256"])
        altered = deepcopy(preflight)
        altered["chain"] = "prior-version"
        with self.assertRaisesRegex(EvidenceError, "五层契约"):
            _check_delivery(delivered, altered, self.root)
        with ZipFile(path, "a") as archive:
            archive.writestr("solution/extra.py", "print('untracked')")
        delivered["package"]["sha256"] = sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(EvidenceError, "清单"):
            _check_delivery(delivered, preflight, self.root)


if __name__ == "__main__":
    unittest.main(verbosity=2)
