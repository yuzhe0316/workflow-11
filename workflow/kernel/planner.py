"""B01 规划器：从冻结规格生成版本化任务图。

演示文稿第 9、10 页的三个要点：

* ``base`` 按设计条目、契约操作和需求验收生成骨架与依赖；
* ``enhanced`` 拆分实现 / 单元测试 / 验收任务，并推定写入范围；
* ``hybrid`` 只接受模型补充的估时和依赖，校验失败回退到 enhanced。

拓扑排序使用 Kahn 算法，零入度节点放进按 ``task_id`` 排序的最小堆，保证
同一份计划每次生成完全相同的顺序。
"""

from __future__ import annotations

import heapq
from datetime import datetime, timezone
from typing import Any

from .canonical import sha256_value
from .contracts import (
    normalize_design_contract,
    normalize_plan,
    normalize_requirements,
    normalize_task,
    plan_digest,
)

from .errors import PlanError


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def topological_sort(tasks: list[dict]) -> list[str]:
    """返回稳定拓扑序；缺失依赖、重复编号、自依赖和环都直接拒绝。"""

    normalized = [normalize_task(task) for task in tasks]
    ids = [task["task_id"] for task in normalized]
    if len(ids) != len(set(ids)):
        raise PlanError("任务图存在重复 task_id。")
    known = set(ids)
    graph: dict[str, list[str]] = {task_id: [] for task_id in ids}
    indegree = {task_id: 0 for task_id in ids}
    for task in normalized:
        for dependency in task["depends_on"]:
            if dependency not in known:
                raise PlanError(f"任务 {task['task_id']} 依赖不存在的节点 {dependency}。")
            if dependency == task["task_id"]:
                raise PlanError(f"任务 {task['task_id']} 不能依赖自身。")
            graph[dependency].append(task["task_id"])
            indegree[task["task_id"]] += 1
    heap = [task_id for task_id, value in indegree.items() if value == 0]
    heapq.heapify(heap)
    order = []
    while heap:
        node = heapq.heappop(heap)
        order.append(node)
        for successor in graph[node]:
            indegree[successor] -= 1
            if indegree[successor] == 0:
                heapq.heappush(heap, successor)
    if len(order) != len(ids):
        remaining = sorted(task_id for task_id, value in indegree.items() if value > 0)
        raise PlanError(f"任务图存在依赖环：{', '.join(remaining)}")
    return order


def _op_task_id(index: int) -> str:
    return f"T-O{index:03d}"


def _design_task_id(index: int) -> str:
    return f"T-D{index:03d}"


def _test_task_id(index: int) -> str:
    return f"T-T{index:03d}"


def _acceptance_task_id(index: int) -> str:
    return f"T-A{index:03d}"


