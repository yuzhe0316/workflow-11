"""白盒交接契约。验证实际文件、需求分配与独立复验，分开记录人工决策。"""

from hashlib import sha256

from ..architecture import SPLIT
from . import contracts
from .contracts import EvidenceError


# 每个节点必须在本次执行中给出的核心产物。其他报告也参与交接校验。
OUTPUTS = {
    "intake": ("intake.json", "brief.json"),
    "meeting": ("meeting.json",) * 2,
    "spec": ("spec.json",) * 2,
    "planning": ("plan.json",) * 2,
    "design_review": ("design_review.json", "design-review.json"),
    "coding": ("coding.json", "solution/index.html solution/style.css solution/app.js"),
    "api_test": ("api_test.json", "static.json"),
    "e2e_test": ("e2e.json", "acceptance.json"),
    "review": ("defects.json review.json", "defects.json"),
    "release": ("traceability.json release.json", "traceability.json solution/README.md"),
}


def inventory(state, root):
    """只核对同一路径最后一次登记的版本，允许正常的返修覆写。"""
    current = {a["path"]: a for a in state["artifacts"]}
    for folder in ("solution", "artifacts"):
        base = root / folder
        if base.is_symlink() or (hasattr(base, "is_junction") and base.is_junction()):
            raise EvidenceError(f"产物目录指向外部位置，已停止交接 · {folder}")
        for path in base.rglob("*"):
            relative = path.relative_to(root).as_posix()
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                raise EvidenceError(f"工作区存在链接 · {relative}")
            if path.is_file() and relative not in current:
                if "__pycache__" in path.parts and path.suffix == ".pyc":
                    continue
                raise EvidenceError(f"工作区存在未登记文件 · {relative}")
    for name, item in current.items():
        path = root / name
        if (not path.resolve().is_relative_to(root.resolve()) or not path.is_file()
                or path.stat().st_nlink != 1):
            raise EvidenceError(f"{item['id']} 产物缺失 · {name}。恢复后重试当前节点。")
        data = path.read_bytes()
        # 1.1 以前按写入前的文本计摘要，Windows 将 LF 写成了 CRLF。
        if not item.get("byte_exact"):
            data = data.replace(b"\r\n", b"\n")
        if sha256(data).hexdigest() != item["sha256"] or len(data) != item.get("size", len(data)):
            raise EvidenceError(f"{item['id']} 产物与登记版本不一致 · {name}。请恢复该版本后重试，或从方案创建新迭代。")
    return current


def check_plan(state):
    requirements = state["spec"]["requirements"]
    ids = {r["id"] for r in requirements}
    tasks = state["plan"]["tasks"]
    for task in tasks:
        if not (isinstance(task.get("id"), str) and task["id"].strip()
                and isinstance(task.get("title"), str) and task["title"].strip()
                and (task.get("role") or task.get("path"))):
            raise EvidenceError("任务缺少编号、目标或责任分工")
        for field in ("depends_on", "requirement_ids"):
            values = task.get(field)
            if (not isinstance(values, list) or not all(isinstance(v, str) and v for v in values)
                    or len(values) != len(set(values))):
                raise EvidenceError(f"{task['id']} 的依赖或需求编号无效")
    graph = {t["id"]: set(t["depends_on"]) for t in tasks}
    if not tasks or len(graph) != len(tasks) or tasks != state["work_plan"]:
        raise EvidenceError("任务编号重复、为空或分工与计划不一致")
    covered = set()
    for task in tasks:
        refs = set(task.get("requirement_ids") or [])
        if not refs or not refs <= ids:
            raise EvidenceError(f"{task['id']} 缺少有效的需求归属")
        covered.update(refs)
    if ids - covered:
        raise EvidenceError("没有安排实现任务的需求 · " + "、".join(sorted(ids - covered)))
    done = set()
    while graph:
        batch = {key for key, deps in graph.items() if deps <= done}
        if not batch:
            raise EvidenceError("依赖不存在或出现循环 · " + "、".join(sorted(graph)))
        done.update(batch)
        for key in batch:
            del graph[key]


