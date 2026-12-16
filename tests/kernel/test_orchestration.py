import copy
import tempfile
import unittest
from pathlib import Path

from workflow.kernel.contracts import demo_spec, normalize_plan, plan_digest
from workflow.kernel.errors import RoundtableClosed
from workflow.kernel.executor import TaskExecutor, make_request
from workflow.kernel.orchestrator import TaskOrchestrator
from workflow.kernel.quality_gate import review_task
from workflow.kernel.replay import causal_trace, rebuild
from workflow.kernel.store import KernelStore


def plan_with_test_failure(retry_budget=0):
    plan = build_enhanced()
    for task in plan["tasks"]:
        if task["task_id"] == "T-D000":
            task["simulate"] = {
                "fail_tests": list(task["required_test_ids"]),
                "violations": [],
            }
            task["retry_budget"] = retry_budget
    plan["input_hash"] = plan_digest(
        plan["tasks"], plan["spec_version"], plan["contract_version"])
    return normalize_plan(plan)


def build_enhanced():
    from workflow.kernel.planner import build_plan_from_spec

    return build_plan_from_spec(demo_spec(), mode="enhanced")


class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = KernelStore(Path(self.directory.name) / "kernel.sqlite3")
        self.orchestrator = TaskOrchestrator(self.store)

    def test_complete_run_decision_checkpoint_join(self):
        run = self.orchestrator.create("完整运行", demo_spec(),
                                       mode="enhanced", run_id="run-full")
        finished = self.orchestrator.run(run["run_id"], max_steps=100)
        state = finished["state"]
        self.assertEqual(finished["status"], "completed")
        self.assertEqual(finished["steps"], 19)
        self.assertEqual(len(state["tasks"]), 23)
        self.assertEqual(state["checkpoints"][0]["checkpoint_id"].startswith("CK-"), True)
        self.assertEqual(state["selected_paths"]["T-K001"]["path"], "pass")
        self.assertEqual(state["tasks"]["T-E001"]["status"], "BLOCKED")
        self.assertEqual(state["tasks"]["T-I001"]["status"], "SUCCEEDED")
        self.assertEqual(state["tasks"]["T-J001"]["status"], "SUCCEEDED")
        self.assertEqual(state["tasks"]["T-L001"]["status"], "SUCCEEDED")
        event_types = {event["type"] for event in finished["events"]}
        self.assertTrue({"checkpoint.saved", "decision.selected",
                         "join.completed", "run.finished"} <= event_types)
        self.assertEqual(self.store.gaps(run["run_id"]), [])
        self.assertEqual(len(self.store.calls(run["run_id"])), finished["steps"])

    def test_replay_matches_and_causal_trace(self):
        run = self.orchestrator.create("回放", demo_spec(), mode="enhanced",
                                       run_id="run-replay")
        self.orchestrator.run(run["run_id"], max_steps=100)
        rebuilt = rebuild(self.store, run["run_id"])
        self.assertTrue(rebuilt["complete"])
        self.assertEqual(rebuilt["gaps"], [])
        self.assertTrue(rebuilt["matches"], rebuilt["mismatches"])
        call = self.store.calls(run["run_id"])[0]
        trace = causal_trace(self.store, run["run_id"], call["output_hash"])
        self.assertTrue(trace["found"])
        self.assertEqual(trace["input_snapshot"]["input_hash"], call["input_hash"])

    def test_quality_gate_three_verdicts(self):
        plan = build_enhanced()
        task = next(item for item in plan["tasks"] if item["task_id"] == "T-D000")
        request = make_request(plan, task, "T-D000-a1")
        result = TaskExecutor().execute(request, task)
        state = {"plan_revision": plan["revision"]}

        accepted = review_task(plan, task, state, result, [])
        self.assertEqual(accepted["decision"], "ACCEPT")

        rejected_result = copy.deepcopy(result)
        rejected_result["test_results"].pop(task["required_test_ids"][0])
        rejected = review_task(plan, task, state, rejected_result, [])
        self.assertEqual(rejected["decision"], "REJECT")
        self.assertTrue(rejected["blocking"])

        stale_result = copy.deepcopy(result)
        stale_result["plan_version"] = "plan-r0"
        revalidation = review_task(plan, task, state, stale_result, [])
        self.assertEqual(revalidation["decision"], "REVALIDATION_REQUIRED")
        self.assertFalse(revalidation["blocking"])

    def test_retry_budget_is_consumed_then_failed(self):
        orchestrator = TaskOrchestrator(
            KernelStore(self.store.path))
        run = orchestrator.create_from_plan(
            "重试", plan_with_test_failure(retry_budget=1), run_id="run-retry")
        finished = orchestrator.run(run["run_id"], max_steps=100)
        task = finished["state"]["tasks"]["T-D000"]
        self.assertEqual(task["status"], "FAILED")
        self.assertEqual(task["retry_count"], 1)
        self.assertEqual(len(task["attempts"]), 2)
        self.assertEqual(finished["state"]["tasks"]["T-D001"]["status"], "BLOCKED")
        self.assertEqual(finished["status"], "failed")
        retries = [event for event in finished["events"]
                   if event["type"] == "task.retry"]
        self.assertEqual(len(retries), 1)

    def test_interrupt_recovery_keeps_completed_tasks_and_budget(self):
        run = self.orchestrator.create("恢复", demo_spec(), mode="enhanced",
                                       run_id="run-recover")
        self.orchestrator.step(run["run_id"])
        self.orchestrator.step(run["run_id"])
        state = self.store.get_run(run["run_id"])["state"]
        victim = state["tasks"]["T-O001"]
        victim["status"] = "RUNNING"
        victim["attempts"].append({
            "attempt_id": "T-O001-a1",
            "status": "RUNNING",
            "retry_count": 0,
            "message_ids": [],
        })
        self.store.save_state(run["run_id"], state, [])

        recovered = self.orchestrator.recover(run["run_id"])
        victim = recovered["state"]["tasks"]["T-O001"]
        self.assertEqual(victim["status"], "READY")
        self.assertEqual(victim["attempts"][-1]["status"], "INTERRUPTED")
        self.assertEqual(victim["retry_count"], 0)
        finished = self.orchestrator.run(run["run_id"], max_steps=100)
        self.assertEqual(finished["status"], "completed")
        self.assertEqual(finished["state"]["tasks"]["T-D000"]["status"], "SUCCEEDED")
        self.assertEqual(finished["state"]["tasks"]["T-D001"]["status"], "SUCCEEDED")

    def test_roundtable_message_boundary_and_reply(self):
        run = self.orchestrator.create("圆桌", demo_spec(), mode="enhanced",
                                       run_id="run-chat")
        self.orchestrator.step(run["run_id"])
        message = self.orchestrator.queue_message(
            run["run_id"], "T-D001", "请补充失败原因。")
        self.assertEqual(message["status"], "queued")
        result = self.orchestrator.step(run["run_id"])
        attempt = result["state"]["tasks"]["T-D001"]["attempts"][-1]
        self.assertIn(message["message_id"], attempt["message_ids"])
        stored = self.store.messages(run["run_id"], "T-D001")[0]
        self.assertEqual(stored["status"], "applied")
        self.assertEqual(stored["attempt_id"], attempt["attempt_id"])
        self.assertTrue(any(
            reply["message_id"] == message["message_id"]
            and reply["attempt_id"] == attempt["attempt_id"]
            for reply in self.store.replies(run["run_id"])
        ))

        with self.assertRaises(RoundtableClosed) as caught:
            self.orchestrator.queue_message(run["run_id"], "T-D000", "迟到")
        self.assertEqual(caught.exception.code, "roundtable_closed")


if __name__ == "__main__":
    unittest.main()