def build_tasks_from_spec(spec: Any, mode: str = "base") -> list[dict]:
    """按规格生成 base / enhanced 任务图。hybrid 由计划构建函数补充。"""

    if mode not in ("base", "enhanced", "hybrid"):
        raise PlanError("mode 必须是 base、enhanced 或 hybrid。")
    if not isinstance(spec, dict):
        raise PlanError("spec 必须是 JSON 对象。")
    requirements = normalize_requirements(spec.get("requirements"))
    design = normalize_design_contract(spec.get("design"))

    tasks: list[dict] = []
    model_task_id = None
    if design["data_model"]:
        model_task_id = "T-D000"
        tasks.append({
            "task_id": model_task_id,
            "title": "建立数据模型与迁移",
            "kind": "design",
            "depends_on": [],
            "req_refs": [],
            "design_refs": [model["model_id"] for model in design["data_model"]],
            "required_test_ids": ["TEST-DM-000"],
            "write_scope": ["docs/design/data-model.md"],
            "retry_budget": 1,
            "timeout_seconds": 120,
            "control": "none",
        })

    operations = design["operations"]
    op_index: dict[str, int] = {}
    test_index: dict[str, int] = {}
    for index, operation in enumerate(operations, start=1):
        op_id = operation["op_id"]
        op_index[op_id] = index
        design_id = _design_task_id(index)
        dependencies = [model_task_id] if model_task_id else []
        tasks.append({
            "task_id": design_id,
            "title": f"设计接口 {op_id} {operation['name']}",
            "kind": "design",
            "depends_on": dependencies,
            "req_refs": operation["requirement_refs"],
            "design_refs": [op_id],
            "required_test_ids": [f"TEST-DESIGN-{index:03d}"],
            "write_scope": [f"docs/design/{op_id.lower()}.md"],
            "retry_budget": 1,
            "timeout_seconds": 120,
            "control": "none",
        })
        write_scope = [f"src/handlers/{operation['name']}.py"]
        if mode == "enhanced" or mode == "hybrid":
            write_scope.append(f"tests/test_{operation['name']}.py")
        tasks.append({
            "task_id": _op_task_id(index),
            "title": f"实现契约操作 {op_id} {operation['name']}",
            "kind": "operation",
            "depends_on": [design_id],
            "req_refs": operation["requirement_refs"],
            "design_refs": [op_id],
            "required_test_ids": [f"TEST-OP-{index:03d}"],
            "write_scope": write_scope,
            "retry_budget": 1,
            "timeout_seconds": 180,
            "control": "none",
        })
        if mode == "enhanced" or mode == "hybrid":
            test_index[op_id] = index
            tasks.append({
                "task_id": _test_task_id(index),
                "title": f"补充 {op_id} 的单元测试",
                "kind": "test",
                "depends_on": [_op_task_id(index)],
                "req_refs": operation["requirement_refs"],
                "design_refs": [op_id],
                "required_test_ids": [f"TEST-UNIT-{index:03d}"],
                "write_scope": [f"tests/test_{operation['name']}.py"],
                "retry_budget": 1,
                "timeout_seconds": 120,
                "control": "none",
            })

    acceptance_ids: list[str] = []
    for index, requirement in enumerate(requirements, start=1):
        dependencies = []
        for op_id in requirement["design_refs"]:
            if op_id not in op_index:
                raise PlanError(
                    f"需求 {requirement['req_id']} 引用了不存在的设计操作 {op_id}。")
            if mode == "enhanced" or mode == "hybrid":
                dependencies.append(_test_task_id(test_index[op_id]))
            else:
                dependencies.append(_op_task_id(op_index[op_id]))
        if not dependencies:
            dependencies = [_op_task_id(op_index[op_id]) for op_id in op_index]
        acceptance_id = _acceptance_task_id(index)
        acceptance_ids.append(acceptance_id)
        tasks.append({
            "task_id": acceptance_id,
            "title": f"验收需求 {requirement['req_id']} {requirement['title']}",
            "kind": "acceptance",
            "depends_on": dependencies,
            "req_refs": [requirement["req_id"]],
            "design_refs": requirement["design_refs"],
            "required_test_ids": [f"TEST-REQ-{index:03d}"],
            "write_scope": [f"tests/acceptance/test_{requirement['req_id'].lower()}.py"],
            "retry_budget": 1,
            "timeout_seconds": 180,
            "control": "none",
        })

    tasks.append({
        "task_id": "T-C001",
        "title": "保存阶段检查点",
        "kind": "control",
        "depends_on": acceptance_ids,
        "req_refs": [],
        "design_refs": [],
        "required_test_ids": [],
        "write_scope": [],
        "retry_budget": 0,
        "timeout_seconds": 30,
        "control": "checkpoint",
    })
    tasks.append({
        "task_id": "T-K001",
        "title": "按验收结果选择路径",
        "kind": "control",
        "depends_on": ["T-C001"],
        "req_refs": [],
        "design_refs": [],
        "required_test_ids": [],
        "write_scope": [],
        "retry_budget": 0,
        "timeout_seconds": 30,
        "control": "decision",
        "decision": {"pass_to": ["T-I001"], "fail_to": ["T-E001"]},
    })
    tasks.append({
        "task_id": "T-I001",
        "title": "集成接口与路由",
        "kind": "integration",
        "depends_on": ["T-K001"],
        "req_refs": [requirement["req_id"] for requirement in requirements],
        "design_refs": [operation["op_id"] for operation in operations],
        "required_test_ids": ["TEST-INT-001"],
        "write_scope": ["src/app.py"],
        "retry_budget": 1,
        "timeout_seconds": 180,
        "control": "none",
    })
    tasks.append({
        "task_id": "T-E001",
        "title": "登记人工升级单",
        "kind": "escalation",
        "depends_on": ["T-K001"],
        "req_refs": [],
        "design_refs": [],
        "required_test_ids": [],
        "write_scope": ["docs/ESCALATION.md"],
        "retry_budget": 0,
        "timeout_seconds": 60,
        "control": "none",
    })
    tasks.append({
        "task_id": "T-J001",
        "title": "汇合集成结果",
        "kind": "control",
        "depends_on": ["T-I001"],
        "req_refs": [],
        "design_refs": [],
        "required_test_ids": [],
        "write_scope": [],
        "retry_budget": 0,
        "timeout_seconds": 30,
        "control": "join",
    })
    tasks.append({
        "task_id": "T-L001",
        "title": "生成交付说明",
        "kind": "delivery",
        "depends_on": ["T-J001"],
        "req_refs": [requirement["req_id"] for requirement in requirements],
        "design_refs": [],
        "required_test_ids": ["TEST-DLV-001"],
        "write_scope": ["dist/README.md"],
        "retry_budget": 0,
        "timeout_seconds": 60,
        "control": "none",
    })
    return [normalize_task(task) for task in tasks]


