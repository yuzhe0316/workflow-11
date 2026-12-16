"""Read-only, three-valued inspection of one workbench run snapshot."""

from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
import json
import re


def _graph(tasks):
    if not tasks:
        return None, "尚无任务计划。"
    deps = {}
    for task in tasks:
        task_id = task.get("id")
        before = task.get("depends_on")
        if not isinstance(task_id, str) or not task_id or task_id in deps:
            return False, "任务编号缺失或重复。"
        if not isinstance(before, list) or not all(isinstance(d, str) for d in before):
            return None, "任务依赖字段缺失或不完整。"
        deps[task_id] = before
    if any(d not in deps for row in deps.values() for d in row):
        return False, "存在指向未知任务的依赖。"
    try:
        TopologicalSorter(deps).prepare()
    except CycleError:
        return False, "存在循环依赖。"
    return True, f"{len(tasks)} 项任务均可按依赖排序。"


def _coverage(run, tasks):
    spec = run.get("spec") or {}
    rows = spec.get("requirements") or []
    if not rows or not tasks or any(not isinstance(t.get("requirement_ids"), list) for t in tasks):
        return None, "等待冻结规格和任务映射。"
    expected = {row.get("id") for row in rows}
    actual = {rid for t in tasks for rid in t["requirement_ids"]}
    if not all(expected) or len(expected) != len(rows):
        return False, "规格需求编号缺失或重复。"
    return actual == expected, (f"已映射 {len(actual & expected)}/{len(expected)} 条需求，"
                                f"{len(actual - expected)} 个未知需求编号。")


def _digest(obj):
    # Match whitebox.content.dump, used by both spec.json and custom web reviews.
    return sha256(json.dumps(obj, ensure_ascii=False, indent=2).encode()).hexdigest()


def _versions(run, custom):
    spec = run.get("spec")
    frozen = run.get("spec_hash")
    artifact = next((a for a in reversed(run.get("artifacts") or []) if a.get("filename") == "spec.json"), {})
    if not (spec and frozen and artifact.get("sha256")):
        return None, "尚未记录冻结规格的摘要和编排交接。"
    if not _digest(spec) == frozen == artifact["sha256"]:
        return False, "当前规格与冻结记录的 SHA-256 不一致。"
    if custom and run.get("review_hash"):
        if _digest(run.get("sources")) != run["review_hash"]:
            return False, "当前源码与审查记录的 SHA-256 不一致。"
        return True, "规格、源码与各自的冻结或审查摘要匹配。"
    if custom:
        return None, "规格摘要匹配，等待源码审查摘要。"
    return True, "当前规格与编排交接时的冻结摘要匹配。"


def _seats(run, stages, custom):
    groups = {
        "planning": ("pm", "scheduler", "estimator"),
        "design_review": ("test_lead", "risk_manager", "reviewer"),
        "coding": ("markup", "style", "logic") if custom else ("backend", "frontend", "qa"),
        "api_test": ("dom", "syntax") if custom else ("api_tester", "verifier"),
        "e2e_test": ("flows", "edges") if custom else ("e2e_runner", "acceptance"),
        "review": ("product", "technology", "security"),
    }
    latest = {(r.get("node"), r.get("role")): r for r in run.get("agent_runs") or []}
    done = 0
    for node, roles in groups.items():
        if stages.get(node) != "completed":
            continue
        receipts = [latest.get((node, role), {}) for role in roles]
        if any(r.get("status") == "failed" for r in receipts):
            return False, "已完成节点仍有失败的角色回执。"
        if any(r.get("status") != "completed" or not r.get("actor_id") or not r.get("model") or
               not r.get("finished_at") for r in receipts):
            return None, f"已核对 {done} 组，其他节点缺少完整的角色回执。"
        if len({r["actor_id"] for r in receipts}) != len(roles):
            return False, "同一节点中多个职责共用执行者，无法证明独立分工。"
        done += 1
    kind = "网页生成与检查" if custom else "本地模板与测试"
    return (True if done == len(groups) else None), f"{kind}已核对 {done}/{len(groups)} 组角色回执。"


def _gates(run, stages, custom):
    # A retried node replaces its own checks but keeps all historical rows in run.checks.
    active = {n.get("id"): n.get("checks") or [] for n in run.get("nodes") or []}
    if any(c.get("passed") is False for checks in active.values() for c in checks):
        return False, "有节点当前的检查项未通过。"
    required = ("design_review", "coding", "api_test", "e2e_test", "review", "release")
    if any(stages.get(k) != "completed" or not active.get(k)
           or any(c.get("passed") is not True for c in active[k]) for k in required):
        return None, "等待设计评审、编码、测试、审查及封存的当前检查记录。"
    if custom:
        cases = run.get("cases") or []
        if len(cases) != 2 or not all(cases):
            return None, "缺少主流程或边界验收清单。"
        return True, "静态检查和验收清单已记录，浏览器行为仍需手动验收。"
    return True, "设计、实现、验证及交付节点的当前检查均通过。"


