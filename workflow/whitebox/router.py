"""Policy for the ten-stage orchestrator. No extra provider calls for dispatch."""
from collections import Counter
from hashlib import sha256

from . import content


def waves(tasks):
    """Topological groups with one writer per workspace path in each group."""
    graph = {t["id"]: set(t.get("depends_on", [])) for t in tasks}
    from posixpath import normpath
    paths = {t["id"]: {normpath(p.replace("\\", "/")).casefold()
                       for p in [t.get("path"), *(t.get("files") or [])] if p} for t in tasks}
    if len(graph) != len(tasks):
        raise ValueError("任务编号重复")
    done, groups = set(), []
    while graph:
        batch, occupied = [], set()
        for key, deps in graph.items():
            if deps <= done and paths[key].isdisjoint(occupied):
                batch.append(key)
                occupied.update(paths[key])
        if not batch:
            raise ValueError("任务依赖缺失或存在循环")
        groups.append(batch)
        done.update(batch)
        for key in batch:
            del graph[key]
    return groups


def configure(state):
    plan = state.get("architecture") or {}
    variant = state["variant"]
    route = state["orchestration"]["router"]
    count = len(plan.get("acceptance", []))
    size = "large" if count > 10 else "medium" if count > 3 or variant != "custom" else "small"
    mode = {"custom": "独立网页", "rest": "仅后端接口 · 无页面", "resource": "页面 + 后端 + 数据库", "finance": "页面 + 后端 + 数据库"}[variant]
    verification = ["规格与依赖", "源码版本"]
    if variant == "custom":
        verification.extend(["结构与语法", "浏览器交互"])
    else:
        verification.extend(["数据库事务", "独立 HTTP" if variant == "rest" else "双角色交互"])
    verification.append("解压复验")
    route.update(deliverable=mode, size=size, verification=verification,
                 parallelism=1 if state.get("limits") else 3 if size != "large" else 4,
                 research=plan.get("research", ""), waves=[], decisions=[])
    if variant == "custom":
        route["strategy"] = " → ".join([mode, *verification])


def record_plan(state):
    tasks = state["work_plan"]
    route = state["orchestration"]["router"]
    targets = state.get("baseline", {}).get("targets")
    route["waves"] = [part for group in waves(tasks)
                      if (part := [k for k in group if targets is None or k in targets])]
    if targets:
        route["reused"] = state["plan"].get("retained", [])
    route["owners"] = {row["id"]: row.get("role") or row["title"] for row in tasks}


def diagnose(state, node, error):
    """Use the failing stage and request receipts, not model prose, for routing."""
    stage = node["id"]
    owner, action, category = {
        "intake": ("需求负责人", "核实范围与交付物", "需求"),
        "meeting": ("产品负责人", "检查参考来源与需求映射", "产品"),
        "spec": ("架构负责人", "补全并重新确认规格", "契约"),
        "planning": ("编排负责人", "检查任务覆盖和依赖", "编排"),
        "design_review": ("独立测试负责人", "复核验收条件与风险", "设计"),
        "coding": ("实现负责人", "只补失败的文件或角色", "实现"),
        "api_test": ("测试负责人", "区分接口、用例和环境故障", "接口"),
        "e2e_test": ("验收负责人", "复现未通过的操作与断言", "交互"),
        "review": ("独立复核", "检查缺陷证据与返修进展", "争议"),
        "release": ("交付负责人", "核对候选版本和解压记录", "交付"),
    }[stage]
    failed = [row for row in state["agent_runs"][node.get("attempt_start", 0):] if row["status"] == "failed"]
    codes = {r.get("output", {}).get("_reason") for r in failed}
    if getattr(error, "code", "") == "revision_scope":
        owner, action, category = "项目负责人", "从原版本发起新迭代，说明需要调整的文件或验收范围", "变更范围"
    elif "budget_exhausted" in codes:
        owner, action, category = "项目负责人", "核对已用预算，暂停新调用", "预算"
    elif "receipt_pending" in codes:
        owner, action, category = "模型调度", "先核对未结请求，禁止重发", "回执"
    elif "review_blocked" in codes:
        owner, category = "独立复核", "争议"
        action = ("请从此版继续，调整方案并重新验收" if state.get("review_hold", {}).get("escalated")
                  else "核对异议后补充一次证据，或从此版发起修改")
    elif any(codes):
        owner, action, category = "模型调度", "检查连接、输出和可用模型", "模型"
    elif isinstance(error, OSError) or "Edge" in str(error):
        owner, action, category = "执行环境", "先恢复运行环境再复验", "环境"
    elif getattr(error, "code", "") == "invalid_spec" or type(error).__name__ == "EvidenceError":
        owner, action, category = "验证中心", "核对冻结规格与交接版本", "证据"
    route = state["orchestration"]["router"]
    decision = dict(node=stage, attempt=node["attempt"], category=category, owner=owner, action=action,
                    failed_seats=sorted({r["role"] for r in failed}))
    route.setdefault("decisions", []).append(decision)
    return decision


