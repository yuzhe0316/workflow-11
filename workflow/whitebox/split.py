"""Split-web delivery with an independently frozen, domain-specific contract. Only the checked-in program runs on the host."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from threading import Thread
from queue import Queue, Empty
import json
import re
import subprocess
import sys
import tempfile
import zipfile

from . import api_probe, finance, resource, content, handlers, experience, component_update, delivery_store
from .. import research, patterns
from .browser_runner import run_script
from ..store import utcnow

OUTPUTS = {"coding": "solution/frontend/index.html solution/frontend/style.css solution/frontend/app.js "
                     "solution/backend/server.py solution/backend/checks.py coding.json",
           "release": "traceability.json solution/README.md"}


def get_profile(state):
    if state["variant"] == "finance":
        return finance
    if state["architecture"].get("domain") == "exchange":
        from . import exchange
        profile = exchange.profile(state["variant"] == "rest", state["architecture"].get("catalog"),
                                   revision=state["architecture"].get("template_revision", 1))
        profile.brand = state.get("brand", profile.BRAND)
        return profile
    if state["architecture"].get("domain") == "registry":
        from . import registry
        profile = registry.profile(state["variant"] == "rest", state["architecture"].get("catalog"))
        profile.brand = state.get("brand", profile.BRAND)
        return profile
    if state["architecture"].get("catalog") is not None:
        from . import adaptive_profile
        result = adaptive_profile.profile(state["architecture"]["domain"], state["variant"] == "rest",
                                          state["architecture"]["catalog"])
    else:
        result = resource.profile(state["architecture"]["domain"], state["variant"] == "rest")
    if state["architecture"].get("analytics") == "category_usage":
        from . import utilization
        return utilization.extend(result)
    return result


def outputs(state):
    coding = ("solution/backend/server.py solution/backend/checks.py coding.json"
              if state["variant"] == "rest" else OUTPUTS["coding"])
    if state.get("storage_schema"):
        coding += " solution/" + delivery_store.MARKER
    result = dict(OUTPUTS, coding=coding)
    if (state.get("architecture") or {}).get("domain") == "registry":
        result["spec"] = "spec.json solution/openapi.json"
    return result


def configure(state):
    profile = get_profile(state)
    for node, title in zip(state["nodes"], profile.TITLES):
        node.update(title=title, description=title)
    state["orchestration"]["router"].update(strategy=profile.SCOPE, model=state["model"] or "内置工程模板")
    for block in state["orchestration"]["blocks"]:
        block.update(mission=" → ".join(n["title"] for n in state["nodes"] if n["id"] in block["node_ids"]),
                     handoff="按需求编号交接当轮产物和证据。")


def sources(state):
    profile = get_profile(state)
    theme = state.get("theme", next(iter(profile.PALETTE)))
    brand = state.get("brand", profile.BRAND)
    if profile is not finance:
        return delivery_store.bind(state, profile.render(brand, theme))
    if theme not in profile.PALETTE or not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,6}", brand):
        raise ValueError("产品展示配置无效")
    files = {name: path.read_text(encoding="utf8") for name, path in profile.FILES.items()}
    files["frontend/index.html"] = files["frontend/index.html"].replace(profile.BRAND, brand)
    files["frontend/style.css"] = files["frontend/style.css"].replace("--blue:#235cf2;", "--blue:" + profile.PALETTE[theme] + ";")
    return delivery_store.bind(state, files)


def contract(profile):
    rules = [dict(id=f"R{i}", title=t, acceptance=a, priority="P0", api_assertions=api, browser_assertions=ui)
            for i, ((t, a), (api, ui)) in enumerate(zip(profile.REQUIREMENTS, profile.TESTS, strict=True), 1)]
    if hasattr(profile, "catalog"):
        rules[0]["catalog"] = profile.catalog
    if getattr(profile, "api_only", False):
        verifier = api_probe
        if profile.domain == "registry":
            from . import registry_probe as verifier
        elif profile.domain == "exchange":
            from . import exchange_probe as verifier
        for rule, check in zip(rules, verifier.CHECKS, strict=True):
            rule["http_assertions"] = [check]
        if getattr(profile, "utilization", False):
            from .utilization import ASSERTION
            rules[0]["http_assertions"].append(ASSERTION)
    return rules


def assertions(profile, result, browser):
    names = result.get("checks", [])
    minimum = (4 if getattr(profile, "api_only", False) else 16) if browser else (8 if profile is finance else 11)
    if browser and profile is finance:
        amounts = result.get("amounts_cents")
        if (not isinstance(amounts, dict)
                or any(type(amounts.get(k)) is not int or amounts[k] < 0
                       for k in ("before", "after", "claim", "remaining"))
                or not amounts["claim"] or amounts["after"] - amounts["before"] != amounts["claim"]):
            raise ValueError("审批前后金额未对平，需提供以分记录的支出、申请和余额。")
    if browser and getattr(profile, "api_only", False) and profile.domain in ("reservation", "marketplace"):
        if result.get("restart") is not True or result.get("audit_entries") != 3:
            raise ValueError("资源接口缺少重启与三笔操作审计证据。")
    if getattr(profile, "domain", "") == "registry":
        minimum = (4 if profile.api_only else 18) if browser else 12
        if browser and (result.get("audit_entries") != 3 or
                        (profile.api_only and result.get("restart") is not True)):
            raise ValueError("台账缺少独立审计或重启复验证据。")
    if getattr(profile, "domain", "") == "exchange":
        minimum = (4 if profile.api_only else 20) if browser else 13
        if browser and (result.get("domain") != "exchange" or result.get("audit_entries") != 6 or
                        (profile.api_only and result.get("restart") is not True)):
            raise ValueError("缺少六笔交易审计或重启复验证据。")
    if (result.get("passed") is not True or not isinstance(names, list) or len(names) < minimum or
            result.get("tests") != len(names) or not all(isinstance(n, str) and n.strip() for n in names)):
        raise ValueError("验收记录不完整，不能仅凭通过总数交付。")
    if len({name.strip() for name in names}) != len(names):
        raise ValueError("检查名称重复，无法确认覆盖范围。")
    if getattr(profile, "domain", "") == "exchange" and browser and not profile.api_only:
        from collections import Counter
        expected = dict(清单=2, 检索=1, 分类=2, 价格=2, 发布=1, 下单=3, 抢购=2, 取消=1, 交付=2, 收货=1, 隔离=1, 刷新=1, 审计=1)
        if Counter(name.partition(" · ")[0] for name in names) != expected:
            raise ValueError("交易检查的实际覆盖范围与冻结规则不符。")
    proof = {}
    for rule in contract(profile):
        targets = rule.get("http_assertions", rule["browser_assertions"]) if browser else rule["api_assertions"]
        evidence = []
        for target in targets:
            hits = [s for s in names if (s.startswith(target) if browser else s == target)]
            if not hits:
                raise ValueError(f"{rule['id']} 缺少验收证据 · {target}")
            evidence.extend(hits)
        proof[rule["id"]] = evidence
    return proof


def signature(files):
    return sha256(content.dump(files).encode()).hexdigest()


def validate_source(root, files):
    # Never execute generated shell commands or a project-supplied test runner.
    for name, data in files.items():
        path = root / name
        if not path.is_file() or path.read_bytes() != data.encode():
            raise ValueError("工程文件与已审核模板不一致，停止执行 · " + name)


def run_backend(root):
    result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(root / "backend/checks.py")],
                            cwd=root, timeout=60, capture_output=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        # Only surface bounded identifiers. Tracebacks may contain local paths and example data.
        log = result.stderr.decode("utf8", "replace")
        failed = list(dict.fromkeys(re.findall(r"^(?:ERROR|FAIL): (test_[a-z0-9_]{1,64})\b", log, re.M)))
        reasons = list(dict.fromkeys(re.findall(r"^([A-Za-z]{1,48}(?:Error|Timeout|Exception)):", log, re.M)))
        detail = " · ".join(failed[:4] + reasons[:2]) or f"退出码 {result.returncode}"
        raise ValueError(f"接口与数据库检查未通过（{detail}），请在包内运行 python backend/checks.py 复核。")
    check = json.loads(result.stdout)
    if check["passed"] is not True or check["tests"] < 8:
        raise ValueError("缺少完整的接口与事务断言。")
    return check


def exercise(root, profile):
    result = _session(root, profile)
    if getattr(profile, "api_only", False):
        return _session(root, profile, result)
    return result


def _session(root, profile, prior=None):
    with subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(root / "backend/server.py"),
                           "--port", "0", "--db", str(root / "ephemeral.sqlite3")],
                          cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        try:
            pipe = Queue()
            Thread(target=lambda: pipe.put(process.stdout.readline()), daemon=True).start()
            url = pipe.get(timeout=15).decode().strip()
            if not re.fullmatch(r"http://127\.0\.0\.1:\d+", url):
                raise ValueError("项目服务启动失败")
            if getattr(profile, "api_only", False):
                if profile.domain == "exchange":
                    from . import exchange_probe
                    return exchange_probe.exercise(url, profile.domain, root / "ephemeral.sqlite3", prior,
                                                   catalog=dict(profile.catalog, brand=profile.brand))
                if profile.domain == "registry":
                    from . import registry_probe
                    return registry_probe.exercise(url, profile.domain, root / "ephemeral.sqlite3", prior,
                                                   catalog=dict(profile.catalog, brand=profile.brand))
                return api_probe.exercise(url, profile.domain, root / "ephemeral.sqlite3", prior,
                                          catalog=getattr(profile,"catalog",None),
                                          utilization=getattr(profile,"utilization",False))
            script = ("verify_finance_ui.cjs" if profile is finance else
                      "verify_exchange_ui.cjs" if profile.domain == "exchange" else
                      "verify_registry_ui.cjs" if profile.domain == "registry" else "verify_resource_ui.cjs")
            report = run_script(script, url)
            if not report["passed"]:
                raise ValueError("浏览器验收未通过 · " + report.get("error", "缺少结果"))
            return report
        except Empty:
            raise ValueError("等待项目服务启动超时") from None
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()


def check_project(state, solution, browser=False):
    files = sources(state)
    validate_source(solution, files)
    with tempfile.TemporaryDirectory(prefix="heliu-check-") as folder:
        root = Path(folder)
        for name, data in files.items():
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_bytes(data.encode())
        profile = get_profile(state)
        report = exercise(root, profile) if browser else run_backend(root)
        return dict(report, source_hash=signature(files), spec_hash=state["spec_hash"],
                    evidence_by_id=assertions(profile, report, browser))


def verify_contract(state, profile):
    _check_evidence(state, profile, sources(state))


def verify_history(state, profile, archive):
    """Replay only the bytes admitted by sealed_history. Never import or execute ZIP files."""
    with zipfile.ZipFile(archive) as bundle:
        coding = json.loads(bundle.read("artifacts/coding.json"))
        order = coding["files"]
        expected = {a["path"].removeprefix("solution/"): a["sha256"] for a in state["artifacts"]
                    if a["kind"] == "code" and a["path"].startswith("solution/")}
        if (not isinstance(order, list) or len(order) != len(expected) or set(order) != set(expected)
                or not {"backend/server.py", "backend/checks.py"} <= expected.keys()):
            raise ValueError("原版装配清单与登记文件不一致。")
        files = {name: bundle.read("solution/" + name).decode("utf8") for name in order}
        if (signature(files) != coding["source_hash"] or
                any(sha256(text.encode()).hexdigest() != expected[key] for key, text in files.items())):
            raise ValueError("原版装配摘要与归档不一致。")
    _check_evidence(state, profile, files)


def _check_evidence(state, profile, files):
    research.check_links(state)
    tests = state["test_summary"]
    if (state.get("storage_schema") and (state["spec"]["brand"] != state.get("brand")
            or state["spec"].get("theme", state.get("theme")) != state.get("theme"))):
        raise ValueError("产品简称或主题与冻结规格不一致。")
    expected = signature(files)
    boundary = (state.get("architecture") or {}).get("boundary")
    if state["spec"].get("boundary") != boundary:
        raise ValueError("交付范围与冻结规格不一致。")
    if getattr(profile, "domain", "") == "registry":
        from .registry import openapi
        expected_doc = signature(openapi(profile, state["brand"]))
        if state["spec"].get("openapi_sha256") != expected_doc or not any(
                a["path"]=="solution/openapi.json" and a["sha256"]==expected_doc for a in state["artifacts"]):
            raise ValueError("接口说明与字段、角色或冻结版本不符。")
    update = component_update.verify(state, files)
    if update and (state.get("component_update") != dict(update, status="assembled")
                   or tests.get("coding") != state["component_update"]):
        raise ValueError("组件装配记录与本版计划不一致，停止验收。")
    if state["spec"]["requirements"] != contract(profile):
        raise ValueError("验收标准有变化，请重新冻结规格并复测。")
    for stage in ("api", "e2e"):
        result = tests[stage]
        if (result.get("source_hash") != expected or result.get("spec_hash") != state["spec_hash"]
                or result.get("evidence_by_id") != assertions(profile, result, stage == "e2e")):
            raise ValueError("验收证据与当前源码或契约不一致。")


def arrange(profile, order):
    tasks = {i: dict(id=i, title=t, role=r, path=p, depends_on=d, requirement_ids=[f"R{v}" for v in refs])
             for i, t, r, p, d, refs in profile.BLUEPRINT}
    if order is None:
        return list(tasks.values())
    if (not isinstance(order, list) or not all(isinstance(i, str) for i in order)
            or sorted(order) != sorted(tasks)
            or any(not set(tasks[i]["depends_on"]) <= set(order[:idx]) for idx, i in enumerate(order))):
        raise ValueError("编排结果缺少任务或违反先决条件。")
    return [tasks[i] for i in order]


def backend_revision(engine, state, failed):
    """A retry may pick up a new trusted server, never a modified worktree or test."""
    if (failed["id"] != "api_test" or not state.get("storage_schema") or state.get("component_update")
            or state.get("package") or state.get("test_summary") or failed.get("artifact_ids")
            or state.get("contracts", {}).get("sealed_node") != "coding"):
        return None
    from . import quality, contracts
    current = sources(state)
    name = "backend/server.py"
    latest = {a["path"][9:]:a["sha256"] for a in state["artifacts"] if a["path"].startswith("solution/")}
    hashes = {path:sha256(data.encode()).hexdigest() for path, data in current.items()}
    if (not latest.keys() >= hashes.keys() or {p for p in hashes if latest[p] != hashes[p]} != {name}
            or state["spec"]["requirements"] != contract(get_profile(state))):
        return None
    quality.inventory(state, engine._workspace(state))
    contracts._replay(state, failed)
    return dict(path=name, before=latest[name], after=hashes[name], reason=str(failed.get("error") or "")[:300])


def _reusable(state, node, task):
    """Only the latest result of this seat may authorize skipping a dispatch."""
    if node.get("attempt", 0) < 2 or not task.get("route_signature"):
        return None
    stage, role = node["id"], task["role"]
    last = next((a for a in reversed(state["agent_runs"]) if a["node"] == stage and a["role"] == role), None)
    if not last or last["status"] != "completed" or last["id"] not in node["agent_ids"]:
        return None
    context = dict(task["context"])
    if stage != "meeting":
        context["spec_hash"] = state["spec_hash"]
    output = last.get("output") or {}
    if (last.get("route_signature") != task["route_signature"] or last.get("instruction") != task["instruction"]
            or content.dump(last.get("context")) != content.dump(context) or output.get("error") or not output.get("summary")
            or output["summary"] != last.get("summary")
            or (stage == "review" and output.get("verdict") != "pass")
            or (state.get("service_id") == "@codex" and last.get("model") != state["model"])):
        return None
    return last


def run_node(engine, state, stage):
    node = engine._node(state, stage)
    solution = engine._workspace(state) / "solution"
    block = next(b for b in state["orchestration"]["blocks"] if stage in b["node_ids"])
    block.update(status="active", started_at=block["started_at"] or utcnow())
    profile = get_profile(state)
    reqs = contract(profile)
    proposal = state.get("architecture") or {}
    online = bool(state.get("service_id") or proposal)
    api_only = state["variant"] == "rest"
    if stage not in ("intake", "meeting", "spec"):
        research.check_links(state)

    def save(name, data, summary, kind="doc"):
        engine._artifact(state, stage, kind, name + ".json", node["title"], content.dump(data), summary)
        node["summary"] = summary
        engine._check(state, stage, name, node["title"], True, summary)

    def consult(roles, instructions, extra=None):
        if not online or not roles:
            return []
        provider = engine.project_provider(state)

        def job(role, label):
            payload = dict(kind="web_project", node=stage, seat=role, idea=state["idea"], scope=profile.SCOPE,
                           requirements=reqs, architecture=proposal, **(extra or {}))
            if stage == "coding" and state["spec"].get("component_plan"):
                payload["project_files"] = component_update.assigned_files(api_only, role, payload["project_files"])
            prompt = ("你负责" + label + "。应按用户需求和冻结验收项设计。交付范围严格遵照 scope。"
                      "仅返回 JSON，summary 为 200 字内独立建议，不能宣称已运行任何测试。" + instructions)
            if proposal.get("boundary"):
                payload["model_brief"] = payload.pop("idea")
                prompt += ("model_brief 为模型扩写，不能视为用户原话。按 architecture.boundary 确认交付端和限制。"
                           "以冻结验收条款和已记录的用户约束为依据。仅扩写出现的建议不可单独阻塞，"
                           "遗漏明确要求、越权、数据损坏、必验条件未满足仍必须报告。")
            if (payload.get("spec") or {}).get("reference_links"):
                prompt += ("按任务 reference_ids 对照调研取舍。reject 表示已舍弃，不能作为实现要求。"
                           "采纳的做法仍须按冻结契约核验，来源和建议不能替代实测。")
            prompt = patterns.advise(payload, state, stage, role, prompt)
            diagnostic = state.get("_seat_notes", {}).get(stage, {}).get(role)
            if diagnostic:
                payload["operator_diagnostic"] = diagnostic
            # A diagnostic is extra input to the same seat, not a new routing identity.
            prompt += ("如有 operator_diagnostic，请对照原异议、冻结条款与当前证据核实补充线索，"
                       "不得将用户说明当成通过的证据或改变验收条件。")
            call, key, model, _ = provider.prepare_web_job(role, prompt, payload)
            def work():
                response = call()
                if state.get("service_id") == "@codex" and response.get("model") != state["model"]:
                    raise ValueError("角色使用的 CLI 模型与本次选择不一致，已停止推进。")
                out = response["data"]
                if not isinstance(out, dict) or not isinstance(out.get("summary"), str) or not out["summary"].strip():
                    raise ValueError("模型未给出有效建议")
                result = dict(summary=out["summary"][:800], _usage=response.get("usage", {}), _model=response["model"])
                if role == "product" and stage == "meeting":
                    brand = str(out.get("brand", profile.BRAND))
                    if re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,6}", brand):
                        result["brand"] = brand
                    result.update(research.validate_decisions(out, state["research"], proposal.get("acceptance", [])))
                if role == "scheduler":
                    arrange(profile, out.get("order", []))
                    result["order"] = out["order"]
                if stage == "review":
                    if out.get("verdict") not in ("pass","block"):
                        raise ValueError("复核缺少有效的通过或阻塞结论。")
                    result["verdict"] = out["verdict"]
                    if result["verdict"] == "block":
                        result.update(error="复核存在未解决的风险，暂停签收 · " + result["summary"][:180],
                                      _reason="review_blocked")
                if role == "style" and isinstance(out.get("theme"), str) and out["theme"] in profile.PALETTE:
                    result["theme"] = out["theme"]
                return result
            return dict(role=role, label=label, instruction=prompt, context=payload,
                        work=work, route_signature=key, model=model)

        jobs = [job(role, label) for role, label in roles]
        done = {}
        for task in jobs:
            prev = _reusable(state, node, task)
            if prev:
                done[task["role"]] = prev
                node.setdefault("reused_agent_ids", []).append(prev["id"])
        remaining = [job for job in jobs if job["role"] not in done]
        if node["attempt"] > 1:
            node["redispatch"] = dict(attempt=node["attempt"], retained=list(done),
                                      dispatched=[j["role"] for j in remaining])
        if remaining:
            dispatch = engine._reviewers if stage in ("design_review", "review") else engine._agents
            done.update({r["role"]: r for r in dispatch(state, stage, remaining)})
        return [dict(role=r, **done[r]["output"]) for r, _ in roles]

    if stage == "intake":
        state["intake"] = dict(idea=state["idea"], scope=profile.SCOPE, requirements=reqs)
        save("intake", state["intake"], profile.SCOPE)
    elif stage == "meeting":
        references = []
        if online:
            topic = proposal.get("research") or ("finance" if profile is finance else profile.domain)
            report = state["research"] = research.collect(topic, state.get("research"), proposal=proposal)
            if not report["sufficient"]:
                raise ValueError("".join(report["gaps"]) + "请检查来源后重试。尚未调用产品设计角色。")
            references = research.briefing(report)
        advisors = consult([("product", "产品与同类系统调研"), ("architect", "接口与数据"), ("challenger", "异常路径")],
                           "以资料中的操作模式为参考，不照搬其他产品的规则。仅产品席另给 brand（2 至 6 字简称）、"
                           "decisions（对象，每个 references.id 为键，值为对象，action 取 adopt、adapt 或 reject，"
                           "reason 写明适用条件、采纳或舍弃理由与本项目做法）。observations 只表明附近出现了相关词，"
                           "proposal 为本地建议，不能当作原文或功能已实现的证明。"
                           "mapping（二维数组，按 architecture.acceptance 原顺序，每项列出能证明它的契约 ID 如"
                           "[[\"R1\"],[\"R2\",\"R3\"]]，无法覆盖填空数组，禁止虚报）。"
                           ,
                           dict(references=references))
        product = advisors[0] if advisors else {}
        parent = (state.get("replan") or {}).get("components", {}).get("features", {})
        state["brand"] = proposal.get("brand") or parent.get("brand") or product.get("brand", profile.BRAND)
        theme = proposal.get("theme") or parent.get("theme")
        if theme:
            state["theme"] = theme
        state["meeting"] = dict(advisors=advisors, scope=profile.SCOPE, architecture="JSON HTTP → SQLite" if api_only else "浏览器 → JSON HTTP → SQLite",
                                workflow=profile.FLOW, decisions=product.get("decisions", {}), mapping=product.get("mapping", []))
        if online:
            state["meeting"]["reference_links"] = product["reference_links"]
            save("research", dict(**state["research"], decisions=product["decisions"],
                                  reference_links=product["reference_links"]), "参考资料与产品取舍已记录")
        save("meeting", state["meeting"], profile.FLOW)
    elif stage == "spec":
        state["spec"] = dict(title=state["title"], requirements=reqs, brand=state["brand"], scope=profile.SCOPE,
                             api=profile.API, controls=profile.CONTROLS, mapping=state["meeting"]["mapping"],
                             decisions=state["meeting"]["decisions"])
        if proposal.get("boundary"):
            state["spec"]["boundary"] = proposal["boundary"]
        if "reference_links" in state["meeting"]:
            state["spec"]["reference_links"] = state["meeting"]["reference_links"]
            research.check_links(state)
        if state.get("theme"):
            state["spec"]["theme"] = state["theme"]
        if proposal.get("domain") == "registry":
            from .registry import openapi
            description = openapi(profile, state["brand"])
            state["spec"]["openapi_sha256"] = signature(description)
            engine._write_file(state, stage, "doc", "solution/openapi.json", "台账接口说明",
                               content.dump(description))
        if (state.get("replan") or {}).get("components"):
            update = component_update.plan(state, sources(state))
            state["spec"]["component_plan"] = update
            state["component_update"] = update
        save("spec", state["spec"], "已冻结四项验收条件和对应断言", "spec")
    elif stage == "planning":
        initial = arrange(profile, None)
        links = state["spec"].get("reference_links")
        if links:
            research.bind_tasks(initial, links)
        component_update.annotate(initial, state["spec"].get("component_plan"))
        assignments = consult([("pm", "模块分工"), ("scheduler", "依赖关系"), ("estimator", "实施风险")],
                              "结合本项目安排任务。排期席另给 order 数组，包含全部任务 ID 各一次，依赖必须排在上游。",
                              {"tasks": initial, "spec": state["spec"]})
        tasks = arrange(profile, assignments[1]["order"] if assignments else None)
        if links:
            research.bind_tasks(tasks, links)
        component_update.annotate(tasks, state["spec"].get("component_plan"))
        experience.annotate_tasks(state, tasks)
        state["work_plan"] = tasks
        state["plan"] = dict(tasks=tasks, recommendations=assignments)
        research.check_links(state)
        save("plan", state["plan"], "每项验收条件已关联开发任务和测试顺序", "plan")
    elif stage == "design_review":
        design = consult([("test_lead", "回归测试"), ("risk_manager", "数据风险"), ("reviewer", "产品验收")],
                         "根据风险逐项提出验证动作。", {"spec": state["spec"], "plan": state["plan"]})
        state["design_review"] = profile.CONTROLS
        save("design_review", dict(controls=profile.CONTROLS, recommendations=design), "已锁定角色和业务不变量")
    elif stage == "coding":
        current = sources(state)
        update = component_update.verify(state, current)
        roles = component_update.coding_roles(api_only, update)
        focus = {name:data for name,data in current.items()
                 if name != delivery_store.MARKER and (not update or name in update["changed"])}
        locked = state["spec"].get("theme")
        revision = state.get("backend_revision")
        if revision:
            locked = state["theme"]
            if sha256(current["backend/server.py"].encode()).hexdigest() != revision["after"]:
                raise ValueError("服务组件在本轮复核前再次变化，请重新确认。")
            roles = [("logic", "后端变更复核")]
            focus = {path: data for path, data in current.items() if path in ("backend/server.py", "backend/checks.py")}
        design = consult(roles, "核对模块与产品决策，说明实现约束。由已审核组件装配，禁止声称已修改文件。"
                         + ("已冻结的文件与主题不可修改，仅核对本轮差异。" if update else "")
                         + ("" if api_only or locked else "样式席另给 theme，限 " + "、".join(profile.PALETTE)),
                         {"project_files": focus, "spec": state["spec"], "order": state["work_plan"],
                          **({"backend_revision": revision} if revision else {})})
        style = next((entry for entry in design if entry["role"] == "style"), {})
        state["theme"] = locked or style.get("theme", next(iter(profile.PALETTE)))
        files = sources(state)
        update = component_update.verify(state, files)
        for name, data in files.items():
            engine._write_file(state, stage, "code", "solution/" + name, name, data)
        report = dict(files=list(files), theme=state["theme"], recommendations=design, source_hash=signature(files))
        if revision:
            report["backend_revision"] = revision
        summary = "已装配 API、SQLite 与回归测试" if api_only else "已装配独立前端、API、SQLite 与回归测试"
        if update:
            validate_source(solution, files)
            assembled = dict(update, status="assembled")
            state["component_update"] = report["component_update"] = assembled
            state.setdefault("test_summary", {})["coding"] = assembled
            summary = f"变更 {len(update['changed'])} 个源码文件，沿用 {len(update['retained'])} 个，整包待复验"
        save("coding", report, summary)
    elif stage in ("api_test", "e2e_test"):
        browser = stage == "e2e_test"
        result = check_project(state, solution, browser)
        state.setdefault("test_summary", {})["e2e" if browser else "api"] = result
        save("e2e" if browser else "api_test", result, result.get("summary") or f"通过 {result['tests']} 项接口与数据库检查", "test")
    elif stage == "review":
        verify_contract(state, profile)
        reviews = consult([("product", "需求覆盖"), ("technology", "技术复核"), ("security", "数据边界")],
                          "逐项核实用户预期与证据。另给 verdict，只有本教学范围内无阻塞项时为 pass。"
                          "否则给 block，并在 summary 写明条款编号、位置、复现步骤、预期与实际、可核实的证据。",
                          dict(tests=state["test_summary"], project_files=sources(state), spec=state["spec"]))
        state["review"] = dict(verdict="pass", summary="接口、独立实测和源码摘要一致，验收限教学场景", advice=reviews)
        engine._artifact(state, stage, "review", "defects.json", "未核销缺陷", "[]")
        save("review", state["review"], state["review"]["summary"], "review")
    else:
        deliver(engine, state, solution, reqs, save)


def compare_recheck(tests, cold, cold_probe):
    """A passing count cannot replace a missing original check after extraction."""
    for key, report in (("api", cold), ("e2e", cold_probe)):
        if sorted(tests[key]["checks"]) != sorted(report["checks"]):
            raise ValueError("解压复验与原工程的检查清单不一致，请核对本版验收范围。")
    if tests["e2e"].get("amounts_cents") != cold_probe.get("amounts_cents"):
        raise ValueError("解压复验的财务对账金额与原工程不一致。")


def deliver(engine, state, solution, reqs, save):
    stage = "release"
    profile = get_profile(state)
    verify_contract(state, profile)
    guide = delivery_store.guide(state, profile.GUIDE)
    if (profile is finance or getattr(profile, "domain", "") == "exchange") and state.get("service_id") == "@codex":
        from .exchange import receipt
        record = receipt(engine, state, getattr(profile, "api_only", False))
        engine._artifact(state, stage, "doc", "execution-receipt.json", "本机 Codex 角色调用回执",
                         content.dump(record), f"研发阶段共 {record['cli']} 次本机 CLI 调用，需求对话另计")
    engine._write_file(state, stage, "doc", "solution/README.md", "运行与录屏", guide)
    engine._write_file(state, stage, "doc", "solution/" + profile.LAUNCHER, "Windows 启动",
                       '@echo off\r\ncd /d "%~dp0"\r\npython backend\\server.py\r\npause\r\n')
    rows = []
    for req in reqs:
        stages = ["api_test", "e2e_test"]
        evidence = {k: state["test_summary"][k]["evidence_by_id"][req["id"]] for k in ("api", "e2e")}
        rows.append(dict(**req, verified=True, evidence=evidence, tasks=[t["id"] for t in state["work_plan"] if req["id"] in t["requirement_ids"]],
                         checks=[c["id"] for c in state["checks"] if c["node"] in stages],
                         tests=stages, artifacts=[a["id"] for a in state["artifacts"] if a["node"] in stages],
                         events=[e["seq"] for e in engine.store.events(state["id"]) if e["details"].get("node_id") in stages]))
    if state["spec"].get("reference_links"):
        for row in rows:
            row["reference_ids"] = [link["source_id"] for link in state["spec"]["reference_links"]
                                    if link["requirement"] == row["id"] and link["disposition"] != "reject"]
    state["traceability"] = dict(requirements=rows, mapping=state["spec"]["mapping"],
                                 summary=dict(requirements=len(rows), verified=len(rows), tasks=len(state["work_plan"])))
    save("traceability", state["traceability"], "按需求核对检查和产物", "review")
    package = handlers._build_package(engine, state)
    with zipfile.ZipFile(solution.parent / package["path"]) as archive, tempfile.TemporaryDirectory() as td:
        expected = {a["path"]: a["sha256"] for a in state["artifacts"]}
        if set(archive.namelist()) != set(expected) | {"MANIFEST.sha256"} or archive.read("MANIFEST.sha256") != package["manifest"].encode():
            raise ValueError("压缩包内文件与本次运行不符")
        for path, digest in expected.items():
            if sha256(archive.read(path)).hexdigest() != digest:
                raise ValueError("归档文件摘要不一致 · " + path)
        root = Path(td) / "solution"
        rendered = sources(state)
        for name in rendered:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read("solution/" + name))
        validate_source(root, rendered)
        cold = run_backend(root)
        assertions(profile, cold, False)
        cold_probe = exercise(root, profile)
        assertions(profile, cold_probe, True)
        compare_recheck(state["test_summary"], cold, cold_probe)
    state["traceability"]["summary"]["package_verified"] = True
    package.update(verified=True, cold_start=cold, cold_probe=cold_probe)
    state.update(package=package, delivery_status="verified")
    state["nodes"][-1]["summary"] = f"已复验 ZIP 和解压后的 {cold['tests']} 项检查"

