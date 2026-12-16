"""11 项本地契约闭环检查（演示文稿第 17 页）。

每项检查独立使用临时数据库和确定性 mock 执行器，覆盖：

1. 规范化 JSON 与 SHA-256；
2. Kahn 拓扑排序与环检测；
3. 计划修订 CAS；
4. base / enhanced / hybrid 三种规划模式；
5. B06 三态判定；
6. 重试预算耗尽与失败传播；
7. 进程中断恢复不消耗预算；
8. 圆桌留言的派发边界与回复登记；
9. decision / checkpoint / join；
10. 事件回放一致与按 output_hash 因果回溯；
11. 讨论八阶段、有条件收敛、R1 与设计基线。
"""

from __future__ import annotations

import copy
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from .canonical import canonical_json, sha256_value
from .contracts import (
    DISCUSSION_STAGES,
    demo_spec,
    normalize_plan,
    normalize_r1,
    plan_digest,
)
from .discussion import run_discussion_demo
from .errors import ContractError, PlanError, RevisionConflict, RoundtableClosed
from .executor import TaskExecutor, make_request
from .orchestrator import TaskOrchestrator
from .planner import build_plan_from_spec, topological_sort
from .quality_gate import review_task
from .replay import causal_trace, rebuild
from .store import KernelStore

VERSION = "2026.12.10"


def _orchestrator(db: Path) -> TaskOrchestrator:
    return TaskOrchestrator(KernelStore(db))


def _plan_with_failure() -> dict:
    plan = build_plan_from_spec(demo_spec(), mode="enhanced")
    tasks = plan["tasks"]
    for task in tasks:
        if task["task_id"] == "T-D000":
            task["simulate"] = {
                "fail_tests": list(task["required_test_ids"]),
                "violations": [],
            }
            task["retry_budget"] = 0
    plan["input_hash"] = plan_digest(
        plan["tasks"], plan["spec_version"], plan["contract_version"])
    return normalize_plan(plan)


# ------------------------------------------------------------------ 检查实现


def check_canonical(db: Path) -> str:
    ordered = canonical_json({"b": 2, "a": {"y": 1, "x": 0}})
    reversed_input = canonical_json({"a": {"x": 0, "y": 1}, "b": 2})
    assert ordered == reversed_input, "键排序不稳定"
    assert ordered == '{"a":{"x":0,"y":1},"b":2}', ordered
    assert sha256_value({"a": 1, "b": 2}) == sha256_value({"b": 2, "a": 1})
    assert sha256_value({"a": 1}) != sha256_value({"a": 2})
    digest = sha256_value({"a": 1})
    assert len(digest) == 64 and all(ch in "0123456789abcdef" for ch in digest)

    plan = build_plan_from_spec(demo_spec(), mode="enhanced")
    recomputed = plan_digest(
        plan["tasks"], plan["spec_version"], plan["contract_version"])
    assert recomputed == plan["input_hash"], "input_hash 重算不一致"
    changed = copy.deepcopy(plan["tasks"])
    changed[0]["title"] += "（变更）"
    assert plan_digest(changed, plan["spec_version"],
                       plan["contract_version"]) != plan["input_hash"]
    return f"canonical={digest[:12]} input_hash={plan['input_hash'][:12]}"


def check_topology(db: Path) -> str:
    plan = build_plan_from_spec(demo_spec(), mode="enhanced")
    order = topological_sort(plan["tasks"])
    assert order == plan["order"], "拓扑序不稳定"
    position = {task_id: index for index, task_id in enumerate(order)}
    for task in plan["tasks"]:
        for dependency in task["depends_on"]:
            assert position[dependency] < position[task["task_id"]], \
                f"{task['task_id']} 位于依赖 {dependency} 之前"
    assert len(order) == len(plan["tasks"])

    cyclic = [
        {"task_id": "A", "title": "A", "depends_on": ["C"]},
        {"task_id": "B", "title": "B", "depends_on": ["A"]},
        {"task_id": "C", "title": "C", "depends_on": ["B"]},
    ]
    try:
        topological_sort(cyclic)
    except PlanError as error:
        assert "环" in str(error) or "cycle" in str(error).lower()
    else:
        raise AssertionError("依赖环没有被拒绝")

    missing = [
        {"task_id": "A", "title": "A", "depends_on": ["Z"]},
    ]
    try:
        topological_sort(missing)
    except PlanError:
        pass
    else:
        raise AssertionError("缺失依赖没有被拒绝")

    duplicate = [
        {"task_id": "A", "title": "A", "depends_on": []},
        {"task_id": "A", "title": "B", "depends_on": []},
    ]
    try:
        topological_sort(duplicate)
    except PlanError:
        pass
    else:
        raise AssertionError("重复任务编号没有被拒绝")
    return f"order={len(order)} tasks, cycle/missing/duplicate rejected"


