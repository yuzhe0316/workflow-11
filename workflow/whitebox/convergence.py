"""Bounded repair decisions. No model can mark an objective check as passed."""
from copy import deepcopy
from hashlib import sha256
import io
import json
import zipfile

from .engine import WhiteboxError

OWNERS = {
    "implementation": "文件负责人", "test": "独立测试负责人", "contract": "需求与契约负责人",
    "architecture": "架构负责人", "interface": "模块协调人", "false_positive": "证据复核",
    "environment": "执行环境", "model": "模型服务", "infeasible": "需求负责人", "conflict": "独立仲裁"
}
GUIDE = ("每个阻塞项另附 category（implementation/test/contract/architecture/interface/false_positive/"
         "environment/model/infeasible/conflict）、steps（复现步骤字符串）、expected、actual、"
         "evidence（所指文件中可检索的连续源码原文，6 至 500 字符）。禁止仅凭猜测登记。"
         "若且仅若唯一问题是 frozen_probes 中某个原样操作的断言不成立，另给 probe 字段，"
         "原样复制该用例对象，expected 写 expect.contains 的原值，actual 写推测出现的值。"
         "不同操作、不同条件或其他问题绝不能添加 probe。")


def policy(limit):
    small, large = limit <= 20, limit >= 100
    return dict(repairs=2 if small else 3, audits=2 if small else 4 if large else 3,
                no_progress=1 if small else 2, supplements=1, replans=1 if small else 2)


def record(state, decision, reason, **data):
    book = state.setdefault("convergence", {})
    book.setdefault("history", []).append(dict(decision=decision, reason=reason, **data))


def stop(state, reason, category="conflict"):
    record(state, "pause", reason, category=category, owner=OWNERS[category])
    raise WhiteboxError(reason, 409, "review_stalled")


