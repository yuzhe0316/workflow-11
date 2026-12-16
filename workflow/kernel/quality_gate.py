"""B06 质量门：独立验收任务证据。

判定顺序与演示文稿第 13 页一致：

1. 存在阻断项 → ``REJECT``；
2. 无阻断项，但证据版本或输入快照过期 → ``REVALIDATION_REQUIRED``；
3. 其余情况 → ``ACCEPT``，保留非阻断发现。

质量门不执行任务、不修改任务状态，只返回 ``findings`` / ``defects`` /
``events``，由 B02 根据 ``decision`` 推进状态。
"""

from __future__ import annotations

from datetime import datetime, timezone

from .canonical import sha256_value
from .contracts import TERMINAL_STATES
from .executor import commit_for, within_scope


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _finding(finding_id: str, message: str, *, blocking: bool,
             evidence: str, severity: str | None = None) -> dict:
    return {
        "id": finding_id,
        "message": message,
        "blocking": blocking,
        "severity": severity or ("high" if blocking else "low"),
        "evidence": evidence,
    }


def review_task(plan: dict, task: dict, run_state: dict, result: dict,
                history_defects: list[dict] | None = None) -> dict:
    """复核一次任务执行结果。"""

    history_defects = [dict(item) for item in (history_defects or [])]
    findings: list[dict] = []
    task_id = task.get("task_id")
    result_task_id = result.get("task_id")
    plan_tasks = {item["task_id"]: item for item in plan.get("tasks", [])}

    if task_id not in plan_tasks:
        findings.append(_finding(
            "QG.PLAN.TASK", "任务不在当前计划中。", blocking=True,
            evidence=f"task_id={task_id}, plan={plan.get('plan_version')}",
        ))
    if result_task_id != task_id:
        findings.append(_finding(
            "QG.PLAN.OWNER", "结果所有者与任务不一致。", blocking=True,
            evidence=f"result.task_id={result_task_id}, task_id={task_id}",
        ))

    order = plan.get("order") or []
    if set(order) != set(plan_tasks):
        findings.append(_finding(
            "QG.PLAN.ORDER", "计划拓扑序没有覆盖全部任务。", blocking=True,
            evidence=f"order={len(order)}, tasks={len(plan_tasks)}",
        ))

    stale = False
    if result.get("plan_version") != plan.get("plan_version"):
        stale = True
        findings.append(_finding(
            "QG.VERSION.PLAN", "证据来自旧计划版本。", blocking=False,
            evidence=f"result={result.get('plan_version')}, current={plan.get('plan_version')}",
        ))
    if result.get("input_hash") != plan.get("input_hash"):
        stale = True
        findings.append(_finding(
            "QG.VERSION.SNAPSHOT", "输入快照哈希与当前计划不一致。", blocking=False,
            evidence=f"result={str(result.get('input_hash'))[:12]}, "
                     f"current={str(plan.get('input_hash'))[:12]}",
        ))
    if run_state.get("plan_revision") != plan.get("revision"):
        stale = True
        findings.append(_finding(
            "QG.VERSION.REVISION", "运行快照停留在旧计划修订。", blocking=False,
            evidence=f"run={run_state.get('plan_revision')}, plan={plan.get('revision')}",
        ))

    required_tests = list(task.get("required_test_ids") or [])
    test_results = result.get("test_results") or {}
    for test_id in required_tests:
        entry = test_results.get(test_id)
        if not entry:
            findings.append(_finding(
                f"QG.TEST.MISSING.{test_id}", f"缺少规定测试 {test_id}。",
                blocking=True,
                evidence=f"required={required_tests}, got={sorted(test_results)}",
            ))
            continue
        if entry.get("status") != "PASS":
            failed = [check["id"] for check in entry.get("checks", [])
                      if check.get("status") != "PASS"]
            findings.append(_finding(
                f"QG.TEST.FAILED.{test_id}", f"规定测试 {test_id} 未通过。",
                blocking=True,
                evidence=f"status={entry.get('status')}, failed={failed or 'all'}",
            ))

    artifacts = result.get("artifacts") or []
    if not artifacts:
        findings.append(_finding(
            "QG.EVIDENCE.ARTIFACTS", "执行结果没有可复核产物。", blocking=True,
            evidence="artifacts=0",
        ))
    expected_commit = commit_for(artifacts) if artifacts else ""
    if artifacts and result.get("candidate_commit") != expected_commit:
        findings.append(_finding(
            "QG.EVIDENCE.COMMIT", "候选提交引用与产物摘要不一致。", blocking=True,
            evidence=f"result={str(result.get('candidate_commit'))[:12]}, "
                     f"expected={expected_commit[:12]}",
        ))

    for artifact in artifacts:
        if not within_scope(artifact["path"], task.get("write_scope") or []):
            findings.append(_finding(
                "QG.SCOPE." + artifact["path"], "产物越过授权写入范围。", blocking=True,
                evidence=f"{artifact['path']} not in {task.get('write_scope')}",
            ))

    for violation in result.get("violations") or []:
        findings.append(_finding(
            f"QG.VIOLATION.{violation}", "执行器登记了契约违规。", blocking=True,
            evidence=violation,
        ))

    current_attempt = result.get("attempt_id")
    carried_defects = []
    for defect in history_defects:
        if defect.get("task_id") != task_id:
            carried_defects.append(defect)
            continue
        if defect.get("status") == "closed":
            carried_defects.append(defect)
            continue
        if defect.get("attempt_id") == current_attempt:
            carried_defects.append(defect)
            continue
        if defect.get("blocking", True):
            findings.append(_finding(
                f"QG.HISTORY.{defect.get('defect_id') or defect.get('id')}",
                "历史缺陷仍未关闭。", blocking=True,
                evidence=str(defect.get("summary") or defect.get("message") or ""),
            ))
        carried_defects.append(defect)

    blocking = [item["id"] for item in findings if item["blocking"]]
    if blocking:
        decision = "REJECT"
        event_type = "gate.rejected"
    elif stale:
        decision = "REVALIDATION_REQUIRED"
        event_type = "gate.revalidation_required"
    else:
        decision = "ACCEPT"
        event_type = "gate.accepted"

    defects = []
    now = _now()
    for defect in carried_defects:
        item = dict(defect)
        if item.get("task_id") == task_id and item.get("status") != "closed":
            if decision == "ACCEPT":
                item["status"] = "closed"
                item["closed_at"] = now
            else:
                item["status"] = "open"
        defects.append(item)
    for finding in findings:
        if not finding["blocking"]:
            continue
        defect = {
            "defect_id": "D-" + finding["id"],
            "task_id": task_id,
            "attempt_id": current_attempt,
            "status": "open",
            "blocking": True,
            "summary": finding["message"],
            "evidence": finding["evidence"],
            "created_at": now,
        }
        if not any(item.get("defect_id") == defect["defect_id"] for item in defects):
            defects.append(defect)

    reviewed_sha256 = sha256_value({
        "artifacts": [
            {"path": item["path"], "sha256": item["sha256"]} for item in artifacts
        ],
        "test_results": test_results,
        "candidate_commit": result.get("candidate_commit"),
        "plan_version": result.get("plan_version"),
        "input_hash": result.get("input_hash"),
    })
    return {
        "task_id": task_id,
        "attempt_id": current_attempt,
        "plan_version": plan.get("plan_version"),
        "decision": decision,
        "findings": findings,
        "blocking": blocking,
        "defects": defects,
        "events": [event_type],
        "reviewed_sha256": reviewed_sha256,
        "computed_at": now,
    }


