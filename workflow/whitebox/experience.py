"""Select local, non-identifying engineering patterns without an extra provider call."""
from collections import Counter
from copy import deepcopy
import logging
import re
import sqlite3
from zipfile import BadZipFile

from ..architecture import GENERATED
from ..patterns import LIBRARY, SPLIT_KEYS, candidates
from . import browser_evidence, contracts, quality

LOG = logging.getLogger(__name__)
POLICY = "按当前项目约束选用。只统计同一工作区其他项目的默认版本，历史结论不替代本版验收。"
# No raw examples or free-form report text can be added to a cross-project prompt.
CORRECTIONS = {
    "markup": "先逐个对照入口清单，避免页面结构与事件绑定使用不同名称。",
    "logic": "检查重复操作、撤销与恢复，核对界面反馈和内部状态是否同步。",
    "style": "先为长文案和最窄桌面视口预留空间，重点检查控件遮挡与焦点可见性。",
}


def eligible(state, root):
    """Only recognize what independent evidence actually demonstrates."""
    if (state.get("variant") not in GENERATED or state.get("flow") != "whitebox"
            or not re.fullmatch(r"wb-[0-9a-f]{10}", state["id"])
            or (state.get("review") or {}).get("verdict") != "pass"):
        return set()
    folder = root / state["id"]
    archive = "dist/" + state["id"] + "-delivery.zip"
    if (state.get("package") or {}).get("path") != archive:
        return set()
    file = folder / archive
    if (file.resolve() != root.resolve() / state["id"] / archive or not file.is_file()
            or file.stat().st_size != state["package"]["size"]):
        return set()
    quality.check_closures(state)
    if not contracts.sealed_history(state, folder):
        return set()
    if state["variant"] == "custom":
        if not browser_evidence.current_evidence(state):
            return set()
        plan = state.get("browser_plan") or {}
        if plan.get("rejected", 0) or (state.get("preflight") or {}).get("rejected", 0):
            return set()
        # A successful form action by itself proves neither rejection nor recovery.
        return {"interaction"}
    if state.get("delivery_status") != "verified":
        return set()
    from . import split
    profile = split.get_profile(state)
    split.verify_history(state, profile, file)
    package = state["package"]
    split.assertions(profile, package["cold_start"], False)
    cold = package["cold_probe"]
    split.assertions(profile, cold, True)
    if state["variant"] == "rest" and (cold.get("restart") is not True or cold.get("audit_entries") != (6 if profile.domain == "exchange" else 3)):
        return set()
    domain = "campus_expense" if state["variant"]=="finance" else profile.domain
    keys = set(SPLIT_KEYS[domain])
    if getattr(profile, "utilization", False):
        keys.add("analysis")
    return keys


def _history(engine, state):
    """Recalculate on creation so deleting a project or losing a package revokes reuse."""
    ok, lost, fixed = Counter(), Counter(), Counter()
    try:
        with engine.store._connection() as db:
            rows = db.execute("""SELECT v.run_id,r.version FROM version_entries v
                JOIN version_projects p ON p.project=v.project AND p.head=v.run_id
                JOIN runs r ON r.id=v.run_id
                WHERE v.project<>COALESCE((SELECT project FROM version_entries WHERE run_id=?),'')
                  AND json_extract(r.snapshot,'$.status')='completed'
                  AND json_extract(r.snapshot,'$.contracts.sealed_node')='release'
                ORDER BY r.updated_at DESC, v.run_id LIMIT 40""", (state.get("budget_parent"),)).fetchall()
        for rid, version in rows:
            try:
                previous = engine.store.get(rid)
                if not previous or previous["version"] != version or previous["id"] != rid:
                    continue
                keys = eligible(previous, engine.root)
                if (previous["variant"] != state["variant"] or
                        (state["variant"] != "finance" and (previous.get("architecture") or {}).get("domain")
                         != (state.get("architecture") or {}).get("domain"))):
                    # API totals do not prove a browser drill-down or vice versa.
                    keys.discard("analysis")
                if not keys:
                    continue
                # Multiple closed tickets or attempts never multiply one project's vote.
                corrections = {d["file"] for d in previous.get("defects", [])
                               if d.get("status") == "closed" and d.get("file") in CORRECTIONS}
                regressions = [r for r in (previous.get("convergence") or {}).get("history", [])
                               if r.get("decision") == "rollback" and r.get("lost")]
                ok.update(keys)
                if "interaction" in keys:
                    fixed.update(corrections)
                    if regressions:
                        lost["interaction"] += 1
            except (KeyError, ValueError, TypeError, AttributeError, IndexError, OSError,
                    RuntimeError, BadZipFile, EOFError):
                # A missing receipt, stale implementation or invalid archive cannot endorse a pattern.
                continue
    except sqlite3.Error:
        LOG.warning("无法读取当前工作区的经验统计，本轮仅参考内置规则")
        return Counter(), Counter(), Counter()
    return ok, lost, fixed