def check_closures(state):
    if (state.get("review") or {}).get("verdict") != "pass":
        raise EvidenceError("未获得审查通过结论")
    seen = set()
    actors = {a["actor_id"]: a["role"] for a in state.get("agent_runs", [])
              if a.get("node") == "review" and a.get("status") == "completed" and a.get("actor_id")}
    for d in state["defects"]:
        key = d.get("id")
        proof = d.get("verification")
        if isinstance(proof, dict):
            verified = proof.get("passed") is True and bool(proof.get("evidence"))
        else:
            verified = isinstance(proof, str) and bool(proof.strip()) and bool(d.get("evidence"))
        fixer = d.get("file") or ("fixer_" + str(key).lower().replace("-", "_"))
        if (not key or key in seen or d.get("status") != "closed" or not verified
                or not d.get("fix_agent_id") or not d.get("verify_agent_id")
                or d["fix_agent_id"] == d["verify_agent_id"]
                or (actors and (actors.get(d["fix_agent_id"]) != fixer
                                or actors.get(d["verify_agent_id"]) != d.get("seat")))):
            raise EvidenceError(f"缺陷 {key or '编号缺失'} 尚未独立复验或证据不完整")
        seen.add(key)


def handoff(state, node, root):
    previous = {n["id"]: n for n in state["nodes"]}
    for key in node.get("depends_on", []):
        source = previous[key]
        if (source["status"] != "completed" or not source.get("checks")
                or not all(c.get("passed") for c in source["checks"])):
            raise EvidenceError(f"{source['code']} 尚未完成验收")
    current = inventory(state, root)
    contracts.accept_input(state, node, root)
    if node["id"] == "release":
        check_closures(state)
    return len(current)


def seal(state, node, root, start):
    records = state["artifacts"][start:]
    paths = {a["path"] for a in records if a["node"] == node["id"] and a["size"]}
    required = OUTPUTS[node["id"]][state["variant"] == "custom"].split()
    if state["variant"] in SPLIT:
        from .split import outputs
        required = outputs(state).get(node["id"], OUTPUTS[node["id"]][0]).split()
    for name in required:
        if (name if "/" in name else "artifacts/" + name) not in paths:
            raise EvidenceError("本轮缺少必要产物 · " + name)
    if not node.get("checks") or not all(c["passed"] for c in node["checks"]):
        raise EvidenceError("没有通过本节点的检查")
    if node["id"] == "spec":
        rows = state["spec"]["requirements"]
        if (not rows or not all(isinstance(r.get(k), str) and r[k].strip()
                                for r in rows for k in ("id", "title", "acceptance"))
                or len({r["id"] for r in rows}) != len(rows)):
            raise EvidenceError("每项需求必须有独立编号和明确的验收条件")
    if node["id"] == "planning":
        check_plan(state)
    if node["id"] == "review":
        check_closures(state)
    if node["id"] == "release":
        package = state.get("package") or {}
        if not package.get("verified") or not package.get("sha256"):
            raise EvidenceError("交付包缺少封存复验结果")
    current = inventory(state, root)
    node["proof"]["output_ids"] = [a["id"] for a in records]
    contracts.accept_output(state, node, root)
    manifest = "\n".join(f"{a['sha256']}  {name}" for name, a in sorted(current.items()))
    node["proof"].update(passed=True, files=len(current),
                         digest=sha256(manifest.encode("utf-8")).hexdigest())


def dossier(state, events):
    """只收录交付前已经完成的节点，避免将尚未生成的 ZIP 自身写入其摘要。"""
    return {
        "run_id": state["id"], "variant": state["variant"], "policy": state["review_policy"],
        "scope": "网页静态检查与模型审阅，浏览器交互待验收" if state["variant"] == "custom"
                 else "REST API · HTTP 接口与持久化复验" if state["variant"] == "rest"
                 else "前后端分离 · 业务事务与浏览器联调" if state["variant"] == "resource"
                 else "校园财务 · HTTP 事务与浏览器对账" if state["variant"] == "finance"
                 else "需求看板 Python 接口、命令行与自动化回归",
        "contracts": state.get("contracts"),
        "parent": state.get("budget_parent"),
        "impact": state.get("impact"),
        "changes": state.get("change_report"),
        "component_update": state.get("component_update"),
        "stages": [dict(code=n["code"], title=n["title"], proof=n.get("proof"),
                        checks=[c["id"] for c in n["checks"]])
                   for n in state["nodes"] if n["status"] == "completed"],
        "decisions": [{"event": e["seq"], "title": e["title"]} for e in events
                      if e["type"] in ("human.approved", "decision.automatic", "human.requested")],
        "defects": [dict(id=d["id"], status=d["status"], fix=d["fix_agent_id"],
                         verify=d["verify_agent_id"]) for d in state["defects"]],
        "files": [{key: a[key] for key in ("id", "path", "sha256")} for a in state["artifacts"]
                  if a["node"] != "release"],
    }