def _tests(run):
    suites = run.get("test_summary") or {}
    expected = [suites.get(key) or {} for key in ("coding", "api", "e2e", "full")]
    if any(row.get("passed") is False or row.get("returncode") not in (0, None) for row in expected):
        return False, "单元、接口、端到端或回归测试出现失败。"
    if any(row.get("passed") is not True or row.get("returncode") != 0 or
           type(row.get("tests")) is not int or row["tests"] <= 0 for row in expected):
        return None, "等待四组测试的用例数与退出码。"
    return True, f"单元、接口、端到端均通过，最后一轮完整回归 {expected[-1]['tests']} 个用例。"


def _review(run):
    review = run.get("review") or {}
    defects = run.get("defects")
    opened = [d for d in defects or [] if d.get("status") != "closed"]
    if opened or review.get("blocking") or review.get("verdict") in ("blocked", "fail", "changes_requested"):
        return False, f"审查仍有阻塞项，未关闭缺陷 {len(opened)} 条。"
    if review.get("verdict") != "pass" or not isinstance(defects, list):
        return None, "尚无审查通过结论或缺陷台账。"
    if any(d.get("fix_agent_id") and d["fix_agent_id"] == d.get("verify_agent_id") for d in defects):
        return False, "存在由同一执行者返修并核销的缺陷。"
    if any(not d.get("verify_agent_id") for d in defects):
        return None, "缺陷已标为关闭，但缺少核销人记录。"
    return True, f"质量审查已通过，已关闭 {len(defects)} 条缺陷。"


def _delivery(run, custom):
    pkg = run.get("package") or {}
    cold = pkg.get("cold_start") or {}
    if pkg.get("verified") is False or cold.get("passed") is False:
        return False, "封存校验或冷启动复验曾报告失败。"
    if (pkg.get("verified") is not True or not isinstance(pkg.get("sha256"), str)
            or not isinstance(pkg.get("manifest"), str)):
        return None, "尚无完整的 ZIP 验证、摘要和清单记录。"
    if not custom and cold.get("passed") is not True:
        return None, "尚无冷启动通过记录。"
    manifest = pkg["manifest"]
    lines = manifest.splitlines()
    if (not re.fullmatch(r"[0-9a-f]{64}", pkg["sha256"]) or not lines
            or len(lines) + 1 != pkg.get("file_count")
            or any(not re.fullmatch(r"[0-9a-f]{64}  .+", line) for line in lines)
            or (pkg.get("manifest_sha256") and sha256(manifest.encode()).hexdigest() != pkg["manifest_sha256"])):
        return False, "交付摘要、文件数量或清单记录存在异常。"
    return True, f"封存校验已通过，清单登记 {len(lines)} 个文件。未重新读取磁盘。"


def inspect_run(run):
    """Return a JSON-safe summary. Unknown evidence stays pending and never releases a gate."""
    checks = []

    def add(name, result):
        passed, detail = result
        checks.append({"name": name, "passed": passed, "detail": detail})

    status = run.get("status")
    stages = {n.get("id"): n.get("status") for n in run.get("nodes") or [] if isinstance(n, dict)}
    complete = status == "completed"
    whitebox = run.get("flow") == "whitebox"
    custom = run.get("variant") == "custom"
    if status in ("blocked", "failed", "cancelled") or "failed" in stages.values():
        add("运行状态", (False, "本次运行已失败、阻塞或取消。"))
    elif complete and (not whitebox or (len(stages) == 10 and set(stages.values()) == {"completed"})):
        add("运行状态", (True, "流程已完成。"))
    else:
        add("运行状态", (None, "等待人工确认。" if status == "waiting_human" else "等待流程完成记录。"))
    tasks = run.get("work_plan") or []
    add("任务依赖", _graph(tasks))
    if whitebox:
        add("需求覆盖", _coverage(run, tasks))
        add("版本一致性", _versions(run, custom))
        add("多角色分工", _seats(run, stages, custom))
        add("节点门禁", _gates(run, stages, custom))
        if not custom:
            add("自动化测试", _tests(run))
        add("审查与缺陷", _review(run))
        add("交付记录", _delivery(run, custom))
    else:
        add("交付记录", (None, "旧流程只记录模拟交付，无法核实白盒测试、审查和封存。"))
    failures = sum(row["passed"] is False for row in checks)
    pending = sum(row["passed"] is None for row in checks)
    result = "blocked" if failures else "pending" if pending else "passed"
    summary = f"{len(checks)-failures-pending} 项通过，{failures} 项阻塞，{pending} 项待核对。"
    if custom:
        summary += "不含浏览器实测。"
    return {"status": result, "checks": checks, "summary": summary}