def review_plan(plan: dict, requirements: list[dict] | None = None) -> dict:
    """计划级预检：需求覆盖、拓扑完整与任务所有者。"""

    findings = []
    tasks = plan.get("tasks") or []
    ids = [task["task_id"] for task in tasks]
    if len(ids) != len(set(ids)):
        findings.append(_finding("QG.PLAN.DUPLICATE", "计划存在重复任务编号。",
                                 blocking=True, evidence=f"tasks={len(ids)}"))
    if set(plan.get("order") or []) != set(ids):
        findings.append(_finding("QG.PLAN.COVERAGE", "拓扑序未覆盖全部任务。",
                                 blocking=True,
                                 evidence=f"order={len(plan.get('order') or [])}, "
                                          f"tasks={len(ids)}"))
    if requirements:
        referenced = {ref for task in tasks for ref in task.get("req_refs") or []}
        missing = [item["req_id"] for item in requirements
                   if item["req_id"] not in referenced]
        if missing:
            findings.append(_finding(
                "QG.PLAN.REQUIREMENTS", "存在未映射到任务的需求。", blocking=True,
                evidence=", ".join(missing),
            ))
    return {
        "plan_version": plan.get("plan_version"),
        "findings": findings,
        "blocking": [item["id"] for item in findings if item["blocking"]],
        "decision": "REJECT" if any(item["blocking"] for item in findings)
        else "ACCEPT",
    }


def is_terminal_status(status: str) -> bool:
    return status in TERMINAL_STATES
