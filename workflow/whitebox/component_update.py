"""File-level plans for trusted, versioned split applications.

The sealed version supplies digests, never executable input. Only byte-identical
files from the local approved renderer may be marked as retained.
"""
from hashlib import sha256
from zipfile import BadZipFile

from . import contracts, experience, quality
from .delivery_store import MARKER


WEB = (("markup", "页面流程"), ("style", "层级与排版"), ("logic", "业务与接口"))
REST = (("logic", "接口与事务"), ("markup", "请求与响应结构"))


def _hashes(files):
    return {name: sha256(text.encode()).hexdigest() for name, text in files.items() if name != MARKER}


def _features(state):
    architecture = state.get("architecture") or {}
    return dict(ui_design=(state.get("spec") or {}).get("ui_design"), catalog=contracts.digest(architecture.get("catalog")),
                analytics=architecture.get("analytics"), theme=state.get("theme"), brand=state.get("brand"),
                storage=state.get("storage_schema"))


def unchanged(previous, variant, architecture):
    """Avoid dispatching another team for an identical approved output.

    Compare the proposed renderer to the registered files, not two model briefs.
    Omit migrations from older storage schemas, even for an otherwise identical UI.
    """
    if (architecture.get("ui_refresh") or previous["variant"] != variant or previous.get("storage_schema") != 1
            or previous.get("delivery_status") != "verified" or previous.get("status") != "completed"):
        return False
    original = previous.get("architecture") or {}
    # User commitments can change even when a trusted renderer produces identical bytes.
    if any(original.get(k) != architecture.get(k)
           for k in ("kind", "domain", "data", "roles", "operations", "acceptance","finance_login","finance_tier")):
        return False
    from .split import sources
    candidate = dict(previous, architecture=architecture)
    for field in ("brand","theme"):
        if field in architecture:
            candidate[field] = architecture[field]
    registered = {item["path"].removeprefix("solution/"): item["sha256"] for item in previous["artifacts"]
                  if item["kind"] == "code" and item["path"].startswith("solution/")}
    return registered == {name:sha256(data.encode()).hexdigest() for name,data in sources(candidate).items()}


def prepare(engine, previous, state):
    """Snapshot the selected parent once. A later default-version switch cannot redirect a fork."""
    def fresh(reason):
        state["component_update"] = dict(status="fresh", reason=reason)

    if not state["replan"]["compatible"]:
        return fresh("交付形态或业务范围已改变，按新方案独立装配。")
    if previous["status"] != "completed" or previous.get("delivery_status") != "verified":
        return fresh("所选版本没有完成正式验收，本版独立装配。")
    try:
        if not experience.eligible(previous, engine.root):
            return fresh("原版缺少可复核的交付证据，本版独立装配。")
        inventory = quality.inventory(previous, engine._workspace(previous))
        # Baseline hashes come from the verified version, not today's renderer.
        digests = {row["path"].removeprefix("solution/"):row["sha256"]
                   for row in previous["contracts"]["sources"] if row["path"] != "solution/" + MARKER}
        if not digests or any(inventory["solution/" + name]["sha256"] != digest for name,digest in digests.items()):
            return fresh("原版文件与已审核组件不一致，本版独立装配。")
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OSError, BadZipFile, RuntimeError, EOFError):
        return fresh("原版文件或验收依据无法核实，本版独立装配。")
    state["replan"]["components"] = dict(files=digests, features=_features(previous))
    state["component_update"] = dict(status="eligible", base=previous["package"]["sha256"],
                                     reason="已核对所选版本的交付包和源码，冻结规格后比对组件。")


def seats(api_only, changed=None):
    roles = REST if api_only else WEB
    if changed is None:
        return list(roles)
    owners = set()
    for path in changed:
        if path.startswith("backend/"):
            owners.add("logic")
            if api_only:
                owners.add("markup")
        elif path.endswith(".css"):
            owners.add("style")
        else:
            owners.add("markup")
            if path.endswith(".js"):
                owners.add("logic")
    return [(key, label) for key, label in roles if key in owners]


def coding_roles(api_only, update):
    """Use the same scope for dispatch and for checking the resulting CLI receipts."""
    if update is None or update.get("status") == "fresh":
        return seats(api_only)
    if (update.get("status") not in ("planned", "assembled")
            or not all(isinstance(update.get(k), list) for k in ("changed", "removed"))):
        raise contracts.EvidenceError("本版编码分工缺少完整的改动范围。")
    roles = seats(api_only, update["changed"] + update["removed"])
    if update.get("roles") != [label for _, label in roles]:
        raise contracts.EvidenceError("编码角色与冻结的改动文件不一致。")
    return roles


