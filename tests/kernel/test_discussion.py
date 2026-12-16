import copy
import unittest

from workflow.kernel.canonical import sha256_value
from workflow.kernel.contracts import (
    DISCUSSION_STAGES,
    ROLES,
    demo_spec,
    normalize_r1,
)
from workflow.kernel.discussion import (
    freeze_design,
    publish_r1,
    run_discussion_demo,
    structural_review,
)
from workflow.kernel.errors import ContractError


class DiscussionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = run_discussion_demo()

    def test_eight_stages_and_conditional_convergence(self):
        self.assertEqual(self.state["stage"], "COMPLETED")
        first_seen = []
        for item in self.state["stages"]:
            if item["stage"] not in first_seen:
                first_seen.append(item["stage"])
        self.assertEqual(first_seen, list(DISCUSSION_STAGES))
        history = self.state["consensus_history"]
        self.assertGreaterEqual(len(history), 2)
        self.assertFalse(history[0]["passed"])
        self.assertTrue(history[1]["passed"])
        self.assertTrue(history[1]["conditional"])
        self.assertEqual(history[1]["high_open"], [])

    def test_open_objection_is_retained_for_verification(self):
        open_ids = [item["objection_id"] for item in self.state["objections"]
                    if item["open"]]
        self.assertEqual(open_ids, ["O005"])
        self.assertTrue(all(item["resolution"]["reviewer"] == item["role"]
                            for item in self.state["objections"]
                            if item.get("resolution")))

    def test_r1_digest_and_tamper_detection(self):
        r1 = self.state["r1"]
        digest = sha256_value({
            "revision": r1["revision"],
            "requirements": r1["requirements"],
            "signoffs": r1["signoffs"],
        })
        self.assertEqual(digest, r1["r1_sha256"])
        self.assertEqual({item["role"] for item in r1["signoffs"]}, set(ROLES))
        tampered = copy.deepcopy(r1)
        tampered["requirements"][0]["acceptance"] += "（篡改）"
        with self.assertRaises(ContractError):
            normalize_r1(tampered)

    def test_r1_rejects_disagree_signoff(self):
        requirements = demo_spec()["requirements"]
        signoffs = [
            {"role": role, "stance": "Conditional", "reason": "同意"}
            for role in ROLES
        ]
        signoffs[0]["stance"] = "Disagree"
        with self.assertRaises(ContractError):
            publish_r1(requirements, signoffs)

    def test_design_baseline_binds_r1_and_structural_review(self):
        r1 = self.state["r1"]
        design = self.state["design"]
        baseline = self.state["design_baseline"]
        self.assertEqual(baseline["r1_sha256"], r1["r1_sha256"])
        self.assertEqual(baseline["sha256"],
                         freeze_design(r1, design)["sha256"])
        review = structural_review(design, r1["requirements"])
        self.assertTrue(review["passed"])

        broken = copy.deepcopy(r1["requirements"])
        broken[0]["design_refs"] = ["OP-NOT-EXIST"]
        broken_review = structural_review(design, broken)
        self.assertFalse(broken_review["passed"])
        self.assertTrue(any(item.startswith("DR.REF.")
                            for item in broken_review["blocking"]))


if __name__ == "__main__":
    unittest.main()