def project_memory(state):
    """Only verified outcomes can be reused. Never carry code, prompts or raw findings into another project."""
    if state.get("delivery_status") != "verified":
        return None
    scope = state.get("architecture") or {}
    return dict(project=dict(kind=scope.get("kind"), domain=scope.get("domain"),
                             requirements=[r["id"] for r in state["spec"]["requirements"]]),
                technical=dict(files=sorted({a["path"] for a in state["artifacts"] if a["kind"] == "code"}),
                               verified_version=state["package"]["sha256"]),
                defects=dict(Counter(d.get("file", "other") for d in state.get("defects", []) if d["status"] == "closed")),
                verification=dict(probes=len((state.get("browser_plan") or {}).get("probes", [])),
                                  checks=[n["id"] for n in state["nodes"] if n.get("proof", {}).get("passed")]))


def inherit(engine, source, state):
    """Fork only Heliu-owned text whose bytes still match the sealed delivery."""
    if state["variant"] != "custom" or not state.get("revision") or not source.get("package"):
        return
    from io import BytesIO
    from zipfile import ZipFile
    from .custom import FILES, sources
    from .browser_evidence import current_evidence
    from .quality import inventory
    inventory(source, engine._workspace(source))
    archive, _ = engine.package_bytes(source["id"])
    original = sources(source)
    with ZipFile(BytesIO(archive)) as bundle:
        for name, data in original.items():
            path = "solution/" + name
            if (engine._workspace(source) / path).read_bytes() != data.encode() or bundle.read(path) != data.encode():
                raise ValueError("上版源码与归档不符，不能用于增量修改。")
    changed = None if state.get("replan") else (state.get("architecture") or {}).get("change_files")
    changed = changed or list(FILES.values())
    if not set(changed) <= set(FILES.values()):
        raise ValueError("修改范围不属于该项目。")
    state["baseline"] = dict(parent=source["id"], sha256=source["package"]["sha256"],
                             files={k: sha256(v.encode()).hexdigest() for k, v in source["sources"].items()},
                             targets=[r for r, path in FILES.items() if path in changed])
    state["_base_sources"] = dict(source["sources"])
    if current_evidence(source):
        state["project_memory"] = project_memory(dict(source, delivery_status="verified"))
        state["_base_probes"] = (source.get("browser_plan") or {}).get("probes", [])


def replan(engine, source, state):
    """Keep prior requirements for impact analysis, even when changing delivery type."""
    from .versions import compatible
    from .browser_evidence import current_evidence
    same = compatible(source, state)
    state["replan"] = dict(parent=source["id"], variant=source["variant"],
                           spec_hash=source.get("spec_hash"), compatible=same,
                           package=(source.get("package") or {}).get("sha256"))
    state["_prior_requirements"] = (source.get("spec") or {}).get("requirements", [])
    if same and state["variant"] == "custom" and state.get("architecture") and current_evidence(source):
        inherit(engine, source, state)


def impact(state):
    from .versions import requirement_delta
    result = requirement_delta(state.get("_prior_requirements", []), state["spec"]["requirements"],
                               state["replan"]["compatible"])
    probes = state.get("_base_probes", [])
    count = sum(p["requirement_id"] in result["matching"] for p in probes)
    return dict(result, carried_probes=count, retired_probes=len(probes)-count,
                requires_new=[r["id"] for r in state["spec"]["requirements"]
                              if r["id"] not in result["matching"].values()])


def regressions(state):
    original = state.get("_base_probes", [])
    if not state.get("replan"):
        return original
    matches = state["impact"]["matching"]
    return [dict(row, requirement_id=matches[row["requirement_id"]]) for row in original
            if row["requirement_id"] in matches]


def changes(state, candidate=None):
    old = state["baseline"]["files"]
    proposed = state["sources"] if candidate is None else candidate
    if set(proposed) != set(old):
        raise ValueError("增量修改缺少原有文件或出现未知文件，已保留原版本。")
    current = {k: sha256(v.encode()).hexdigest() for k,v in proposed.items()}
    changed = [name for name, value in current.items() if value != old[name]]
    from .repair_edits import same_source
    if not changed or (state.get("_base_sources") and
                       all(same_source(state["_base_sources"][k], proposed[k]) for k in changed)):
        raise ValueError("本轮修改没有改变源码，已保留原版本。")
    if set(changed) - set(state["baseline"]["targets"]):
        raise ValueError("修改超出授权文件范围，已保留原版本。")
    return dict(**state["baseline"], changed=changed, current=current,
                retained=[name for name in old if name not in changed],
                regression_cases=len(regressions(state)),
                revision=sha256(content.dump(proposed).encode()).hexdigest())