def check_cas(db: Path) -> str:
    orchestrator = _orchestrator(db)
    spec = demo_spec()
    run = orchestrator.create("CAS 检查", spec, mode="enhanced",
                              run_id="verify-v03")
    store = orchestrator.store
    latest = store.latest_plan(run["run_id"])
    assert latest["revision"] == 1
    stale = build_plan_from_spec(spec, mode="enhanced", revision=2,
                                 parent_plan_id=latest["plan_version"])
    try:
        store.save_plan(run["run_id"], stale, expected_revision=0)
    except RevisionConflict as error:
        assert error.latest_revision == 1, error.latest_revision
    else:
        raise AssertionError("旧修订号写入没有触发 REVISION_CONFLICT")

    saved = store.save_plan(run["run_id"], stale, expected_revision=1)
    assert saved["revision"] == 2
    revisions = store.plan_revisions(run["run_id"])
    assert [item["revision"] for item in revisions] == [1, 2]
    try:
        store.save_plan(run["run_id"], stale, expected_revision=1)
    except RevisionConflict:
        pass
    else:
        raise AssertionError("相同修订号被重复写入")
    return "expected_revision=0 -> 409, expected_revision=1 -> r2"


def check_modes(db: Path) -> str:
    base = build_plan_from_spec(demo_spec(), mode="base")
    enhanced = build_plan_from_spec(demo_spec(), mode="enhanced")
    assert len(enhanced["tasks"]) > len(base["tasks"]), "enhanced 没有细化任务"
    enhanced_kinds = {task["kind"] for task in enhanced["tasks"]}
    assert "test" in enhanced_kinds and "test" not in {
        task["kind"] for task in base["tasks"]}
    for task in enhanced["tasks"]:
        if task["kind"] in ("operation", "test", "acceptance", "design"):
            assert task["write_scope"], f"{task['task_id']} 缺少写入范围"

    fallback = build_plan_from_spec(
        demo_spec(), mode="hybrid",
        supplement={"estimates": {"UNKNOWN-TASK": 30}})
    assert fallback["mode"] == "hybrid"
    assert fallback["supplement_applied"] is False

    hybrid = build_plan_from_spec(
        demo_spec(), mode="hybrid",
        supplement={
            "estimates": {"T-O001": 42},
            "extra_dependencies": {"T-L001": ["T-O001"]},
        })
    assert hybrid["supplement_applied"] is True
    task = next(item for item in hybrid["tasks"] if item["task_id"] == "T-O001")
    assert task.get("estimate_minutes") == 42
    label = next(item for item in hybrid["tasks"] if item["task_id"] == "T-L001")
    assert "T-O001" in label["depends_on"]
    return (f"base={len(base['tasks'])}, enhanced={len(enhanced['tasks'])}, "
            f"hybrid applied={hybrid['supplement_applied']}")


def _execute_task(plan: dict, task_id: str = "T-D000") -> tuple[dict, dict]:
    task = next(item for item in plan["tasks"] if item["task_id"] == task_id)
    request = make_request(plan, task, f"{task_id}-a1")
    result = TaskExecutor().execute(request, task)
    return task, result


def check_quality_verdicts(db: Path) -> str:
    plan = build_plan_from_spec(demo_spec(), mode="enhanced")
    task, result = _execute_task(plan)
    state = {"plan_revision": plan["revision"]}
    accepted = review_task(plan, task, state, result, [])
    assert accepted["decision"] == "ACCEPT", accepted["blocking"]

    rejected_result = copy.deepcopy(result)
    rejected_result["test_results"].pop(task["required_test_ids"][0])
    rejected = review_task(plan, task, state, rejected_result, [])
    assert rejected["decision"] == "REJECT"
    assert any(item.startswith("QG.TEST.MISSING.")
               for item in rejected["blocking"])

    stale_result = copy.deepcopy(result)
    stale_result["plan_version"] = "plan-r0"
    revalidation = review_task(plan, task, state, stale_result, [])
    assert revalidation["decision"] == "REVALIDATION_REQUIRED", \
        revalidation["decision"]
    assert not revalidation["blocking"]
    return "ACCEPT / REJECT / REVALIDATION_REQUIRED 三态均命中"