def select(engine, state):
    keys, excluded = candidates(state)
    ok, lost, fixed = _history(engine, state)
    registry = (state.get("architecture") or {}).get("domain") == "registry"
    items = []
    skipped = [dict(title=LIBRARY[k]["title"], reason="当前交付形态没有对应的实现或独立验收能力。")
               for k in excluded]
    for key in keys:
        item = deepcopy(LIBRARY[key])
        item.update(key=key, source="verified" if ok[key] else "library",
                    successes=ok[key], regressions=lost[key])
        if key=="analysis" and registry:
            item["reason"] = "分类条数和数值合计必须能从当前记录重算"
            item["lessons"][2]["advice"] = "从当前全部明细分组统计，保留空分类。编辑和删除后重新查询。"
            item["lessons"][3]["advice"] = "逐项核对新增、改类和删除后的条数及数值合计，重启后再查明细。"
        elif key=="analysis" and state["variant"] in ("resource","rest"):
            item["reason"] = "分类占用、总量与可选明细需要一致"
            item["lessons"][0]["advice"] = "用同一份明细计算每组总量和占用，注明当前统计范围。"
            item["lessons"][1]["advice"] = "冻结分类与时间范围，先完成写入与释放，再按分类独立对账。"
            item["lessons"][2]["advice"] = "从可用状态聚合，不返回个人预约记录。"
            item["lessons"][3]["advice"] = "分别在提交和取消后核对分类计数，并用另一身份复查。"
        if state["variant"]=="rest":
            if key == "analysis":
                item["title"] = "接口汇总与明细对账"
            # Never assign browser work to a headless API.
            item["lessons"][0]["advice"] = {
                "shared":"分别列出身份、允许的读取和写入、拒绝响应及数据不变条件。",
                "registry":"写明版本号、冲突响应、只读权限和拒绝写入后的数据状态。",
                "trade":"区分订单状态与商品状态，核对交付、确认、重放与越权响应。",
                "stock":"说明可用与已预订的返回值、重复提交状态码及取消接口。",
                "schedule":"明确可选时段、冲突响应及取消后重新查询的可用状态。",
                "analysis":"约定分类、条数、数值总和与明细的对应关系。" if registry else "约定接口返回的分类、总量、已占用数量与对应统计范围。"
            }[key]
            if key=="schedule":
                item["lessons"][2]["advice"]="服务端用资源和时段联合判定冲突，不能只信客户端传入的状态。"
        if state["variant"]=="custom" and key=="amount":
            item["lessons"][3]["advice"]="用临界数值和重复操作核对计算结果，不声称有真实交易或服务端账本。"
        if key=="interaction" and fixed:
            most = min(fixed, key=lambda f:(-fixed[f], f))
            item["lessons"][2]["advice"] += CORRECTIONS[most]
            item["reason"] += "。同类已验收项目曾修复" + {"markup":"入口","logic":"交互","style":"排版"}[most] + "问题"
        if lost[key]:
            item["lessons"][-1]["advice"] += " 已发生过候选退化，请优先核对修改前仍能通过的路径。"
        items.append(item)
    # Order only optional guidance. Repeated regressions lower priority and never relax checks.
    items.sort(key=lambda row: -(row["successes"] - 2*row["regressions"]))
    return dict(version=1, items=items, skipped=skipped, policy=POLICY)


def summary(state):
    """Project receipt only. No other project's titles, IDs, paths, statistics or prompts."""
    items = (state.get("experience") or {}).get("items", [])
    return [dict(key=item["key"], title=item["title"], source=item["source"],
                 lessons=item["lessons"]) for item in items]


def annotate_tasks(state, tasks):
    """Bind the relevant implementation/check to its actual work order and frozen requirements."""
    reference = (state.get("experience") or {}).get("items", [])
    if not reference:
        return
    mapping = {"approval":{"R1","R2","R4"}, "analysis":{"R3"} if state["variant"]=="finance" else {"R1"}, "amount":{"R1","R2","R3"},
               "shared":{"R1","R4"} if state["variant"]=="finance" else {"R3","R4"},
               "trade":{"R1","R2","R3","R4"}, "schedule":{"R1","R2","R3"}, "stock":{"R1","R2","R3"}}
    if (state.get("architecture") or {}).get("domain") == "registry":
        mapping.update(registry={"R1","R2","R3"}, analysis={"R4"}, shared={"R2","R3","R4"})
    for task in tasks:
        selected = []
        for row in reference:
            if state["variant"] != "custom":
                if not set(task["requirement_ids"]) & mapping[row["key"]]:
                    continue
            elif task["id"]=="style" and row["key"]=="amount":
                continue
            selected.append(row["key"])
        task["patterns"] = selected

