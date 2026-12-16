"""按需生成独立网页。模型只提供文本，宿主控制文件、依赖、校验与发布。"""
import os
import re
import shutil
from pathlib import Path
import subprocess
import zipfile
from hashlib import sha256
from functools import partial
from html import escape

from . import content, handlers, nodes
from .engine import WhiteboxError
from .web_contract import embedded_assets, inspect_markup, wants_single_file
from ..provider import supports_web_generation

FILES = {"markup": "index.html", "style": "style.css", "logic": "app.js"}
ROLES = {"markup": "页面结构", "style": "视觉样式", "logic": "交互逻辑"}
MAX_FILE_CHARS = 120_000
RESUMABLE = {"planning", "design_review", "coding"}
POLICY = "default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; object-src 'none'"


def configure(state):
    titles = {"coding": "分工生成网页", "api_test": "结构与语法检查",
              "e2e_test": "交互与验收审阅", "release": "封存与完整性验证"}
    for node in state["nodes"]:
        if node["id"] in titles:
            node["title"] = titles[node["id"]]
            node["description"] = node["title"]
    for block in state["orchestration"]["blocks"]:
        if block["id"] == "delivery":
            block.update(mission="分工生成网页并校验源码。", handoff="交付网页、静态检查与验收清单。")
        if block["id"] == "assurance":
            block.update(mission="三席复核并验证 ZIP 内容。", handoff="交付源码包与复核记录。")


def text(value, limit=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\0" in value:
        raise ValueError("模型缺少有效文本或超出长度限制")
    return value.strip()


def _proof_snippet(value, source):
    """Keep a bounded snippet only when that exact text occurs in the source."""
    if not isinstance(value, str) or not value.strip() or len(value) > 2000 or "\0" in value:
        raise ValueError("复验证据缺少有效文本")
    raw = value.strip()
    if len(raw) < 6:
        raise ValueError("复验证据过短")
    if raw in source:
        return raw[:300]
    # Models sometimes concatenate two real excerpts with an ellipsis. Accept
    # only one independently contiguous fragment; never reconstruct missing code.
    parts = [part.strip() for part in re.split(r"(?:…|\.{3})+", raw)]
    parts.extend(line.strip() for line in raw.splitlines())
    for part in sorted(set(parts), key=len, reverse=True):
        if len(part) >= 6 and part in source:
            return part[:300]
    raise ValueError("复验证据无法在对应源码中定位")


def strings(value):
    if not isinstance(value, list) or len(value) > 20:
        raise ValueError("模型未返回有效的清单")
    return [text(v, 500) for v in value]


def _validate_job(node, role, data):
    """A malformed response must fail its own seat, not poison future retries."""
    if not isinstance(data, dict) or data.get("error"):
        raise ValueError("模型没有返回可用的任务结果")
    text(data.get("summary"))
    if node == "planning":
        for name in FILES:
            text(data.get(name), 4000)
        if role == "estimator":
            hours = data.get("hours")
            if not isinstance(hours, dict) or not all(
                    type(hours.get(k)) in (int, float) and 0 < hours[k] <= 1000 for k in FILES):
                raise ValueError("缺少有效的分工估算")
    if node == "coding":
        text(data.get("code"), MAX_FILE_CHARS)


def _prior_job(state, node, job):
    """Reuse completed work only within this run, with the same inputs and routing."""
    stage, role = node["id"], job["role"]
    if node["attempt"] < 2 or not job.get("route_signature"):
        return None
    context = {**job["context"], "spec_hash": state["spec_hash"]}
    for row in reversed(state["agent_runs"]):
        if (row["node"] != stage or row["role"] != role or row["status"] != "completed"
                or row["id"] not in node["agent_ids"] or row.get("context") != context
                or row.get("actor_id") != f"{state['id']}/{stage}/{role}"
                or row.get("layer") != ("review" if stage == "design_review" else "team")):
            continue
        if "route_signature" in row:
            if row["route_signature"] != job["route_signature"] or row["instruction"] != job["instruction"]:
                continue
        # v1.3.0 stored only the pinned model. Accept its exact original
        # summary-only contract for WB05, never for code or release verification.
        elif not (stage == "design_review" and job["pinned"] and row["model"] == job["model"]
                  and row.get("instruction") == job["legacy_instruction"]):
            continue
        try:
            _validate_job(stage, role, row.get("output"))
        except ValueError:
            continue
        if row["output"]["summary"] == row["summary"]:
            return row
    return None


def check_dom(spec, files):
    dom = inspect_markup(spec, files["markup"])
    if "issue" in dom:
        raise ValueError(dom["issue"])
    if not files["style"].strip() or "{" not in files["style"]:
        raise ValueError("页面样式为空")
    return dom


def _node_runtime():
    # Use the desktop app's bundled Node runtime for syntax checks on a clean PC.
    app = Path(__file__).resolve().parents[2]
    if app.name == "backend" and app.parent.name == "app" and app.parent.parent.name == "resources":
        exe = app.parents[2] / "Heliu.exe"
        if exe.is_file():
            return str(exe), dict(os.environ, ELECTRON_RUN_AS_NODE="1")
    return shutil.which("node"), None


def check_logic(files):
    node, env = _node_runtime()
    if not node:
        raise ValueError("未找到 Node.js，无法检查生成的脚本语法")
    # 仅通过标准输入解析，不运行模型代码。
    result = subprocess.run([node, "--check"], input=files["logic"], text=True,
                            encoding="utf8", errors="replace", capture_output=True, timeout=15,
                            env=env, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    if result.returncode:
        raise ValueError("JavaScript 语法错误：" + result.stderr[:600])
    return {"summary": "Node.js 语法检查通过，未执行生成脚本"}


def sources(state):
    spec, files = state["spec"], state["sources"]
    policy = POLICY
    head = '<link rel="stylesheet" href="style.css"><script defer src="app.js"></script>'
    tail = ""
    if state.get("single_file"):
        policy, head, tail = embedded_assets(files, policy)
    page = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(spec["title"])}</title>{head}</head><body>'
            + files["markup"] + tail + '</body></html>')
    return {"index.html": page, "style.css": files["style"], "app.js": files["logic"]}