def check_retry_exhaustion(db: Path) -> str:
    orchestrator = _orchestrator(db)
    plan = _plan_with_failure()
    run = orchestrator.create_from_plan("重试耗尽", plan, run_id="verify-v06")
    finished = orchestrator.run(run["run_id"], max_steps=100)
    task = finished["state"]["tasks"]["T-D000"]
    assert task["status"] == "FAILED", task["status"]
    assert len(task["attempts"]) == 1, len(task["attempts"])
    assert task["retry_count"] == 0
    assert finished["state"]["tasks"]["T-D001"]["status"] == "BLOCKED"
    assert finished["state"]["tasks"]["T-I001"]["status"] == "BLOCKED"
    assert finished["state"]["tasks"]["T-E001"]["status"] == "SUCCEEDED"
    assert finished["status"] == "failed", finished["status"]
    assert any(event["type"] == "task.failed" and event["task_id"] == "T-D000"
               for event in finished["events"])
    return "预算 0 -> FAILED，依赖 BLOCKED，decision 走 fail 分支"


def check_interrupt_recovery(db: Path) -> str:
    orchestrator = _orchestrator(db)
    run = orchestrator.create("中断恢复", demo_spec(), mode="enhanced",
                              run_id="verify-v07")
    orchestrator.step(run["run_id"])
    orchestrator.step(run["run_id"])
    store = orchestrator.store
    current = store.get_run(run["run_id"])
    state = current["state"]
    assert state["tasks"]["T-D000"]["status"] == "SUCCEEDED"
    assert state["tasks"]["T-D001"]["status"] == "SUCCEEDED"

    victim = state["tasks"]["T-O001"]
    victim["status"] = "RUNNING"
    victim["attempts"].append({
        "attempt_id": "T-O001-a1",
        "status": "RUNNING",
        "started_at": "2026-12-10T00:00:00.000+00:00",
        "finished_at": None,
        "plan_version": state["plan_version"],
        "retry_count": 0,
        "message_ids": [],
        "result": None,
        "review": None,
        "error": None,
    })
    store.save_state(run["run_id"], state, [])

    recovered = orchestrator.recover(run["run_id"])
    victim = recovered["state"]["tasks"]["T-O001"]
    assert victim["status"] == "READY", victim["status"]
    assert victim["attempts"][-1]["status"] == "INTERRUPTED"
    assert victim["retry_count"] == 0, "中断不应消耗重试预算"
    finished = orchestrator.run(run["run_id"], max_steps=100)
    assert finished["status"] == "completed", finished["status"]
    assert finished["state"]["tasks"]["T-D000"]["status"] == "SUCCEEDED"
    assert any(event["type"] == "task.interrupted"
               for event in finished["events"])
    return "RUNNING -> INTERRUPTED -> READY，预算不消耗且已完成任务保留"


def check_roundtable(db: Path) -> str:
    orchestrator = _orchestrator(db)
    run = orchestrator.create("圆桌检查", demo_spec(), mode="enhanced",
                              run_id="verify-v08")
    run_id = run["run_id"]
    orchestrator.step(run_id)
    message = orchestrator.queue_message(run_id, "T-D001", "请补充失败原因。")
    assert message["status"] == "queued"
    result = orchestrator.step(run_id)
    attempt = result["state"]["tasks"]["T-D001"]["attempts"][-1]
    assert message["message_id"] in attempt["message_ids"]
    messages = orchestrator.store.messages(run_id, "T-D001")
    assert messages[0]["status"] == "applied"
    assert messages[0]["attempt_id"] == attempt["attempt_id"]
    replies = orchestrator.store.replies(run_id)
    assert any(reply["message_id"] == message["message_id"]
               and reply["attempt_id"] == attempt["attempt_id"]
               for reply in replies), "回复没有绑定本次尝试"

    try:
        orchestrator.queue_message(run_id, "T-D000", "迟到的留言")
    except RoundtableClosed as error:
        assert error.code == "roundtable_closed"
    else:
        raise AssertionError("已过派发边界的任务仍接受留言")
    return f"{message['message_id']} applied to {attempt['attempt_id']}，越界返回 409"


def check_control_nodes(db: Path) -> str:
    orchestrator = _orchestrator(db)
    run = orchestrator.create("控制节点", demo_spec(), mode="enhanced",
                              run_id="verify-v09")
    finished = orchestrator.run(run["run_id"], max_steps=100)
    state = finished["state"]
    assert finished["status"] == "completed"
    assert state["checkpoints"], "没有保存检查点"
    selected = state["selected_paths"].get("T-K001")
    assert selected and selected["path"] == "pass", selected
    assert state["tasks"]["T-E001"]["status"] == "BLOCKED"
    assert state["tasks"]["T-I001"]["status"] == "SUCCEEDED"
    assert state["tasks"]["T-J001"]["status"] == "SUCCEEDED"
    assert state["tasks"]["T-L001"]["status"] == "SUCCEEDED"
    kinds = {event["type"] for event in finished["events"]}
    for required in ("checkpoint.saved", "decision.selected", "join.completed"):
        assert required in kinds, required
    return (f"checkpoint={len(state['checkpoints'])}, decision=pass, "
            f"join/delivery=SUCCEEDED")