def assigned_files(api_only, role, files):
    return {path: text for path, text in files.items()
            if any(key == role for key, _ in seats(api_only, [path]))}


def plan(state, files):
    baseline = state["replan"]["components"]
    before, after = baseline["files"], _hashes(files)
    retained = sorted(name for name,h in after.items() if before.get(name) == h)
    changed = sorted(set(after) - set(retained))
    removed = sorted(set(before) - set(after))
    features = _features(state)
    labels = dict(catalog="调整台账字段或模拟记录" if state["architecture"].get("domain")=="registry" else "更新模拟资源清单",
                  brand="调整产品简称", theme="调整界面主题",
                  analytics="启用分类占用统计" if features["analytics"] else "移除分类占用统计",
                  storage="启用按版本隔离的本地数据库")
    changes = [label for key,label in labels.items() if features[key] != baseline["features"][key]]
    if state["architecture"].get("ui_refresh"):
        changes.append("重新检索 Taste Mode，切换至" + features["ui_design"]["name"])
    if state["architecture"].get("finance_tier") == "v4":
        changes.append("升级业务闭环：发票防重、撤回重提、批量原子审批与对账导出")
    elif state["architecture"].get("finance_tier") == "v5":
        changes.append("升级财务治理：四角色大额二级复核、预算预警调剂与交叉对账报表")
    if not changed and not removed:
        changes = ["业务源码未变化，仅重新验收"]
    elif not changes:
        changes.append("更新本地工程组件")
    roles = seats(state["variant"] == "rest", changed + removed)
    return dict(status="planned", base=state["replan"]["package"], retained=retained, digests=after,
                changed=changed, removed=removed, changes=changes, roles=[name for _,name in roles],
                reason="按文件内容比对，仅向有改动的编码席分派工作。新版本使用独立数据库。")


def annotate(tasks, update):
    if not update:
        return
    affected = set()
    for task in tasks:
        path = task["path"]
        upstream = [key for key in task["depends_on"] if key in affected]
        changed = [name for name in update["changed"] + update["removed"]
                   if (name.startswith("frontend/") if path.startswith("frontend/") else path == name)]
        if changed or upstream:
            affected.add(task["id"])
        # Code ownership and regression reach are different. Unaffected checks still run.
        verification = path == "backend/checks.py" or not path.startswith(("frontend/", "backend/"))
        task["component_scope"] = dict(files=changed, upstream=upstream,
            action="update_tests" if changed and verification else "change" if changed else
                   "retest" if verification else "integrate" if upstream else "retain")
        if path == "backend/checks.py":
            task["component_action"] = ("更新检查并完整执行。" if path in update["changed"] else
                                        "保留原版检查内容，本版重新执行。")
        elif path.startswith(("frontend/", "backend/")):
            task["component_action"] = ("本版调整 " + "、".join(changed) if changed else
                                        "文件沿用，需联调上游变更 " + "、".join(upstream) if upstream else
                                        "对应文件与原版一致，保留并参与整包验收。")
        else:
            task["component_action"] = "独立核对本版结果，不继承上版通过记录。"


def verify(state, files):
    """Recompute the plan from the frozen parent digests before dispatch and after assembly."""
    if (state.get("replan") or {}).get("components"):
        if not state["replan"].get("package"):
            raise contracts.EvidenceError("本版组件计划缺少原始交付包摘要。")
        expected = plan(state, files)
        frozen = state["spec"].get("component_plan")
        amendment = state.get("frontend_revision")
        if amendment and frozen:
            before, after = amendment["before"], amendment["after"]
            if (not after or set(before)!=set(after) or not set(after)<=set(frozen["changed"])
                    or any(p not in ("frontend/app.js","frontend/index.html","frontend/style.css")
                           or frozen["digests"].get(p)!=before[p] for p in after)):
                raise contracts.EvidenceError("前端返修超出已冻结的变更范围。")
            frozen = dict(frozen, digests={**frozen["digests"], **after})
        if frozen != expected:
            raise contracts.EvidenceError("组件改动范围与冻结规格不符，已停止装配。")
        return expected
    if state["spec"].get("component_plan") is not None or (state.get("component_update") or {}).get("status") in ("planned", "assembled"):
        raise contracts.EvidenceError("缺少冻结计划所引用的原版文件依据。")