def run_node(engine, state, node_id):
    node = engine._node(state, node_id)
    provider = engine.run_provider(state.get("service_id", ""), state.get("model", ""))
    if not supports_web_generation(provider):
        raise ValueError("请恢复所有网页研发角色的模型服务，再重试当前节点。")
    block_id = nodes.block_id_of(node_id)
    block = next(b for b in state["orchestration"]["blocks"] if b["id"] == block_id)
    if block["status"] != "completed":
        block.update(status="active", lead_agent_id=state["executor_id"])
    spec = state.get("spec")
    base = {"idea": state["idea"], "revision": state.get("revision", ""), "spec": spec}

    def jobs(requests, context, review=False, records=False):
        def job(role, label, instruction, assignment=None):
            prompt = ("交付目标为离线单页 Web 应用，不依赖网络、第三方库、服务端或构建工具。"
                      "严格遵循冻结规格，若有迭代意见请一并满足。返回 JSON 对象，包含简短中文 summary。"
                      + instruction)
            payload = {**base, **context, **(assignment or {}), "kind": "web_project", "node": node_id, "seat": role}
            legacy_instruction = prompt
            if node_id == "design_review":
                prompt += ('只输出 {"summary":"…"}，仅此一个字段。用 150 至 450 个汉字给出评审结论，'
                           '按需求编号列出最关键的风险、修正措施和验收依据。不要复述计划或展开测试报告。')
            elif node_id == "planning":
                prompt += ("仅返回 summary、markup、style、logic 四个字符串，各不超过 1500 字。"
                           + ("另附 hours 对象。" if role == "estimator" else "不加其他字段。"))
            elif role in FILES:
                prompt += ("只返回 summary 和 code 两个字符串。宿主负责组装最终 HTML，包括单文件内联打包。"
                           "分工时始终独立返回 HTML 正文片段、纯 CSS 或纯 JS，不得把其他文件并入 code。")
                if role == "markup":
                    payload["required_ids"] = [r["element"] for r in spec["requirements"]]
                    prompt += ("required_ids 中每个值必须恰好一次作为对应功能的真实 id 属性。"
                               "禁止仅用 class、隐藏占位或空锚点代替。组合需求用包含相关内容的容器，"
                               "保留已有 id 和导航、事件绑定，不得插入 script、style、内联事件或文档外壳。")
            meta = {}
            call = partial(provider.generate, role, prompt, payload, "balanced")
            if node_id in RESUMABLE and hasattr(provider, "prepare_web_job"):
                call, signature, model, pinned = provider.prepare_web_job(role, prompt, payload)
                meta = dict(route_signature=signature, model=model, pinned=pinned, legacy_instruction=legacy_instruction)

            def work():
                result = call()
                data = result["data"]
                _validate_job(node_id, role, data)
                return {**data, "_model": result["model"], "_usage": result.get("usage", {})}
            return dict(role=role, label=label, instruction=prompt, context=payload, work=work, **meta)
        dispatch = engine._reviewers if review else engine._agents
        specs = [job(*req) for req in requests]
        ready, pending = {}, []
        for item in specs:
            previous = _prior_job(state, node, item)
            if previous:
                ready[item["role"]] = previous
            else:
                pending.append(item)
        if ready:
            ids = [row["id"] for row in ready.values()]
            node.setdefault("reused_agent_ids", []).extend(ids)
            engine._append(state, "decision.automatic", "沿用已核对的角色结果", {
                "node_id": node_id, "attempt": node["attempt"], "agent_ids": ids, "decision": "reuse"})
        if pending:
            for row in dispatch(state, node_id, pending):
                ready[row["role"]] = row
        dispatched = [ready[item["role"]] for item in specs]
        return dispatched if records else [r["output"] for r in dispatched]

    def artifact(filename, title, data, kind="doc"):
        return engine._artifact(state, node_id, kind, filename, title, content.dump(data), title)

    def finish(summary):
        node["summary"] = summary
        engine._check(state, node_id, node_id, node["title"], True, summary)

    def write_sources(updated=FILES):
        current = sources(state)
        if state.get("single_file") and updated and "markup" not in updated:
            updated = ["markup", *updated]
        for role in updated:
            path = FILES[role]
            engine._write_file(state, node_id, "code", "solution/" + path, path, current[path], "按需生成")

    if node_id == "intake":
        state["intake"] = {"goal": state["idea"], "target": "独立网页"}
        artifact("brief.json", "原始需求", state["intake"])
        finish("已记录应用目标和离线交付范围")
    elif node_id == "meeting":
        roles = [("product", "产品", "关键场景"), ("architect", "架构", "技术可行性"), ("challenger", "质疑", "范围和风险")]
        proposals = jobs([(r, label, f"从{focus}提出具体方案，must_have 和 concerns 均为字符串数组。")
                          for r, label, focus in roles], {})
        rows = [dict(seat=r, label=label, summary=d["summary"], must_have=strings(d["must_have"]),
                     concerns=strings(d["concerns"])) for (r, label, _), d in zip(roles, proposals)]
        state["meeting"] = {"proposals": rows, "consensus": [], "decisions": []}
        artifact("meeting.json", "三席方案", rows)
        finish("产品、架构及质疑三席已分别提交方案")
    elif node_id == "spec":
        data, = jobs([("designer", "规格汇总", "审阅三席意见并收敛。返回 title 和 requirements 数组，"
                       "包含 1 至 8 项，每项提供 title、acceptance、element（唯一英文 DOM id，作为该需求入口）。")],
                     {"proposals": state["meeting"]["proposals"]})
        rows = data["requirements"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 8:
            raise ValueError("需求数量必须为 1 至 8 项")
        requirements = [dict(id=f"R{i}", title=text(r["title"], 160), acceptance=text(r["acceptance"], 500),
                             element=text(r["element"], 64)) for i, r in enumerate(rows, 1)]
        ids = {r["element"] for r in requirements}
        if len(ids) != len(rows) or not all(re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", value) for value in ids):
            raise ValueError("需求入口编号无效或重复")
        state["spec"] = dict(title=text(data["title"], 120), summary=data["summary"], requirements=requirements)
        state["meeting"]["consensus"] = [r["title"] for r in requirements]
        state["meeting"]["decisions"] = [dict(id=r["id"], text=r["acceptance"]) for r in requirements]
        artifact("spec.json", "冻结规格", state["spec"], "spec")
        finish(data["summary"])
    elif node_id == "planning":
        seats = [("pm", "任务拆解", "逐项拆解需求及验收工作"), ("scheduler", "编排", "定义组件依赖与接口"),
                 ("estimator", "估算", "估算工作量与实现风险")]
        plans = jobs([(role, label, task+"。分别为 markup、style、logic 三个文件返回同名字段，值为具体指导字符串。"
                       + ("另返回 hours 对象，markup、style、logic 各为正数工时。" if role == "estimator" else ""))
                      for role, label, task in seats], {})
        hours = plans[2]["hours"]
        tasks = [dict(id=k, title=v, path=FILES[k], estimate_hours=hours[k], depends_on=[] if k=="markup" else ["markup"],
                      guidance=[text(d[k], 4000) for d in plans],
                      requirement_ids=[r["id"] for r in spec["requirements"]]) for k,v in ROLES.items()]
        state["work_plan"] = tasks
        state["plan"] = {"tasks": tasks, "critical_path": content.critical_path(tasks), "total_hours": sum(hours[k] for k in FILES)}
        artifact("plan.json", "任务与接口分工", state["plan"], "plan")
        finish("页面结构先行，样式和交互共享页面契约并行实现")
    elif node_id == "design_review":
        seats = [("test_lead", "测试"), ("risk_manager", "风险"), ("reviewer", "设计")]
        results = jobs([(r, label, f"按{label}维度检查计划，给出可直接用于编码的修正建议。")
                        for r,label in seats], {"plan": state["plan"]}, True)
        state["design_review"] = [r["summary"] for r in results]
        artifact("design-review.json", "设计修改意见", state["design_review"], "review")
        finish("三席意见将作为编码约束传给各文件负责人")
    elif node_id == "coding":
        context = {"plan": state["plan"], "advice": state["design_review"]}
        page, = jobs([("markup", "页面结构", "code 字段只写 body 内部 HTML 片段，含全部约定 id 和功能控件。"
                       "不要内联事件、脚本、样式或外链。")], context)
        markup = text(page["code"], MAX_FILE_CHARS)
        css, js = jobs([("style", "样式", "code 只写完整响应式 CSS，匹配现有页面结构。"),
                        ("logic", "交互", "code 只写完整普通 JavaScript，使用真实控件实现全部交互，defer 加载。")],
                       {**context, "markup": markup})
        state["sources"] = dict(markup=markup, style=text(css["code"], MAX_FILE_CHARS),
                                logic=text(js["code"], MAX_FILE_CHARS))
        write_sources()
        finish("三个文件已生成，等待独立检查")
    elif node_id == "api_test":
        files, reused = _static_draft(state)
        if reused:
            node["reused_agent_ids"] = [reused]
            engine._append(state, "decision.automatic", "从结构检查已有进展的返修稿继续", {
                "node_id": node_id, "attempt": node["attempt"], "agent_ids": [reused], "decision": "resume_draft"})

        def inspect_syntax():
            try:
                return check_logic(files)
            except ValueError as exc:
                return {"summary": str(exc), "issue": str(exc), "file": "logic"}

        reports = engine._agents(state, node_id, [
            dict(role="dom", label="页面契约", instruction="检查全部约定入口及禁止项",
                 work=lambda: inspect_markup(spec, files["markup"])),
            dict(role="syntax", label="脚本语法", instruction="只解析 JavaScript", work=inspect_syntax)])
        checks = [r["output"] for r in reports]
        problems = [dict(r) for r in checks if "issue" in r]
        if not files["style"].strip() or "{" not in files["style"]:
            problems.append({"file": "style", "issue": "页面样式为空"})
        if problems:
            if not _node_runtime()[0]:
                raise ValueError("未找到 Node.js，请安装后重试")
            artifact("static-before-repair.json", "修复前静态检查", checks + [
                p for p in problems if p["file"] == "style"], "test")
            updated, checks = repair(state, jobs, problems, draft=files)
        else:
            updated = ["markup"] if reused else []
            state["sources"] = files
        if wants_single_file(spec) and not state.get("single_file"):
            embedded_assets(state["sources"], POLICY)
            state["single_file"] = True
            if "markup" not in updated:
                updated.append("markup")
        if updated:
            write_sources(updated)
        artifact("static.json", "静态检查", checks, "test")
        _record_static(engine, state, node_id, checks)
        finish("页面入口与 JavaScript 语法检查通过")
    elif node_id == "e2e_test":
        reports = jobs([(r, label, "静态审阅源码，针对"+label+"列出可在浏览器手动复现的步骤和预期结果，"
                         "返回 cases 字符串数组。不要声称运行了网页。")
                        for r,label in [("flows", "主流程"), ("edges", "异常边界")]], {"sources": state["sources"]})
        cases = [strings(r["cases"]) for r in reports]
        if not all(cases):
            raise ValueError("未生成完整验收步骤")
        state["cases"] = cases
        artifact("acceptance.json", "浏览器验收清单", cases, "test")
        finish("已生成主流程和边界验收清单，尚未在浏览器实测")
    elif node_id == "review":
        try:
            review(engine, state, jobs, write_sources, artifact, finish)
        finally:
            artifact("defects.json", "逐条核销记录", state["defects"], "review")
    elif node_id == "release":
        release(engine, state, artifact, finish)


def _record_static(engine, state, node_id, checks):
    """每个 DOM 入口对应一条需求，浏览器实测另计。"""
    dom, syntax = checks
    for req in state["spec"]["requirements"]:
        engine._check(state, node_id, "dom_" + req["id"], req["id"] + " · " + req["title"],
                      req["element"] in dom["ids"], "页面入口 #" + req["element"] + " · 仅静态检查")
    engine._check(state, node_id, "syntax", "JavaScript 语法", "issue" not in syntax, syntax["summary"])


REVIEW_SEATS = {"product": "需求覆盖", "technology": "交互逻辑", "security": "安全与数据边界"}
RECHECK_BATCH = 12  # Per request, not a limit on open tickets or review rounds.
MAX_REVIEW_AUDITS = 3
MAX_VERIFY_ROUNDS = 2


def _static_draft(state):
    """Replay only monotonically improving WB07 markup candidates, never a failed file on disk."""
    files = state["sources"]
    spec = state["spec"]
    current = inspect_markup(spec, files["markup"])
    reused = None
    if "issue" not in current:
        return files, reused
    for record in state["agent_runs"]:
        if (record.get("node") != "api_test" or record.get("role") != "markup"
                or record.get("status") != "completed"
                or record.get("actor_id") != f"{state['id']}/api_test/markup"):
            continue
        ctx = record.get("context") or {}
        if (ctx.get("spec") != spec or ctx.get("spec_hash") != state["spec_hash"]
                or ctx.get("sources", {}).get("markup") != files["markup"]):
            continue
        try:
            candidate = text((record.get("output") or {}).get("code"), MAX_FILE_CHARS)
        except ValueError:
            continue
        after = inspect_markup(spec, candidate)
        if (set(current["ids"]) <= set(after["ids"])
                and set(after["violations"]) <= set(current["violations"])
                and (len(after["missing_ids"]) < len(current["missing_ids"])
                     or len(after["violations"]) < len(current["violations"]))):
            files = {**files, "markup": candidate}
            reused, current = record["id"], after
    return files, reused


def repair(state, jobs, findings, *, draft=None):
    """按文件合并返修，同一文件只有一名写入者。统一回归通过后才替换本轮源码。"""
    owners = {d["file"] for d in findings}
    updated, records = dict(draft or state["sources"]), {}
    for wave in (("markup",), ("style", "logic")):
        requests = []
        for name in wave:
            if name not in owners:
                continue
            assigned = [{k: d[k] for k in ("id", "file", "title", "issue", "acceptance", "verification") if k in d}
                        for d in findings if d["file"] == name]
            assignment = {"sources": {"markup": updated["markup"], name: updated[name]}, "findings": assigned}
            if draft is not None and name == "markup":
                report = inspect_markup(state["spec"], updated["markup"])
                assignment.update(missing_ids=report["missing_ids"], preserve_ids=report["ids"],
                                  violations=report["violations"])
            requests.append((name, ROLES[name]+"返修",
                             f"仅修正 {name} 的 findings，code 返回该文件完整新内容。"
                             "markup 只能写 body 内部片段，样式和 JS 独立。保留其他功能及接口。",
                             assignment))
        if requests:
            for record in jobs(requests, {}, records=True):
                role = record["role"]
                updated[role] = text(record["output"]["code"], MAX_FILE_CHARS)
                records[role] = record
    checks = [check_dom(state["spec"], updated), check_logic(updated)]
    if draft is not None and "markup" in records:
        lost = set(inspect_markup(state["spec"], draft["markup"])["ids"]) - set(checks[0]["ids"])
        if lost:
            raise ValueError("返修移除了原有页面入口：" + ", ".join(sorted(lost))[:400])
    if state.get("single_file") or (draft is not None and wants_single_file(state["spec"])):
        embedded_assets(updated, POLICY)
    changed = [name for name in FILES if updated[name] != state["sources"][name]]
    state["sources"] = updated
    for d in findings:
        if "id" in d:
            record = records[d["file"]]
            d.update(fix_agent_id=record["actor_id"], fix_summary=record["summary"][:500],
                     fix_attempts=d.get("fix_attempts", 0)+1)
    return changed, checks


def _file_hashes(state):
    contents = sources(state)
    if state.get("single_file"):
        # CSS/JS repairs regenerate the combined page, not the markup owner's fragment.
        contents["index.html"] = state["sources"]["markup"]
    return {role: sha256(contents[path].encode()).hexdigest() for role, path in FILES.items()}


def _proof_current(defect, state, hashes):
    """旧记录、被改写的文件和缺少独立复验的修复均需重新核销。"""
    key = defect["file"]
    return (defect["status"] == "closed" and defect.get("verified_sha256") == hashes[key]
            and defect.get("fix_agent_id") and defect.get("verify_agent_id") == f"{state['id']}/review/{defect['seat']}"
            and defect["fix_agent_id"] != defect["verify_agent_id"]
            and defect.get("verification") and defect.get("evidence")
            and defect["evidence"] in state["sources"][key])


def _open(defect, reason):
    defect.update(status="open", verification=reason, evidence="", verified_sha256=None)


def _title_key(key, req, title):
    """Exact-title fallback for older records that do not carry a report key."""
    normalized = " ".join(title.casefold().split())
    return "text-" + sha256(f"{key}\0{req}\0{normalized}".encode()).hexdigest()[:24]


def _finding_key(row, key, req, title):
    """Prefer a stable model key; malformed or absent keys retain exact-title dedupe."""
    raw = row.get("key")
    if isinstance(raw, str) and len(raw) <= 120:
        tokens = re.findall(r"[a-z0-9]+", raw.casefold())
        if 2 <= len(tokens) <= 12:
            return ".".join(tokens)
    return _title_key(key, req, title)


def _defect_key(defect):
    return defect.get("key") or _title_key(defect["file"], defect.get("requirement_id"), defect["title"])


def _next_defect_id(state):
    """Defect IDs are monotonic across archived review cycles and never reused."""
    history = state.setdefault("defect_history", [])
    used = 0
    for defect in [*(state.get("defects") or []), *history]:
        value = str(defect.get("id") or "")
        if value.startswith("D") and value[1:].isdigit():
            used = max(used, int(value[1:]))
    sequence = max(int(state.get("defect_seq") or 0), used) + 1
    state["defect_seq"] = sequence
    return f"D{sequence}"


def restart_review_cycle(engine, state, artifact=None):
    """Archive the active ledger and start a clean review of the current sources.

    This is an explicit recovery operation for a legacy or non-converging ledger.
    It never rewrites or deletes prior defect records from the event history.
    """
    active = state.get("defects") or []
    if not active:
        raise ValueError("当前没有可归档的审查台账")
    current = int((state.get("review_cycle") or {}).get("number") or 1)
    archive = [dict(item, cycle=item.get("cycle", current)) for item in active]
    history = state.setdefault("defect_history", [])
    history.extend(archive)
    state["defects"] = []
    state["review_cycle"] = {"number": current + 1, "previous_count": len(archive)}
    state["review"] = dict(verdict="blocked", summary=f"第 {current + 1} 次审查周期待执行")
    state.pop("review_hash", None)
    if artifact is not None:
        artifact(f"defects-cycle-{current}.json", f"第 {current} 次审查历史台账",
                 archive, "review")
    engine._append(state, "decision.automatic", f"开启第 {current + 1} 次质量审查周期", {
        "decision": "review_cycle_restarted",
        "previous_cycle": current,
        "next_cycle": current + 1,
        "archived_defects": len(archive),
    })
    return state


def _collect_findings(engine, state, reports, hashes):
    """Exact normalized reports reuse an ID; uncertain paraphrases stay separate."""
    defects = state["defects"]
    specs = {r["id"]: r["acceptance"] for r in state["spec"]["requirements"]}
    reported = set()
    for record in reports:
        seat = record["role"]
        rows = record["output"].get("findings")
        if not isinstance(rows, list):
            raise ValueError("无效的审查结果")
        for row in rows:
            key = row.get("file") if isinstance(row, dict) else None
            if not isinstance(key, str) or key not in FILES:
                raise ValueError("审查意见引用未知文件")
            req = row.get("requirement_id", next(iter(specs)) if len(specs) == 1 else None)
            if not isinstance(req, str) or req not in specs:
                raise ValueError("审查意见必须关联冻结规格中的需求编号")
            title = text(row["issue"], 500)
            title_key = _title_key(key, req, title)
            issue_key = _finding_key(row, key, req, title)
            matches = [d for d in defects if d["file"] == key and d["seat"] == seat
                       and d.get("requirement_id", req) == req
                       and title_key == _title_key(
                           d["file"], d.get("requirement_id"), d["title"])]
            if matches:
                # Reopen only the canonical record. Old duplicate rows stay closed as
                # history instead of multiplying the repair queue again.
                matches.sort(key=lambda item: (
                    int(item["id"][1:]) if item["id"][1:].isdigit() else item["id"]))
                d = matches[0]
                if _proof_current(d, state, hashes):
                    # An independent verifier has already accepted the evidence for
                    # this exact source version. A bare re-report cannot reopen it.
                    continue
                _open(d, "全量复审再次确认此根因")
                d.update(key=d.get("key", issue_key), reported_sha256=hashes[key],
                         requirement_id=req, acceptance=specs[req])
                reported.add(d["id"])
                continue
            defect = dict(id=_next_defect_id(state), node_id="review", seat=seat, file=key, title=title,
                          key=issue_key,
                          severity="blocking", type=REVIEW_SEATS[seat], status="open", blocking=True,
                          requirement_id=req, acceptance=specs[req], location="solution/"+FILES[key],
                          reported_sha256=hashes[key], verified_sha256=None, fix_attempts=0,
                          fix_agent_id=None, fix_summary="", verify_agent_id=None, verification="待返修", evidence="")
            defects.append(defect)
            reported.add(defect["id"])
            engine._append(state, "objection.raised", f"{defect['id']} {title}", {
                "objection_id": defect["id"], "defect_id": defect["id"], "node_id": "review",
                "severity": defect["severity"], "blocking": True, "kind": defect["type"],
                "location": defect["location"], "acceptance": specs[req], "requirement_id": req,
            })
    return reported


def _verify_previous(engine, state, reports, previous, reported, hashes):
    """核销仅接受原审查席对应编号的唯一答复，拒绝沉默、冲突与无出处的证据。"""
    replies = {d["id"]: [] for d in previous}
    for record in reports:
        output = record["output"]
        items = output.get("rechecks", [])
        if not isinstance(items, list):
            raise ValueError("复验必须按编号逐条返回")
        # Some models put answers under the input key. Never treat an echo of
        # the assignments as a verdict, or let two answers count as one.
        alternate = output.get("previous")
        if isinstance(alternate, list):
            items = items + [r for r in alternate if isinstance(r, dict) and "passed" in r]
        assigned = record["assigned_ids"]
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in replies:
                raise ValueError("复验引用了未知或已关闭的编号")
            replies[item["id"]].append((record, item, item["id"] in assigned))

    for d in previous:
        key, ticket = d["file"], d["id"]
        if ticket in reported:
            continue
        if not d.get("fix_agent_id") or d.get("reported_sha256") == hashes[key]:
            _open(d, "未检测到该文件的有效返修")
            reported.add(ticket)
            continue
        if len(replies[ticket]) != 1:
            _open(d, "缺少复验回复" if not replies[ticket] else "同一编号收到多条回复，需重新复验")
            continue
        record, item, assigned = replies[ticket][0]
        if not assigned or record["role"] != d["seat"] or record["actor_id"] == d["fix_agent_id"]:
            _open(d, "复验身份或批次不匹配")
            continue
        d["verify_agent_id"] = record["actor_id"]
        if item.get("passed") is False:
            reason = item.get("reason")
            _open(d, text(reason, 500) if reason else "原审查席未通过")
            d["reported_sha256"] = hashes[key]
            reported.add(ticket)
            continue
        try:
            reason, snippet = text(item.get("reason"), 500), _proof_snippet(
                item.get("evidence"), state["sources"][key])
        except ValueError:
            _open(d, "复验缺少说明或代码证据")
            continue
        if item.get("passed") is not True or snippet not in state["sources"][key]:
            _open(d, "未明确通过或证据无法在对应文件中定位")
            continue
        d.update(status="closed", verification=reason, evidence=snippet, verified_sha256=hashes[key])
        engine._append(state, "objection.resolved", f"{ticket} 已核销", {
            "objection_id": ticket, "decision": "verified", "defect_id": ticket, "node_id": "review",
            "fix_agent_id": d["fix_agent_id"], "verify_agent_id": d["verify_agent_id"],
            "evidence": snippet, "verified_sha256": hashes[key], "requirement_id": d.get("requirement_id"),
        })


def _review_batches(state, jobs, previous, *, allow_findings):
    """Run verification in bounded batches, or one full-source audit with no previous batch."""
    if allow_findings and previous:
        raise ValueError("正在复验旧缺陷时不能再次全量登记新问题")
    queues = {seat: [] for seat in REVIEW_SEATS}
    for d in previous:
        queues[d["seat"]].append({k: d.get(k) for k in
                                  ("id", "key", "requirement_id", "file", "title", "verification")})
    known = [dict(id=d["id"], key=_defect_key(d), file=d["file"],
                  requirement_id=d.get("requirement_id"), title=d["title"][:240])
             for d in state["defects"]]
    reports = []
    for offset in range(0, max(1, max(map(len, queues.values()))), RECHECK_BATCH):
        requests = []
        for seat, label in REVIEW_SEATS.items():
            queue = queues[seat]
            assigned = queue[offset:offset + RECHECK_BATCH]
            if not assigned and (offset or not allow_findings):
                continue
            batch = offset // RECHECK_BATCH + 1
            count = max(1, (len(queue) + RECHECK_BATCH - 1) // RECHECK_BATCH)
            task = label if count == 1 else f"{label} · {batch}/{count}"
            if assigned:
                scope = ("本批只复验旧问题，findings 必须返回 []。复验时看到的新现象留到全部旧问题"
                         "核销后的独立全量审查，不要加入本轮。")
                prompt = (f"审查{label}。只静态读代码，不声称执行过。先按输入 previous 逐条复验，"
                          f"本批共 {len(assigned)} 条。previous 是输入字段，禁止原样返回。"
                          '每个编号在 rechecks 中恰好出现一次，不可跨批补答。'
                          '格式 {"id":"D1","passed":true,"reason":"简短说明","evidence":"本文件原样连续摘录6至300字符"}。'
                          "未解决时 passed 为 false。只返回 summary、rechecks、findings。" + scope)
            else:
                prompt = (f"全量审查{label}。只静态读代码，不声称执行过。当前没有待复验事项，只返回 "
                          "summary、rechecks=[]、findings。只报告当前源码中真实、阻碍使用且定位明确的问题，"
                          "最多 8 项。不得把已列在 known 且已有有效核销证据的问题改写成新问题；"
                          "若当前源码仍重现同一根因，沿用该记录的 key 与原问题摘要，避免重复编号。"
                          "file 必须写给负责实际修改的主文件：缺少标记、ID 或无障碍属性时写 markup，"
                          "即使消费这些节点的是脚本；样式问题写 style；只有行为实现本身有错才写 logic。"
                          '每项格式 {"key":"稳定的英文小写根因标识，2至12段，以点分隔",'
                          '"file":"markup或style或logic","requirement_id":"R1",'
                          '"issue":"具体问题与修复条件"}。没有问题时 findings 返回 []。')
            requests.append((seat, task, prompt, {
                "previous": assigned, "known": known, "batch": batch, "batches": count,
                "mode": "verify" if assigned else "audit",
            }))
        if not requests:
            continue
        rows = jobs(requests, {"sources": state["sources"], "cases": state["cases"]}, review=True, records=True)
        for row, (seat, _, _, assignment) in zip(rows, requests, strict=True):
            if row["role"] != seat:
                raise ValueError("复验角色与分派不一致")
            reports.append(dict(row, batch=assignment["batch"], batches=assignment["batches"],
                                assigned_ids=[r["id"] for r in assignment["previous"]]))
    return reports


def review(engine, state, jobs, write_sources, artifact, finish):
    defects = state["defects"]
    state.pop("review_hash", None)
    state["review"] = dict(verdict="blocked", summary="待完成逐项复验")
    audits, verify_rounds = 0, 0
    # A review can contain at most three independent full-source audits and two
    # verification rounds per attempt. Recheck calls never add tickets to the frozen set.
    for turn in range(12):
        hashes = _file_hashes(state)
        previous = []
        for d in defects:
            if d["status"] == "closed" and not _proof_current(d, state, hashes):
                _open(d, "文件版本变化或缺少核销凭据，需重新复验")
            if d["status"] == "open":
                previous.append(d)

        if previous:
            verify_rounds += 1
            reports = _review_batches(state, jobs, previous, allow_findings=False)
            artifact(f"review-{node_attempt(state)}-{turn}.json", "按编号复验",
                     [dict(r["output"], seat=r["role"], batch=r["batch"], batches=r["batches"],
                           assigned_ids=r["assigned_ids"]) for r in reports], "review")
            reported = set()
            _verify_previous(engine, state, reports, previous, reported, hashes)
            pending = [d for d in defects if not _proof_current(d, state, hashes)]
            if not pending:
                continue
            tickets = "、".join(d["id"] for d in pending)
            state["review"]["summary"] = f"{len(pending)} 条待核销（{tickets}）"
            if verify_rounds >= MAX_VERIFY_ROUNDS:
                raise WhiteboxError(
                    f"{MAX_VERIFY_ROUNDS} 轮复验后仍待核销（{tickets}），已停止发布；"
                    "保留当前源码与缺陷证据，可重试复验", 409, "review_blocked")
            # Only an explicit failed recheck or a missing effective repair changes files.
            repairs = [d for d in pending if d["id"] in reported]
            if repairs:
                updated, _checks = repair(state, jobs, repairs)
                write_sources(updated)
            continue

        if audits >= MAX_REVIEW_AUDITS:
            raise WhiteboxError(
                f"{MAX_REVIEW_AUDITS} 轮全量审查后仍持续出现新问题，已停止发布并保留台账",
                409, "review_blocked")
        audits += 1
        reports = _review_batches(state, jobs, [], allow_findings=True)
        artifact(f"review-{node_attempt(state)}-{turn}.json", f"三席全量审查 {audits}/{MAX_REVIEW_AUDITS}",
                 [dict(r["output"], seat=r["role"], batch=r["batch"], batches=r["batches"],
                       assigned_ids=r["assigned_ids"]) for r in reports], "review")
        _collect_findings(engine, state, reports, hashes)
        pending = [d for d in defects if not _proof_current(d, state, hashes)]
        if not pending:
            checks = [check_dom(state["spec"], state["sources"]), check_logic(state["sources"])]
            _record_static(engine, state, "review", checks)
            state["review"] = dict(
                verdict="pass", summary=f"三席全量审查通过，逐条核销 {len(defects)} 项，静态回归通过",
                regression=checks)
            state["review_hash"] = sha256(content.dump(state["sources"]).encode()).hexdigest()
            finish(state["review"]["summary"])
            return
        tickets = "、".join(d["id"] for d in pending)
        state["review"]["summary"] = f"全量审查发现 {len(pending)} 条待返修（{tickets}）"
        updated, _checks = repair(state, jobs, pending)
        write_sources(updated)


def node_attempt(state):
    return next(n["attempt"] for n in state["nodes"] if n["id"] == "review")


def release(engine, state, artifact, finish):
    if state.get("review_hash") != sha256(content.dump(state["sources"]).encode()).hexdigest():
        raise ValueError("当前源码未通过审查")
    hashes = _file_hashes(state)
    if state.get("review", {}).get("verdict") != "pass" or any(
            not _proof_current(d, state, hashes) for d in state["defects"]):
        raise WhiteboxError("仍有未核销缺陷或凭据与当前版本不符，无法发布", 409, "review_blocked")
    workspace = engine._workspace(state)
    latest = {a["path"]: a for a in state["artifacts"]}
    for name, expected in sources(state).items():
        relative = "solution/" + name
        actual = (workspace/relative).read_bytes()
        if not latest[relative].get("byte_exact"):
            actual = actual.replace(b"\r\n", b"\n")
        if actual != expected.encode("utf8"):
            raise ValueError("源码与审查版本不一致：" + name)
    events = [e["seq"] for e in engine.store.events(state["id"]) if e["type"]=="node.completed"]
    current = [c for n in state["nodes"] for c in n["checks"]]
    # 旧版本已完成审查的项目在打包前补验并记录。
    if not any(c["node"] == "review" and c["key"].startswith("dom_") for c in current):
        _record_static(engine, state, "release", [check_dom(state["spec"], state["sources"]),
                                                  check_logic(state["sources"])])
        current = [c for n in state["nodes"] for c in n["checks"]]
    proof = {r["id"]: [c["id"] for c in current if c["key"] == "dom_" + r["id"] and c["passed"]]
             for r in state["spec"]["requirements"]}
    if not all(proof.values()):
        raise ValueError("部分需求的页面入口缺少验收记录")
    rows = [dict(id=r["id"], title=r["title"], acceptance=r["acceptance"],
                 defect_ids=[d["id"] for d in state["defects"] if d.get("requirement_id") == r["id"]],
                 tasks=list(FILES), tests=["DOM #"+r["element"]],
                 checks=proof[r["id"]], artifacts=[a["id"] for a in latest.values()
                    if a["filename"] in {"spec.json", "static.json", "index.html", "defects.json"}],
                 events=events, browser_verified=False,
                 verified=True) for r in state["spec"]["requirements"]]
    matrix = dict(requirements=rows, scope="静态检查与模型审阅，浏览器行为需手动验收",
                  summary=dict(requirements=len(rows), verified=len(rows), browser_verified=0,
                               tasks=3, checks=len(current)))
    artifact("traceability.json", "静态检查追溯", matrix)
    engine._write_file(state, "release", "doc", "solution/README.md", "使用与验收",
                       "解压后打开 index.html。源码由模型生成，请先审阅。以下步骤等待手动验收。\n\n"
                       + "\n".join("- "+case for group in state["cases"] for case in group))
    allowed = {a["path"] for a in state["artifacts"]}
    for folder in ("solution", "artifacts"):
        if any(p.is_symlink() or (p.is_file() and p.relative_to(workspace).as_posix() not in allowed)
               for p in (workspace/folder).rglob("*")):
            raise ValueError("工作区存在未登记文件")
    package = handlers._build_package(engine, state)
    with zipfile.ZipFile(workspace/package["path"]) as archive:
        if archive.testzip() or set(archive.namelist()) != allowed | {"MANIFEST.sha256"}:
            raise ValueError("ZIP 清单不一致")
        for line in package["manifest"].splitlines():
            digest, path = line.split("  ", 1)
            if sha256(archive.read(path)).hexdigest() != digest:
                raise ValueError("ZIP 文件摘要不匹配")
    package["verified"] = True
    matrix["summary"]["package_verified"] = True
    state.update(package=package, traceability=matrix)
    finish("已核对 ZIP 清单与每个文件的 SHA-256，浏览器交互需手动验收")