def check_replay(db: Path) -> str:
    orchestrator = _orchestrator(db)
    run = orchestrator.create("回放检查", demo_spec(), mode="enhanced",
                              run_id="verify-v10")
    finished = orchestrator.run(run["run_id"], max_steps=100)
    store = orchestrator.store
    rebuilt = rebuild(store, run["run_id"])
    assert rebuilt["complete"] and not rebuilt["gaps"]
    assert rebuilt["matches"], rebuilt["mismatches"]
    assert rebuilt["applied_state_events"] > 0
    calls = store.calls(run["run_id"])
    assert calls, "没有登记模型调用"
    trace = causal_trace(store, run["run_id"], calls[0]["output_hash"])
    assert trace["found"] is True
    assert trace["input_snapshot"]["input_hash"] == calls[0]["input_hash"]
    assert finished["version"] == store.get_run(run["run_id"])["version"]
    return (f"events={rebuilt['events']} replay matches，"
            f"output_hash -> {calls[0]['call_id']}")


def check_discussion(db: Path) -> str:
    state = run_discussion_demo()
    assert state["stage"] == "COMPLETED"
    first_seen = []
    for item in state["stages"]:
        if not first_seen or first_seen[-1] != item["stage"]:
            if item["stage"] not in first_seen:
                first_seen.append(item["stage"])
    assert first_seen == list(DISCUSSION_STAGES), first_seen
    assert len(state["consensus_history"]) >= 2
    assert state["consensus_history"][0]["passed"] is False
    assert state["consensus_history"][1]["passed"] is True
    assert state["consensus_history"][1]["conditional"] is True

    r1 = state["r1"]
    digest = sha256_value({
        "revision": r1["revision"],
        "requirements": r1["requirements"],
        "signoffs": r1["signoffs"],
    })
    assert digest == r1["r1_sha256"]
    baseline = state["design_baseline"]
    assert baseline["r1_sha256"] == r1["r1_sha256"]
    assert state["structural_review"]["passed"] is True
    assert state["semantic_review"]["passed"] is True
    assert any(item["objection_id"] == "O005" and item["open"]
               for item in state["objections"]), "剩余问题没有保留"

    tampered = copy.deepcopy(r1)
    tampered["requirements"][0]["acceptance"] += "（篡改）"
    try:
        normalize_r1(tampered)
    except ContractError:
        pass
    else:
        raise AssertionError("R1 内容被篡改后仍通过摘要校验")
    return (f"8 阶段，R1={r1['r1_sha256'][:12]}，"
            f"design={baseline['sha256'][:12]}，O005 保留")


CHECKS: list[tuple[str, str, Callable[[Path], str]]] = [
    ("V01", "规范化 JSON 与内容摘要", check_canonical),
    ("V02", "Kahn 拓扑排序与环检测", check_topology),
    ("V03", "计划修订 CAS 冲突", check_cas),
    ("V04", "三种规划模式与 hybrid 回退", check_modes),
    ("V05", "质量门三态判定", check_quality_verdicts),
    ("V06", "重试预算耗尽与失败传播", check_retry_exhaustion),
    ("V07", "进程中断恢复不消耗预算", check_interrupt_recovery),
    ("V08", "圆桌留言派发边界与回复登记", check_roundtable),
    ("V09", "decision / checkpoint / join", check_control_nodes),
    ("V10", "事件回放一致与因果回溯", check_replay),
    ("V11", "讨论八阶段、R1 与设计基线", check_discussion),
]


def run_verification() -> dict:
    started = time.perf_counter()
    results = []
    with tempfile.TemporaryDirectory(prefix="kernel-verify-") as directory:
        db = Path(directory) / "contracts.sqlite3"
        for check_id, title, func in CHECKS:
            check_started = time.perf_counter()
            try:
                detail = func(db)
                passed = True
                error = None
            except Exception as exc:  # 逐项记录失败，继续跑其余检查
                passed = False
                detail = ""
                error = f"{type(exc).__name__}: {exc}"
                if not isinstance(exc, (AssertionError, ContractError, PlanError,
                                        RevisionConflict, RoundtableClosed)):
                    error += "\n" + traceback.format_exc(limit=2)
            results.append({
                "id": check_id,
                "title": title,
                "passed": passed,
                "detail": detail,
                "error": error,
                "duration_ms": max(1, int((time.perf_counter() - check_started) * 1000)),
            })
    passed = sum(1 for item in results if item["passed"])
    return {
        "version": VERSION,
        "passed": passed,
        "total": len(results),
        "ok": passed == len(results),
        "checks": results,
        "duration_ms": max(1, int((time.perf_counter() - started) * 1000)),
    }
