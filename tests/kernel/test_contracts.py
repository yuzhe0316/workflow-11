import tempfile
import unittest
from pathlib import Path

from workflow.kernel.canonical import canonical_json, sha256_value
from workflow.kernel.contracts import ContractError, demo_spec, normalize_plan, plan_digest
from workflow.kernel.errors import PlanError, RevisionConflict, WriteScopeError
from workflow.kernel.executor import TaskExecutor, make_request
from workflow.kernel.planner import (
    build_plan_from_spec,
    topological_sort,
)
from workflow.kernel.store import KernelStore


class CanonicalTests(unittest.TestCase):
    def test_key_order_is_stable(self):
        self.assertEqual(
            canonical_json({"b": 2, "a": {"y": 1, "x": 0}}),
            '{"a":{"x":0,"y":1},"b":2}',
        )
        self.assertEqual(
            sha256_value({"a": 1, "b": 2}),
            sha256_value({"b": 2, "a": 1}),
        )
        self.assertNotEqual(sha256_value({"a": 1}), sha256_value({"a": 2}))

    def test_demo_plan_input_hash_matches(self):
        plan = build_plan_from_spec(demo_spec(), mode="enhanced")
        self.assertEqual(
            plan["input_hash"],
            plan_digest(plan["tasks"], plan["spec_version"],
                        plan["contract_version"]),
        )


class PlanningTests(unittest.TestCase):
    def test_enhanced_plan_is_topological(self):
        plan = build_plan_from_spec(demo_spec(), mode="enhanced")
        self.assertEqual(topological_sort(plan["tasks"]), plan["order"])
        position = {task_id: index for index, task_id in enumerate(plan["order"])}
        for task in plan["tasks"]:
            for dependency in task["depends_on"]:
                self.assertLess(position[dependency], position[task["task_id"]])

    def test_cycle_missing_and_duplicate_are_rejected(self):
        with self.assertRaises(PlanError):
            topological_sort([
                {"task_id": "A", "title": "A", "depends_on": ["C"]},
                {"task_id": "B", "title": "B", "depends_on": ["A"]},
                {"task_id": "C", "title": "C", "depends_on": ["B"]},
            ])
        with self.assertRaises(PlanError):
            topological_sort([{"task_id": "A", "title": "A",
                               "depends_on": ["Z"]}])
        with self.assertRaises(PlanError):
            topological_sort([
                {"task_id": "A", "title": "A", "depends_on": []},
                {"task_id": "A", "title": "B", "depends_on": []},
            ])

    def test_modes_and_hybrid_fallback(self):
        base = build_plan_from_spec(demo_spec(), mode="base")
        enhanced = build_plan_from_spec(demo_spec(), mode="enhanced")
        self.assertGreater(len(enhanced["tasks"]), len(base["tasks"]))
        self.assertNotIn("test", {task["kind"] for task in base["tasks"]})
        self.assertIn("test", {task["kind"] for task in enhanced["tasks"]})

        fallback = build_plan_from_spec(
            demo_spec(), mode="hybrid",
            supplement={"estimates": {"UNKNOWN": 10}})
        self.assertFalse(fallback["supplement_applied"])

        hybrid = build_plan_from_spec(
            demo_spec(), mode="hybrid",
            supplement={"estimates": {"T-O001": 42},
                        "extra_dependencies": {"T-L001": ["T-O001"]}})
        self.assertTrue(hybrid["supplement_applied"])
        operation = next(item for item in hybrid["tasks"]
                         if item["task_id"] == "T-O001")
        self.assertEqual(operation.get("estimate_minutes"), 42)

    def test_write_scope_rejects_escape_and_absolute(self):
        plan = build_plan_from_spec(demo_spec(), mode="enhanced")
        task = next(item for item in plan["tasks"] if item["task_id"] == "T-D000")
        task["write_scope"] = ["../escape.py"]
        with self.assertRaises(ContractError):
            normalize_plan(plan)
        task["write_scope"] = ["C:/escape.py"]
        with self.assertRaises(ContractError):
            normalize_plan(plan)

    def test_executor_rejects_out_of_scope_file(self):
        class BadRunner:
            model = "bad-runner"
            role = "executor"

            def run(self, request, task):
                return {
                    "task_id": request["task_id"],
                    "attempt_id": request["attempt_id"],
                    "plan_version": request["plan_version"],
                    "input_hash": request["input_hash"],
                    "files": [{"path": "other/escape.py", "content": "x"}],
                    "test_results": {},
                }

        plan = build_plan_from_spec(demo_spec(), mode="enhanced")
        task = next(item for item in plan["tasks"] if item["task_id"] == "T-D000")
        request = make_request(plan, task, "T-D000-a1")
        with self.assertRaises(WriteScopeError):
            TaskExecutor(BadRunner()).execute(request, task)


class PlanCasTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = KernelStore(Path(self.directory.name) / "cas.sqlite3")

    def test_stale_revision_conflicts_then_advances(self):
        spec = demo_spec()
        plan = build_plan_from_spec(spec, mode="enhanced", revision=1)
        state = {"status": "running", "tasks": {}}
        self.store.create_run("cas-run", "CAS", plan, state, [])
        next_plan = build_plan_from_spec(
            spec, mode="enhanced", revision=2,
            parent_plan_id=plan["plan_version"])
        with self.assertRaises(RevisionConflict) as caught:
            self.store.save_plan("cas-run", next_plan, expected_revision=0)
        self.assertEqual(caught.exception.latest_revision, 1)
        saved = self.store.save_plan("cas-run", next_plan, expected_revision=1)
        self.assertEqual(saved["revision"], 2)
        self.assertEqual(
            [item["revision"] for item in self.store.plan_revisions("cas-run")],
            [1, 2],
        )


if __name__ == "__main__":
    unittest.main()