def key(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def before_audit(state):
    book = state["convergence"]
    if book.get("screened") == _audit_id(state):
        stop(state, "本版本和验收条件已经审查，请补充复现信息，避免重复派发。")
    if book.get("audits", 0) >= book["policy"]["audits"]:
        stop(state, "已用完本轮独立审查次数，请调整方案或保留预览。", "architecture")
    book["audits"] = book.get("audits", 0) + 1


def _audit_id(state):
    return key([state.get("spec"), state.get("browser_plan"), state.get("sources"),
                state.get("review_observation")])


def qualified(row, state):
    return (isinstance(row, dict) and isinstance(row.get("category"), str) and row["category"] in OWNERS
            and row.get("requirement_id") in [r["id"] for r in state["spec"]["requirements"]]
            and isinstance(row.get("file"), str) and row["file"] in state["sources"]
            and all(isinstance(row.get(k), str) and row[k].strip() for k in ("issue","steps","expected","actual","evidence"))
            and row["expected"].strip() != row["actual"].strip()
            and 6 <= len(row["evidence"]) <= 500 and row["evidence"] in state["sources"][row["file"]])


def _disproved(state, row, seat):
    """Only a successful identical frozen assertion can refute a claim about that exact assertion."""
    probe = row.get("probe")
    if probe is None:
        return False
    frozen = (state.get("browser_plan") or {}).get("probes", [])
    if (not isinstance(probe, dict) or probe not in frozen
            or probe.get("requirement_id") != row["requirement_id"]
            or probe["expect"]["contains"] != row["expected"]
            or row["category"] not in ("implementation", "false_positive")):
        stop(state, "争议的复现操作、需求或断言与冻结用例不符，请独立复核。")
    number = frozen.index(probe) + 1
    book, audit = state["convergence"], _audit_id(state)
    proof = book.get("arbitration")
    if not proof or proof["audit"] != audit:
        proof = book["arbitration"] = dict(audit=audit, **measure(state))
    if f"case-{number}" not in proof["passed"]:
        return False
    record(state, "disproved", "独立浏览器复验通过，仅核销对应断言的争议。",
           requirement_id=row["requirement_id"], probe_index=number, seat=seat,
           manifest=proof["manifest"], audit=audit)
    return True


def screen(state, jobs, reports):
    """Insufficient evidence cannot cause a write. A correction must address the same allegation."""
    book = state["convergence"]
    book["screened"] = _audit_id(state)
    for report in reports:
        items = report["output"].get("findings")
        if not isinstance(items, list):
            stop(state, "审查输出缺少有效的问题列表。", "model")
        # The raw agent record and original review artifact must remain unchanged for replay.
        accepted = []
        for row in items:
            if not qualified(row, state):
                if (not isinstance(row, dict) or not isinstance(row.get("file"), str)
                        or row["file"] not in state["sources"]):
                    stop(state, "审查缺少明确文件，无法复现。")
                fingerprint = key([book["screened"], row.get("requirement_id"),
                                   row.get("file"), row.get("key") or row.get("issue")])
                asked = book.setdefault("supplements", [])
                if fingerprint in asked:
                    stop(state, "同一争议已要求补证，暂停进一步派发。")
                asked.append(fingerprint)
                record(state, "supplement", "只补充本条争议的复现证据，不修改代码。")
                answer, = jobs([(report["role"], "补全复现证据",
                                 "仅补充指定问题，返回 findings 数组，保留原 issue、file 和 requirement_id。" + GUIDE)],
                               dict(mode="supplement", finding=row, sources=state["sources"]), review=True)
                corrected = answer.get("findings")
                if (not isinstance(corrected, list) or len(corrected) != 1 or not qualified(corrected[0], state)
                        or corrected[0].get("probe") != row.get("probe")
                        or any(row.get(k) and corrected[0][k] != row[k] for k in ("issue", "file", "requirement_id"))):
                    stop(state, "补证后仍不能复现，保留争议并暂停。")
                row = corrected[0]
            if _disproved(state, row, report["role"]):
                continue
            if row["category"] != "implementation":
                stop(state, "转交" + OWNERS[row["category"]] + "核对 · " + row["issue"][:180], row["category"])
            accepted.append(row)
        report["output"] = dict(report["output"], findings=accepted)


def measure(state):
    """Probe only a fresh in-memory candidate, bound to this spec, never the user's live data."""
    from .custom import sources
    from .browser_runner import examine
    files = {"solution/"+k: v.encode() for k, v in sources(state).items()}
    files["artifacts/traceability.json"] = json.dumps(state["spec"]).encode()
    files["artifacts/browser-checks.json"] = json.dumps(state["browser_plan"]).encode()
    manifest = "".join(f"{sha256(data).hexdigest()}  {name}\n" for name, data in files.items())
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr("MANIFEST.sha256", manifest)
    result = examine({**state, "package": {"manifest": manifest}}, buffer.getvalue())
    report = result["report"]
    passed = [f"case-{r['index']}" for r in report["probes"] if r["passed"]]
    passed.extend(f"layout-{r['width']}" for r in report["layouts"] if r["passed"])
    return dict(passed=passed, failures=result["failures"][:6], manifest=result["manifest_sha256"])


def revise(state, jobs, tickets, seen, write_sources):
    """A candidate can only replace the best version after non-regression."""
    from .custom import repair
    book = state["convergence"]
    limits = book["policy"]
    baseline = key(state["sources"])
    ids = [d["id"] for d in tickets]
    attempts = book.setdefault("attempts", {})
    times = max(attempts.get(i, 0) for i in ids)
    if times >= limits["repairs"]:
        stop(state, "单项返修预算已用完，请调整验收方案。", "architecture")
    if times >= 2:
        stop(state, "两种修复策略未解决问题，需重新核对架构和接口。", "architecture")
    strategy = "依据定位证据局部修复"
    if times:
        analyst = next((seat for seat in ("technology","product","security")
                        if seat not in {d["seat"] for d in tickets}), None)
        if not analyst:
            stop(state, "当前复核席均参与了本组争议，需补充独立证据。")
        result, = jobs([(analyst, "独立根因复核", "只分析不同的根因，返回 summary 和 strategy 字符串。"
                         "无可行新策略时返回空 strategy，不修改文件。")],
                       dict(mode="root_cause", tickets=tickets, sources=state["sources"]), review=True)
        strategy = result.get("strategy")
        if not isinstance(strategy, str) or len(strategy.strip()) < 8:
            stop(state, "独立分析未能给出可复验的新策略。")
        strategy = strategy.strip()[:600]
    fingerprint = key([baseline, sorted(ids), strategy, state.get("review_observation")])
    if fingerprint in book.setdefault("strategies", []):
        stop(state, "同版本、同问题和同策略已经尝试，停止重复调用。")
    before = book.get("best")
    checks_key = key([state.get("spec"), state.get("browser_plan")])
    if not before or before["hash"] != baseline or before.get("checks_key") != checks_key:
        proof = book.get("arbitration")
        checked = proof if proof and proof["audit"] == _audit_id(state) else measure(state)
        before = dict(hash=baseline, checks_key=checks_key, **checked)
        book["best"] = before
    book["strategies"].append(fingerprint)
    for d in tickets:
        attempts[d["id"]] = attempts.get(d["id"], 0) + 1
    for ticket in tickets:
        ticket["strategy"] = strategy
    staged = deepcopy(tickets)
    candidate = {**state, "sources": dict(state["sources"])}
    updated, _ = repair(candidate, jobs, staged, seen=seen)
    version = key(candidate["sources"])
    if version == baseline or version in book.setdefault("versions", []):
        stop(state, "候选退回历史版本，保留现有源码。")
    after = dict(hash=version, checks_key=checks_key, **measure(candidate))
    book["versions"].extend([baseline, version])
    lost = sorted(set(before["passed"]) - set(after["passed"]))
    gained = sorted(set(after["passed"]) - set(before["passed"]))
    stagnant = not gained and bool(before["failures"])
    record(state, "rollback" if lost else "stagnant" if stagnant else "regression", strategy, previous=baseline,
           candidate=version, gained=gained, lost=lost, tickets=ids, failures=after["failures"])
    if lost:
        stop(state, "返修破坏已通过的检查，已丢弃候选并保留上个版本。", "implementation")
    if stagnant:
        book["stagnant"] = book.get("stagnant", 0) + 1
        if book["stagnant"] >= limits["no_progress"]:
            stop(state, "实测失败项未减少，未晋级本轮候选。")
        # Try the independent root-cause strategy from the last verified sources.
        # The failed candidate is retained in the ledger only and never installed.
        return revise(state, jobs, tickets, seen, write_sources)
    else:
        book["stagnant"] = 0
    state["sources"] = candidate["sources"]
    for ticket, revised in zip(tickets, staged):
        ticket.update(revised)
    write_sources(updated)
    book["best"] = after
