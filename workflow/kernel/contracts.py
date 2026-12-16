"""契约校验：讨论、任务、计划、执行与设计规格。

演示文稿第 4、5、8、9、10、12、13 页反复强调同一件事：

> 模型输出不是状态，只有经过适配器字段、值域和引用校验之后才写入黑板。

本模块把这些约束落成纯函数。所有函数成功时返回**规范化副本**，失败时抛出
``ContractError``，调用方不得把未校验的原始返回体直接落库。
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from .canonical import sha256_value
from .errors import ContractError

# ------------------------------------------------------------------ 枚举

ROLES = ("product", "user", "architect", "challenger")
ROLE_LABELS = {
    "product": "产品经理",
    "user": "用户研究员",
    "architect": "技术架构师",
    "challenger": "质疑者",
}

STANCES = ("Agree", "Conditional", "Disagree", "Pending")
DISCUSSION_STAGES = (
    "INTAKE",
    "DIVERGE",
    "CLUSTER",
    "CRITIQUE",
    "EVALUATE",
    "PROPOSAL_REVIEW",
    "HUMAN_CONFIRMATION",
    "COMPLETED",
)
OBJECTION_CATEGORIES = ("fact", "value", "tradeoff")
SEVERITIES = ("low", "medium", "high")

TASK_MODES = ("base", "enhanced", "hybrid")
TASK_KINDS = (
    "design",
    "operation",
    "test",
    "acceptance",
    "integration",
    "delivery",
    "escalation",
    "manual",
    "control",
)
CONTROL_KINDS = ("none", "decision", "checkpoint", "join")
TASK_STATES = (
    "WAITING_DEPENDENCY",
    "READY",
    "RUNNING",
    "REVIEWING",
    "RETRYING",
    "SUCCEEDED",
    "FAILED",
    "BLOCKED",
)
TERMINAL_STATES = ("SUCCEEDED", "FAILED", "BLOCKED")
GATE_DECISIONS = ("ACCEPT", "REJECT", "REVALIDATION_REQUIRED")
REVIEW_VERDICTS = ("pass", "conditional", "reject")

DESIGN_BLOCKS = (
    "operations",
    "errors",
    "field_bounds",
    "response_envelope",
    "data_model",
    "nonfunctional",
)

TASK_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")


# ------------------------------------------------------------------ 基础校验


def _fail(message: str) -> None:
    raise ContractError(message)


def _object(value: Any, name: str) -> dict:
    if not isinstance(value, dict):
        _fail(f"{name} 必须是 JSON 对象。")
    return value


def _text(value: Any, name: str, limit: int = 4000, required: bool = True) -> str:
    if not isinstance(value, str):
        _fail(f"{name} 必须是字符串。")
    value = value.strip()
    if required and not value:
        _fail(f"{name} 不能为空。")
    if len(value) > limit:
        _fail(f"{name} 超出 {limit} 字符上限。")
    return value


def _raw_text(value: Any, name: str, limit: int = 4000,
              required: bool = True) -> str:
    """保留首尾空白的内容字段（文件正文的摘要必须对原文计算）。"""

    if not isinstance(value, str):
        _fail(f"{name} 必须是字符串。")
    if required and not value:
        _fail(f"{name} 不能为空。")
    if len(value) > limit:
        _fail(f"{name} 超出 {limit} 字符上限。")
    return value


def _string_list(value: Any, name: str, limit: int = 64,
                 allow_empty: bool = True) -> list[str]:
    if value is None:
        value = []
    if not isinstance(value, list) or len(value) > limit:
        _fail(f"{name} 必须是长度不超过 {limit} 的数组。")
    result = []
    for index, item in enumerate(value):
        text = _text(item, f"{name}[{index}]", 500)
        if text not in result:
            result.append(text)
    if not allow_empty and not result:
        _fail(f"{name} 不能为空。")
    return result


def _integer(value: Any, name: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        _fail(f"{name} 必须是 {minimum}..{maximum} 的整数。")
    return value


def _enum(value: Any, name: str, choices: Iterable[str]) -> str:
    choices = tuple(choices)
    if value not in choices:
        _fail(f"{name} 必须是 {', '.join(choices)} 之一。")
    return value


def _relative_path(path: str, name: str) -> str:
    path = _text(path, name, 500)
    normalized = path.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        _fail(f"{name} 必须是相对路径：{path}")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        _fail(f"{name} 不允许越过工作区：{path}")
    if not parts:
        _fail(f"{name} 不能是空路径。")
    return "/".join(parts)


# ------------------------------------------------------------------ 摘要口径


def plan_digest(tasks: list[dict], spec_version: str, contract_version: str) -> str:
    """计划输入哈希：只覆盖任务、规格版本和契约版本（演示文稿第 10 页）。"""

    return sha256_value({
        "tasks": tasks,
        "spec_version": spec_version,
        "contract_version": contract_version,
    })


# ------------------------------------------------------------------ 任务 / 计划


def normalize_task(raw: Any) -> dict:
    item = _object(raw, "task")
    task_id = _text(item.get("task_id"), "task.task_id", 64)
    if not TASK_ID_RE.match(task_id):
        _fail(f"task_id 格式不合法：{task_id}")
    kind = _enum(item.get("kind", "operation"), "task.kind", TASK_KINDS)
    control = _enum(item.get("control", "none"), "task.control", CONTROL_KINDS)

    write_scope = [
        _relative_path(path, f"task[{task_id}].write_scope[{index}]")
        for index, path in enumerate(item.get("write_scope") or [])
    ]
    if len(write_scope) > 50:
        _fail(f"task[{task_id}].write_scope 超出 50 项上限。")

    task = {
        "task_id": task_id,
        "title": _text(item.get("title"), f"task[{task_id}].title", 240),
        "kind": kind,
        "depends_on": _string_list(item.get("depends_on"), f"task[{task_id}].depends_on"),
        "req_refs": _string_list(item.get("req_refs"), f"task[{task_id}].req_refs"),
        "design_refs": _string_list(item.get("design_refs"), f"task[{task_id}].design_refs"),
        "required_test_ids": _string_list(
            item.get("required_test_ids"), f"task[{task_id}].required_test_ids"),
        "write_scope": write_scope,
        "retry_budget": _integer(item.get("retry_budget", 1),
                                 f"task[{task_id}].retry_budget", 0, 5),
        "timeout_seconds": _integer(item.get("timeout_seconds", 120),
                                    f"task[{task_id}].timeout_seconds", 5, 3600),
        "control": control,
    }
    if task_id in task["depends_on"]:
        _fail(f"task[{task_id}] 不能依赖自身。")
    if "estimate_minutes" in item:
        task["estimate_minutes"] = _integer(
            item["estimate_minutes"], f"task[{task_id}].estimate_minutes", 1, 10000)
    if "simulate" in item:
        simulate = _object(item["simulate"], f"task[{task_id}].simulate")
        task["simulate"] = {
            "fail_tests": _string_list(simulate.get("fail_tests"),
                                       f"task[{task_id}].simulate.fail_tests"),
            "violations": _string_list(simulate.get("violations"),
                                       f"task[{task_id}].simulate.violations"),
        }
    if control == "decision":
        decision = _object(item.get("decision"), f"task[{task_id}].decision")
        pass_to = _string_list(decision.get("pass_to"),
                               f"task[{task_id}].decision.pass_to", allow_empty=False)
        fail_to = _string_list(decision.get("fail_to"),
                               f"task[{task_id}].decision.fail_to", allow_empty=False)
        task["decision"] = {"pass_to": pass_to, "fail_to": fail_to}
    elif control in ("checkpoint", "join"):
        task["decision"] = None
    return task


def normalize_plan(raw: Any) -> dict:
    plan = _object(raw, "plan")
    tasks = [normalize_task(item) for item in plan.get("tasks") or []]
    if not tasks:
        _fail("plan.tasks 至少需要一个任务。")
    ids = [task["task_id"] for task in tasks]
    if len(ids) != len(set(ids)):
        _fail("plan.tasks 存在重复 task_id。")
    known = set(ids)
    for task in tasks:
        for dependency in task["depends_on"]:
            if dependency not in known:
                _fail(f"task[{task['task_id']}] 依赖不存在的任务 {dependency}。")
        if task["control"] == "decision":
            for branch in task["decision"]["pass_to"] + task["decision"]["fail_to"]:
                if branch not in known:
                    _fail(f"decision[{task['task_id']}] 分支引用不存在的任务 {branch}。")
                if branch == task["task_id"]:
                    _fail(f"decision[{task['task_id']}] 不能把自身作为分支。")

    order = _string_list(plan.get("order"), "plan.order", allow_empty=False)
    if len(order) != len(ids) or set(order) != known:
        _fail("plan.order 必须恰好包含全部任务且不重复。")
    seen: set[str] = set()
    for task_id in order:
        task = next(item for item in tasks if item["task_id"] == task_id)
        missing = [dep for dep in task["depends_on"] if dep not in seen]
        if missing:
            _fail(f"plan.order 不是拓扑序：{task_id} 位于依赖 {missing} 之前。")
        seen.add(task_id)

    spec_version = _text(plan.get("spec_version", "spec-1"), "plan.spec_version", 200)
    contract_version = _text(plan.get("contract_version", "contract-1"),
                             "plan.contract_version", 200)
    expected_hash = plan_digest(tasks, spec_version, contract_version)
    input_hash = plan.get("input_hash", expected_hash)
    if input_hash != expected_hash:
        _fail("plan.input_hash 与任务 / 规格版本 / 契约版本不一致。")

    return {
        "plan_version": _text(plan.get("plan_version"), "plan.plan_version", 100),
        "revision": _integer(plan.get("revision", 1), "plan.revision", 1, 1_000_000),
        "parent_plan_id": plan.get("parent_plan_id") or None,
        "mode": _enum(plan.get("mode", "base"), "plan.mode", TASK_MODES),
        "spec_version": spec_version,
        "contract_version": contract_version,
        "tasks": tasks,
        "order": order,
        "input_hash": input_hash,
        "created_at": _text(plan.get("created_at", ""), "plan.created_at", 100,
                            required=False),
        "supplement_applied": bool(plan.get("supplement_applied", False)),
    }


def _assert_acyclic(tasks: list[dict]) -> None:
    """独立的环检测，用于校验外部传入的计划（Kahn + 最小堆）。"""

    import heapq

    graph = {task["task_id"]: [] for task in tasks}
    indegree = {task["task_id"]: 0 for task in tasks}
    for task in tasks:
        for dependency in task["depends_on"]:
            graph[dependency].append(task["task_id"])
            indegree[task["task_id"]] += 1
    heap = [task_id for task_id, value in indegree.items() if value == 0]
    heapq.heapify(heap)
    visited = 0
    while heap:
        node = heapq.heappop(heap)
        visited += 1
        for successor in graph[node]:
            indegree[successor] -= 1
            if indegree[successor] == 0:
                heapq.heappush(heap, successor)
    if visited != len(tasks):
        _fail("plan.tasks 存在依赖环。")


# ------------------------------------------------------------------ 执行契约


def normalize_execution_request(raw: Any) -> dict:
    request = _object(raw, "request")
    return {
        "task_id": _text(request.get("task_id"), "request.task_id", 64),
        "attempt_id": _text(request.get("attempt_id"), "request.attempt_id", 80),
        "plan_version": _text(request.get("plan_version"), "request.plan_version", 100),
        "input_hash": _text(request.get("input_hash"), "request.input_hash", 128),
        "input_snapshot": _object(request.get("input_snapshot", {}),
                                  "request.input_snapshot"),
        "write_scope": [
            _relative_path(path, "request.write_scope")
            for path in request.get("write_scope") or []
        ],
        "required_test_ids": _string_list(
            request.get("required_test_ids"), "request.required_test_ids"),
        "timeout_seconds": _integer(request.get("timeout_seconds", 120),
                                    "request.timeout_seconds", 5, 3600),
        "roundtable_messages": _string_list(
            request.get("roundtable_messages"), "request.roundtable_messages"),
    }


def normalize_test_results(raw: Any) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        _fail("result.test_results 必须是对象。")
    result = {}
    for test_id, value in raw.items():
        _text(test_id, "test_id", 100)
        entry = _object(value, f"result.test_results[{test_id}]")
        checks = entry.get("checks") or []
        if not isinstance(checks, list):
            _fail(f"test_results[{test_id}].checks 必须是数组。")
        normalized = []
        for index, check in enumerate(checks):
            item = _object(check, f"test_results[{test_id}].checks[{index}]")
            normalized.append({
                "id": _text(item.get("id", f"{test_id}.{index + 1}"),
                            "check.id", 200),
                "status": _enum(item.get("status", "PASS"), "check.status",
                                ("PASS", "FAIL", "SKIP")),
                "evidence": _text(item.get("evidence", ""), "check.evidence", 1000,
                                  required=False),
            })
        status = entry.get("status")
        if status is None:
            status = "PASS" if normalized and all(
                item["status"] == "PASS" for item in normalized) else "FAIL"
        result[test_id] = {
            "status": _enum(status, "test.status", ("PASS", "FAIL", "SKIP")),
            "checks": normalized,
        }
    return result


def normalize_execution_result(raw: Any) -> dict:
    result = _object(raw, "result")
    artifacts = []
    for index, item in enumerate(result.get("artifacts") or []):
        artifact = _object(item, f"result.artifacts[{index}]")
        artifacts.append({
            "path": _relative_path(artifact.get("path"),
                                   f"result.artifacts[{index}].path"),
            "sha256": _text(artifact.get("sha256"), f"result.artifacts[{index}].sha256",
                            128),
            "bytes": _integer(artifact.get("bytes", 0),
                              f"result.artifacts[{index}].bytes", 0, 10_000_000),
            "content": _raw_text(artifact.get("content", ""),
                                f"result.artifacts[{index}].content", 100_000,
                                required=False),
        })
    return {
        "task_id": _text(result.get("task_id"), "result.task_id", 64),
        "attempt_id": _text(result.get("attempt_id"), "result.attempt_id", 80),
        "plan_version": _text(result.get("plan_version"), "result.plan_version", 100),
        "input_hash": _text(result.get("input_hash"), "result.input_hash", 128),
        "artifacts": artifacts,
        "test_results": normalize_test_results(result.get("test_results")),
        "candidate_commit": _text(result.get("candidate_commit", ""),
                                  "result.candidate_commit", 128,
                                  required=False),
        "violations": _string_list(result.get("violations"), "result.violations"),
        "replies": _normalize_replies(result.get("replies")),
        "usage": _object(result.get("usage", {}), "result.usage"),
        "runner": _text(result.get("runner", "mock"), "result.runner", 40,
                        required=False),
    }


def _normalize_replies(raw: Any) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        _fail("result.replies 必须是数组。")
    replies = []
    for index, item in enumerate(raw):
        reply = _object(item, f"result.replies[{index}]")
        replies.append({
            "message_id": _text(reply.get("message_id"),
                                f"result.replies[{index}].message_id", 100),
            "content": _text(reply.get("content"),
                             f"result.replies[{index}].content", 4000),
        })
    return replies


# ------------------------------------------------------------------ 讨论契约


def normalize_claim(raw: Any) -> dict:
    claim = _object(raw, "claim")
    return {
        "claim_id": _text(claim.get("claim_id"), "claim.claim_id", 64),
        "role": _enum(claim.get("role"), "claim.role", ROLES),
        "claim": _text(claim.get("claim"), "claim.claim", 4000),
        "reason": _text(claim.get("reason", ""), "claim.reason", 2000,
                        required=False),
        "evidence": _text(claim.get("evidence", ""), "claim.evidence", 2000,
                          required=False),
        "assumptions": _string_list(claim.get("assumptions"), "claim.assumptions"),
        "impact": _text(claim.get("impact", ""), "claim.impact", 1000,
                        required=False),
    }


def normalize_critique(raw: Any, claim_ids: Iterable[str] = (),
                       open_objection_ids: Iterable[str] = ()) -> dict:
    critique = _object(raw, "critique")
    claims = set(claim_ids)
    objections = []
    for index, item in enumerate(critique.get("objections") or []):
        objection = _object(item, f"critique.objections[{index}]")
        target_id = _text(objection.get("target_id"), "objection.target_id", 64)
        if claims and target_id not in claims:
            _fail(f"objection.target_id 必须指向已有观点：{target_id}")
        objections.append({
            "target_id": target_id,
            "category": _enum(objection.get("category"), "objection.category",
                              OBJECTION_CATEGORIES),
            "content": _text(objection.get("content"), "objection.content", 2000),
            "severity": _enum(objection.get("severity"), "objection.severity",
                              SEVERITIES),
            "evidence": _text(objection.get("evidence", ""), "objection.evidence",
                              2000, required=False),
            "open": bool(objection.get("open", True)),
        })

    resolved = _string_list(critique.get("resolved_ids"),
                            "critique.resolved_ids")
    known_open = set(open_objection_ids)
    if known_open:
        for objection_id in resolved:
            if objection_id not in known_open:
                _fail(f"resolved_ids 只能引用当前开放异议：{objection_id}")

    reasons = critique.get("resolution_reasons") or {}
    if not isinstance(reasons, dict):
        _fail("critique.resolution_reasons 必须是对象。")
    normalized_reasons = {}
    for objection_id in resolved:
        reason = reasons.get(objection_id)
        if not isinstance(reason, str) or not reason.strip():
            _fail(f"异议 {objection_id} 缺少复核理由。")
        normalized_reasons[objection_id] = reason.strip()

    stance = _object(critique.get("stance"), "critique.stance")
    return {
        "role": _enum(critique.get("role"), "critique.role", ROLES),
        "reason": _text(critique.get("reason", ""), "critique.reason", 2000,
                        required=False),
        "objections": objections,
        "resolved_ids": resolved,
        "resolution_reasons": normalized_reasons,
        "stance": {
            "stance": _enum(stance.get("stance"), "stance.stance", STANCES),
            "reason": _text(stance.get("reason"), "stance.reason", 2000),
        },
    }


def normalize_review(raw: Any, reviewed_sha256: str | None = None) -> dict:
    review = _object(raw, "review")
    digest = _text(review.get("reviewed_sha256"), "review.reviewed_sha256", 128)
    if reviewed_sha256 is not None and digest != reviewed_sha256:
        _fail("review.reviewed_sha256 与被审内容摘要不一致。")
    return {
        "role": _enum(review.get("role"), "review.role", ROLES),
        "reviewed_sha256": digest,
        "verdict": _enum(review.get("verdict"), "review.verdict", REVIEW_VERDICTS),
        "reason": _text(review.get("reason"), "review.reason", 2000),
    }


def normalize_signoffs(raw: Any, roles: Iterable[str] = ROLES) -> list[dict]:
    if not isinstance(raw, list):
        _fail("signoffs 必须是数组。")
    expected = set(roles)
    seen = set()
    signoffs = []
    for index, item in enumerate(raw):
        entry = _object(item, f"signoffs[{index}]")
        role = _enum(entry.get("role"), "signoff.role", ROLES)
        if role in seen:
            _fail(f"角色 {role} 重复签核。")
        if role not in expected:
            _fail(f"签核角色 {role} 不在本次范围内。")
        seen.add(role)
        signoffs.append({
            "role": role,
            "stance": _enum(entry.get("stance"), "signoff.stance", STANCES),
            "reason": _text(entry.get("reason"), "signoff.reason", 2000),
        })
    missing = expected - seen
    if missing:
        _fail(f"缺少角色签核：{', '.join(sorted(missing))}")
    return signoffs


def normalize_requirements(raw: Any) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        _fail("requirements 至少需要一条需求。")
    requirements = []
    seen = set()
    for index, item in enumerate(raw):
        entry = _object(item, f"requirements[{index}]")
        req_id = _text(entry.get("req_id"), "requirement.req_id", 64)
        if req_id in seen:
            _fail(f"重复需求编号：{req_id}")
        seen.add(req_id)
        requirements.append({
            "req_id": req_id,
            "title": _text(entry.get("title"), "requirement.title", 240),
            "acceptance": _text(entry.get("acceptance"),
                                "requirement.acceptance", 4000),
            "design_refs": _string_list(entry.get("design_refs"),
                                        f"requirement[{req_id}].design_refs"),
            "source_ids": _string_list(entry.get("source_ids"),
                                       f"requirement[{req_id}].source_ids"),
            "deferred": _string_list(entry.get("deferred"),
                                     f"requirement[{req_id}].deferred"),
        })
    return requirements


def normalize_r1(raw: Any) -> dict:
    baseline = _object(raw, "r1")
    requirements = normalize_requirements(baseline.get("requirements"))
    signoffs = normalize_signoffs(baseline.get("signoffs"))
    disagree = [item["role"] for item in signoffs if item["stance"] == "Disagree"]
    if disagree:
        _fail(f"存在不同意签核，不能发布 R1：{', '.join(disagree)}")
    content = {
        "revision": baseline.get("revision", 1),
        "requirements": requirements,
        "signoffs": signoffs,
    }
    digest = sha256_value(content)
    declared = baseline.get("r1_sha256", digest)
    if declared != digest:
        _fail("r1_sha256 与需求内容 / 签核记录不一致。")
    return {
        **content,
        "r1_sha256": digest,
        "published_at": _text(baseline.get("published_at", ""), "r1.published_at",
                              100, required=False),
    }


# ------------------------------------------------------------------ 设计契约


def normalize_design_contract(raw: Any) -> dict:
    design = _object(raw, "design")
    for block in DESIGN_BLOCKS:
        if block not in design:
            _fail(f"设计契约缺少 {block} 区块。")

    operations = []
    op_ids = set()
    for index, item in enumerate(design["operations"]):
        operation = _object(item, f"design.operations[{index}]")
        op_id = _text(operation.get("op_id"), "operation.op_id", 64)
        if op_id in op_ids:
            _fail(f"重复操作编号：{op_id}")
        op_ids.add(op_id)
        operations.append({
            "op_id": op_id,
            "name": _text(operation.get("name"), "operation.name", 200),
            "input": _string_list(operation.get("input"), "operation.input"),
            "output": _string_list(operation.get("output"), "operation.output"),
            "errors": _string_list(operation.get("errors"), "operation.errors"),
            "requirement_refs": _string_list(
                operation.get("requirement_refs"), "operation.requirement_refs"),
        })
    if not operations:
        _fail("设计契约至少需要一个接口操作。")

    errors = design["errors"]
    if not isinstance(errors, dict) or not errors:
        _fail("design.errors 必须是非空对象。")
    normalized_errors = {}
    for code, value in errors.items():
        _text(code, "error.code", 64)
        entry = _object(value, f"design.errors[{code}]")
        normalized_errors[code] = {
            "message": _text(entry.get("message"), f"errors[{code}].message", 500),
            "trigger": _text(entry.get("trigger"), f"errors[{code}].trigger", 1000),
        }

    field_bounds = design["field_bounds"]
    if not isinstance(field_bounds, dict):
        _fail("design.field_bounds 必须是对象。")
    normalized_bounds = {}
    for key, value in field_bounds.items():
        key = _text(key, "field_bounds.key", 200)
        entry = _object(value, f"field_bounds[{key}]")
        if "." in key:
            owner = key.split(".", 1)[0]
            if owner not in op_ids:
                _fail(f"field_bounds 键 {key} 引用了不存在的操作 {owner}。")
        normalized_bounds[key] = {
            "type": _text(entry.get("type", "string"), f"field_bounds[{key}].type",
                          40),
            "required": bool(entry.get("required", False)),
            "min": entry.get("min"),
            "max": entry.get("max"),
        }

    envelope = _object(design["response_envelope"], "design.response_envelope")
    data_model = design["data_model"]
    if not isinstance(data_model, list):
        _fail("design.data_model 必须是数组。")
    models = []
    for index, item in enumerate(data_model):
        model = _object(item, f"design.data_model[{index}]")
        models.append({
            "model_id": _text(model.get("model_id"), "model.model_id", 64),
            "name": _text(model.get("name"), "model.name", 200),
            "fields": _string_list(model.get("fields"), "model.fields"),
        })

    nonfunctional = design["nonfunctional"]
    if not isinstance(nonfunctional, list):
        _fail("design.nonfunctional 必须是数组。")

    normalized = {
        "operations": operations,
        "errors": normalized_errors,
        "field_bounds": normalized_bounds,
        "response_envelope": envelope,
        "data_model": models,
        "nonfunctional": [_text(item, "nonfunctional", 1000) for item in nonfunctional],
    }

    for operation in operations:
        for code in operation["errors"]:
            if code not in normalized_errors:
                _fail(f"operation[{operation['op_id']}] 引用未登记错误码 {code}")
    return normalized


# ------------------------------------------------------------------ 演示规格


def demo_spec() -> dict:
    """课堂演示用的校园二手交易规格（与原型里的示例保持一致）。"""

    return {
        "spec_version": "R1-2026.12.10",
        "contract_version": "design-2026.12.10",
        "requirements": [
            {
                "req_id": "REQ-01",
                "title": "发布商品",
                "acceptance": "登录用户提交标题、价格和成色后，系统返回商品编号；非法输入返回 E-01。",
                "design_refs": ["OP-01"],
                "source_ids": ["C001"],
            },
            {
                "req_id": "REQ-02",
                "title": "检索商品",
                "acceptance": "按关键词和价格区间检索，结果按发布时间倒序；空结果返回空数组。",
                "design_refs": ["OP-02"],
                "source_ids": ["C002"],
            },
            {
                "req_id": "REQ-03",
                "title": "下单与状态留痕",
                "acceptance": "买家下单生成订单编号，状态从 CREATED 变为 RESERVED 并写入事件；重复下单返回 E-03。",
                "design_refs": ["OP-03"],
                "source_ids": ["C001", "O001"],
                "deferred": ["线下交付与支付不在本期验证范围。"],
            },
            {
                "req_id": "REQ-04",
                "title": "举报与下架",
                "acceptance": "买家可举报商品并填写原因；举报后商品进入 REVIEW 状态，管理员复核后下架。",
                "design_refs": ["OP-04"],
                "source_ids": ["M001", "O005"],
            },
        ],
        "design": {
            "data_model": [
                {"model_id": "DM-01", "name": "Listing",
                 "fields": ["listing_id", "title", "price", "condition", "status"]},
                {"model_id": "DM-02", "name": "Order",
                 "fields": ["order_id", "listing_id", "buyer_id", "status"]},
                {"model_id": "DM-03", "name": "Report",
                 "fields": ["report_id", "listing_id", "reason", "status"]},
            ],
            "operations": [
                {"op_id": "OP-01", "name": "create_listing",
                 "input": ["title", "price", "condition"],
                 "output": ["listing_id"], "errors": ["E-01"],
                 "requirement_refs": ["REQ-01"]},
                {"op_id": "OP-02", "name": "search_listings",
                 "input": ["keyword", "min_price", "max_price"],
                 "output": ["listings"], "errors": ["E-02"],
                 "requirement_refs": ["REQ-02"]},
                {"op_id": "OP-03", "name": "create_order",
                 "input": ["listing_id", "buyer_id"],
                 "output": ["order_id", "status"], "errors": ["E-03"],
                 "requirement_refs": ["REQ-03"]},
                {"op_id": "OP-04", "name": "report_listing",
                 "input": ["listing_id", "reason"],
                 "output": ["report_id", "status"], "errors": ["E-04"],
                 "requirement_refs": ["REQ-04"]},
            ],
            "errors": {
                "E-01": {"message": "商品字段不合法", "trigger": "标题为空或价格小于 0"},
                "E-02": {"message": "价格区间不合法", "trigger": "min_price 大于 max_price"},
                "E-03": {"message": "商品已被预订", "trigger": "同一商品重复下单"},
                "E-04": {"message": "举报原因缺失", "trigger": "reason 为空"},
            },
            "field_bounds": {
                "OP-01.title": {"type": "string", "required": True, "max": 80},
                "OP-01.price": {"type": "number", "required": True, "min": 0,
                                "max": 100000},
                "OP-02.keyword": {"type": "string", "required": False, "max": 40},
                "OP-03.listing_id": {"type": "string", "required": True, "max": 40},
                "OP-04.reason": {"type": "string", "required": True, "max": 200},
            },
            "response_envelope": {
                "ok": "boolean",
                "data": "object|null",
                "error": {"code": "string", "message": "string"},
                "trace_id": "string",
            },
            "nonfunctional": [
                "单机演示数据库使用 SQLite，写操作需要事务。",
                "所有列表接口分页上限 50 条，避免一次返回全表。",
                "关键状态变化写入事件表，支持按事件序号回放。",
            ],
        },
    }
