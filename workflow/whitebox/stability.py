"""Durable stop conditions and delivery decisions, shared by every run view."""
from hashlib import sha256
import json
import math
import re
import unicodedata

from .engine import WhiteboxError
from ..architecture import SPLIT
from ..store import utcnow

COMMANDS = ("set_budget", "acknowledge_pending", "check_browser")


def limit(value):
    if type(value) is not int or not 1 <= value <= 1000:
        raise WhiteboxError("请填写 1 到 1000 之间的整数作为本轮请求上限。", code="invalid_limit")
    return value


def limits(data):
    if not isinstance(data, dict) or not set(data) <= {"tokens", "seconds", "usd"}:
        raise WhiteboxError("请检查用量限制。", code="invalid_limit")
    for key, value in data.items():
        if (type(value) not in (int, float) or not 0 < value <= 10**12 or not math.isfinite(value)
                or (key != "usd" and type(value) is not int)):
            raise WhiteboxError("用量限制必须是正数，Token 和秒数使用整数。", code="invalid_limit")
    return dict(data)


def resolution(state):
    status = state["status"]
    if status == "completed":
        return state.get("delivery_status", "verified")
    if status == "waiting_human":
        return "decision"
    if state.get("pause"):
        return "decision" if state["pause"]["reason"] in ("stalled", "review_dispute", "retry_limit") else "paused"
    return {"failed":"blocked","cancelled":"stopped"}.get(status, "active")


def refresh(engine, state, *, receipts=None):
    budget = state["budget"] = engine.ledger.summary(
        state["id"], state.get("request_limit", 50), state.get("limits"), receipts=receipts)
    if budget.get("shared"):
        state.update(request_limit=budget["limit"], limits=budget["limits"])
    if state.get("status") == "completed" and state["variant"] == "custom":
        from .browser_evidence import current_evidence
        passed = current_evidence(state)
        state["delivery_status"] = "verified" if passed else "preview"
    if state.get("status") not in ("failed", "ready"):
        return
    state.pop("pause", None)
    if budget["pending"]:
        pending_ids = list(budget.get("pending_request_ids") or [])
        id_text = f"（待核对编号：{'、'.join(pending_ids[:6])}）" if pending_ids else ""
        state["pause"] = dict(
            reason="receipt_pending",
            message=f"有请求未收到回执{id_text}，可能已经计费。请先核对服务商记录，禁止自动重发。",
            pending_request_ids=pending_ids,
            pending_requests=list(budget.get("pending_requests") or []),
        )
    elif state.get("budget_blocked") and budget.get("stop_reason") and not (
            state["status"]=="ready" and state.get("stage")=="release" and state["variant"] in SPLIT
            and (state.get("review") or {}).get("verdict")=="pass"):
        state["pause"] = dict(reason="budget_exhausted", message=budget["stop_reason"])
    elif state.get("review_hold"):
        hold = state["review_hold"]
        if hold["escalated"]:
            state["pause"] = dict(reason="review_dispute", message="补证后仍有阻塞意见，已停止本版复核。请从此版继续，调整方案后重新验收。")
        else:
            state["pause"] = dict(reason="stalled", message="复核发现阻塞问题。可补充一次可核实的证据，原版和已通过的审查记录均保留。")
    elif state.get("retry_progress", {}).get("exhausted"):
        state["pause"] = dict(reason="retry_limit", message="补充证据后同一组角色仍未通过。本版已停止重试，请从版本记录调整方案后继续。")
    elif state.get("stalled"):
        state["pause"] = dict(reason="stalled", message="同一原因反复失败或返修没有改变源码。请补充复现证据或说明调整再重试。")
    if state["status"] == "failed" and state.get("pause"):
        state["error"] = state["pause"]["message"] + " " + next(
            (n.get("error") or "" for n in state["nodes"] if n["status"] == "failed"), "")


def failed(engine, state, node, error):
    # Budget and network uncertainty are not code defects.
    batch = [r for r in state["agent_runs"][node.get("attempt_start", 0):] if r["status"] == "failed"]
    kinds = sorted((r["role"], (r.get("output") or {}).get("_reason") or r["summary"]) for r in batch)
    if state["variant"] in SPLIT and node["id"] == "review":
        objections = [dict(role=r["role"], label=r["label"], summary=r["summary"]) for r in batch
                      if (r.get("output") or {}).get("_reason") == "review_blocked"]
        if objections:
            notes = state.get("_seat_notes", {}).get("review", {})
            state["review_hold"] = dict(items=objections,
                escalated=any(notes.get(r["role"], {}).get("objection") for r in objections))
    if any(k == "budget_exhausted" for _, k in kinds):
        state["budget_blocked"] = True
        return
    if any(k == "receipt_pending" for _, k in kinds):
        return
    if state["variant"] in SPLIT and batch and not state.get("review_hold"):
        # The error wording is not progress. Group equivalent failed seats by real inputs,
        # keeping the operator's supplemental note out of the comparison.
        inputs = [(r["role"], r.get("route_signature"),
                   {k:v for k,v in (r.get("context") or {}).items() if k != "operator_diagnostic"})
                  for r in sorted(batch, key=lambda item:item["role"]) if r.get("node") == node["id"]]
        key = sha256(json.dumps([node["id"], state.get("spec_hash"), inputs], sort_keys=True).encode()).hexdigest()
        groups = state.setdefault("_failure_groups", {})
        groups[key] = count = groups.get(key, 0) + 1
        state["retry_progress"] = dict(node=node["id"], roles=sorted({r["role"] for r in batch}),
                                       occurrences=count, exhausted=count >= 3)
        if count >= 2:
            state["stalled"] = True
        return
    code = getattr(error, "code", "")
    signature = sha256(json.dumps([node["id"], state.get("spec_hash"), state.get("sources"),
                                   code, kinds or str(error)[:800]], sort_keys=True).encode()).hexdigest()
    if state.get("failure_signature") == signature or code in ("review_stalled", "revision_scope") or (
            state.get("architecture") and code == "review_blocked"):
        state["stalled"] = True
    state["failure_signature"] = signature