def _apply_supplement(tasks: list[dict], supplement: Any) -> tuple[list[dict], bool]:
    """只接受估时和附加依赖；出现未知节点或环时整体回退。"""

    if not supplement:
        return tasks, False
    if not isinstance(supplement, dict):
        return tasks, False
    known = {task["task_id"] for task in tasks}
    estimates = supplement.get("estimates") or {}
    extras = supplement.get("extra_dependencies") or {}
    if not isinstance(estimates, dict) or not isinstance(extras, dict):
        return tasks, False
    try:
        updated = [dict(task) for task in tasks]
        by_id = {task["task_id"]: task for task in updated}
        for task_id, minutes in estimates.items():
            if task_id not in known:
                raise PlanError(f"模型补充引用了未知任务 {task_id}。")
            if type(minutes) is not int or not 1 <= minutes <= 10000:
                raise PlanError(f"任务 {task_id} 的估时不是合法整数。")
            by_id[task_id]["estimate_minutes"] = minutes
        for task_id, dependencies in extras.items():
            if task_id not in known:
                raise PlanError(f"模型补充引用了未知任务 {task_id}。")
            if not isinstance(dependencies, list):
                raise PlanError(f"任务 {task_id} 的附加依赖必须是数组。")
            for dependency in dependencies:
                if dependency not in known:
                    raise PlanError(f"任务 {task_id} 依赖未知节点 {dependency}。")
                if dependency not in by_id[task_id]["depends_on"]:
                    by_id[task_id]["depends_on"].append(dependency)
        topological_sort(updated)
        return [normalize_task(task) for task in updated], True
    except PlanError:
        return tasks, False


def build_plan_from_spec(spec: Any, mode: str = "enhanced", revision: int = 1,
                         parent_plan_id: str | None = None,
                         supplement: Any = None) -> dict:
    """生成完整计划，并带上 Kahn 顺序、输入哈希和修订链。"""

    if type(revision) is not int or revision < 1:
        raise PlanError("revision 必须是正整数。")
    tasks = build_tasks_from_spec(spec, mode)
    applied = False
    if mode == "hybrid":
        tasks, applied = _apply_supplement(tasks, supplement)
    order = topological_sort(tasks)
    spec_version = str(spec.get("spec_version") or "spec-1")
    contract_version = str(spec.get("contract_version") or "contract-1")
    plan = {
        "plan_version": f"plan-r{revision}",
        "revision": revision,
        "parent_plan_id": parent_plan_id,
        "mode": mode,
        "spec_version": spec_version,
        "contract_version": contract_version,
        "tasks": tasks,
        "order": order,
        "input_hash": plan_digest(tasks, spec_version, contract_version),
        "created_at": _now(),
        "supplement_applied": applied,
    }
    return normalize_plan(plan)


def plan_revision_digest(plan: dict) -> str:
    """计划谱系摘要，供 CAS 冲突提示和检查点使用。"""

    return sha256_value({
        "plan_version": plan["plan_version"],
        "revision": plan["revision"],
        "input_hash": plan["input_hash"],
        "order": plan["order"],
    })