def allow_retry(state, note):
    note = note.strip()
    clean = re.sub(r"[\s。，、,;；!！?？]+", "", unicodedata.normalize("NFKC", note).casefold())
    fingerprint = sha256((state["stage"] + "\n" + clean).encode()).hexdigest()
    used = state.setdefault("_retry_evidence", [])
    if len(clean) < 4 or len(note) > 2000 or note == state.get("last_retry_note") or fingerprint in used:
        raise WhiteboxError("请记录本次新增的复现信息或已做的调整，至少 4 个字。", code="evidence_required")
    used.append(fingerprint)
    if state["variant"] in SPLIT:
        stage = state["stage"]
        hold = state.pop("review_hold", None)
        objections = {row["role"]:row["summary"] for row in hold["items"]} if hold else {}
        notes = state.setdefault("_seat_notes", {}).setdefault(stage, {})
        node = next(n for n in state["nodes"] if n["id"] == stage)
        for row in state["agent_runs"][node.get("attempt_start", 0):]:
            role = row["role"]
            if row["status"] == "failed" and (not objections or role in objections):
                prior = notes.get(role, {})
                notes[role] = dict(note=note, objection=objections.get(role) or prior.get("objection"))
    state.pop("pause", None)
    state.pop("stalled", None)
    state["last_retry_note"] = note


def handle(engine, state, action, note, command_id, resource_limits=None):
    run_id = state["id"]
    if action == "set_budget":
        value = limit(int(note) if re.fullmatch("[0-9]{1,4}", note) else 0)
        if value < state["budget"]["used"]:
            raise WhiteboxError("上限不能低于已用次数。", code="invalid_limit")
        state["request_limit"] = value
        if resource_limits is not None:
            state["limits"] = limits(resource_limits)
        engine.ledger.adjust(run_id, value, state.get("limits"))
        state["orchestration"]["router"]["parallelism"] = 1 if state.get("limits") else 3
        title, details = "已调整项目请求上限", {"limit": value, "limits": state.get("limits", {})}
    elif action == "acknowledge_pending":
        count = engine.ledger.acknowledge(run_id)
        title, details = "已核对未结请求，保留已用次数", {"count": count}
    else:
        from .browser_runner import examine
        payload, _ = engine.package_bytes(run_id)
        try:
            result = examine(state, payload)
        except (ValueError, OSError) as exc:
            result = dict(status="incomplete", checked_at=utcnow(), covered=[],
                          missing=[r["id"] for r in state["spec"]["requirements"]],
                          summary=str(exc) if isinstance(exc, ValueError) else "无法读取验收文件。")
        state["browser_evidence"] = result
        trace = state["traceability"]
        for item in trace["requirements"]:
            item["browser_verified"] = item["id"] in result["covered"]
        trace["summary"]["browser_verified"] = len(result["covered"])
        trace["scope"] = "静态检查与模型审阅 · " + result["summary"]
        title = result["summary"]
        details = {k: v for k, v in result.items() if k != "report"}
        details.update(gate="G-BROWSER", passed=result["status"] == "passed", computed_at=result["checked_at"])
    engine._append(state, "gate.checked" if action == "check_browser" else "human.returned",
                   title, dict(details, decision=action, node_id=state["stage"]),
                   command_id=command_id, action=action)
    return engine.get_run(run_id)


def recover(engine):
    """Called once after obtaining the workspace lease, never during a live request."""
    from .nodes import WORKFLOW_ID
    for state in engine.store.list_runs():
        if state.get("flow") != WORKFLOW_ID:
            continue
        pending = engine.ledger.pending_details(state["id"])
        if state.get("status") != "running":
            if pending and state.get("status") in ("failed", "ready"):
                refresh(engine, state)
            continue
        node = engine._node(state, state["stage"])
        completed_roles = [
            row.get("role")
            for row in state.get("agent_runs", [])
            if row.get("node") == node["id"] and row.get("status") == "completed" and row.get("role")
        ]
        # A crash between gate.checked and node.completed must not skip a human gate.
        # Keep completed agent_runs intact so already-finished roles are reused and never re-dispatched.
        if pending:
            pending_ids = [item["id"] for item in pending]
            reason = (
                f"上次执行中断，存在未结算请求（{'、'.join(pending_ids[:6])}）。"
                "已保留已完成角色成果，请先核对回执再继续，禁止自动重发。"
            )
        else:
            reason = "上次执行中断。已保留已完成角色返回结果，核对后可从当前节点继续。"
        for row in state["agent_runs"]:
            if row.get("status") == "running":
                row.update(status="failed", finished_at=utcnow(), summary=reason)
        node.update(status="failed", error=reason, finished_at=utcnow())
        node.setdefault("proof", {}).update(passed=False, reason=reason)
        state.update(status="failed", error=reason)
        refresh(engine, state)
        engine._append(
            state,
            "node.failed",
            reason,
            {
                "node_id": node["id"],
                "reason": reason,
                "retained_roles": sorted(set(completed_roles)),
                "pending_request_ids": [item["id"] for item in pending],
            },
        )
