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
from . import taste, appointment_proof, ui_rules
from .browser_runner import run_script, record_images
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
    spec = state.get("spec") or {}
    ui = spec.get("ui_design")
    if profile is not finance:
        files = profile.render(brand, theme)
        if spec.get("appointment_proof"):
            appointment_proof.extend(files)
            if appointment_proof.precise(state):
                appointment_proof.slot_start(files)
            if spec.get("confirmation"):
                appointment_proof.confirmation(files)
        if ui:
            taste.apply(files, ui, theme, profile.PALETTE, False)
        return delivery_store.bind(state, files)
    if theme not in profile.PALETTE or not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,6}", brand):
        raise ValueError("产品展示配置无效")
    files = {name: path.read_text(encoding="utf8") for name, path in profile.FILES.items()}
    rev = spec.get("finance_revision")
    if rev in (2, 3, 4, 5):
        folder_map = {2: "finance_v2", 3: "finance_login", 4: "finance_v4", 5: "finance_v5"}
        folder = finance.ROOT / "workflow" / folder_map[rev]
        for name in ("frontend/index.html","frontend/app.js","backend/checks.py","backend/server.py"):
            files[name] = (folder / Path(name).name).read_text(encoding="utf8")
        if rev >= 3:
            files["frontend/style.css"] += "\n" + (finance.ROOT / "workflow" / "finance_login" / "login.css").read_text(encoding="utf8")
        if rev >= 4:
            files["frontend/style.css"] += "\n" + (finance.ROOT / "workflow" / "finance_v4" / "v4.css").read_text(encoding="utf8")
        if rev >= 5:
            files["frontend/style.css"] += "\n" + (finance.ROOT / "workflow" / "finance_v5" / "v5.css").read_text(encoding="utf8")
    files["frontend/index.html"] = files["frontend/index.html"].replace(profile.BRAND, brand)
    files["frontend/style.css"] = files["frontend/style.css"].replace("--blue:#235cf2;", "--blue:" + profile.PALETTE[theme] + ";")
    if ui:
        taste.apply(files, ui, theme, profile.PALETTE, True)
    return delivery_store.bind(state, files)


def contract(profile, login=False, refresh=False, revision=None):
    rules = [dict(id=f"R{i}", title=t, acceptance=a, priority="P0", api_assertions=api, browser_assertions=ui)
            for i, ((t, a), (api, ui)) in enumerate(zip(profile.REQUIREMENTS, profile.TESTS, strict=True), 1)]
    if login and profile is finance:
        rules[0].update(title="教学登录与教师报销",
            acceptance="两个教师和一名财务使用教学口令登录。未登录、错误口令与退出后的会话不能访问业务接口。刷新保持会话，跨账号切换隔离明细。"+rules[0]["acceptance"],
            api_assertions=rules[0]["api_assertions"]+["test_login_and_logout","test_two_teacher_isolation"],
            browser_assertions=rules[0]["browser_assertions"]+["登录会话","双教师切换"])
        rules[2].update(acceptance="沿用六学院数据和已冻结的品牌、工作台布局及主色。"+rules[2]["acceptance"],
                        browser_assertions=rules[2]["browser_assertions"]+["前端规格","累计下钻","教师下钻"])
    if profile is finance and revision in (4, 5):
        rules[0].update(
            acceptance=rules[0]["acceptance"]+"支持选填发票号码防重校验、费用说明，以及待审撤回与驳回/撤回后修改重提（保留原单号并递增修订版次）。",
            api_assertions=rules[0]["api_assertions"]+["test_withdraw_and_resubmit","test_invoice_duplicate_guard"],
            browser_assertions=rules[0]["browser_assertions"]+["发票防重","撤回重提"])
        rules[1].update(
            acceptance=rules[1]["acceptance"]+"支持财务多选批量原子审批（单事务校验预算，超额整批回滚）及撤回与审批并发互斥。",
            api_assertions=rules[1]["api_assertions"]+["test_batch_decision_atomic","test_withdraw_vs_approve_race"],
            browser_assertions=rules[1]["browser_assertions"]+["批量审批"])
        rules[2].update(
            acceptance=rules[2]["acceptance"]+"支持角色隔离且防公式注入的 UTF-8 CSV 对账导出。",
            api_assertions=rules[2]["api_assertions"]+["test_csv_export_isolation"],
            browser_assertions=rules[2]["browser_assertions"]+["对账导出"])
    if profile is finance and revision == 5:
        rules[0].update(title="四角色教学登录与教师报销",
            acceptance=rules[0]["acceptance"]+"新增第四角色财务复核主管（director），严格隔离申报、初审、终审与预算调剂权限。",
            api_assertions=rules[0]["api_assertions"]+["test_director_role_separation"],
            browser_assertions=rules[0]["browser_assertions"]+["主管权限"])
        rules[1].update(
            acceptance=rules[1]["acceptance"]+"单笔满 10,000 元的大额报销实行财务初审（转待终审、不扣预算）+ 主管终审两级复核，并提供学院预算预警与带已批底线保护的预算调剂。",
            api_assertions=rules[1]["api_assertions"]+["test_two_tier_large_claim","test_budget_adjustment_and_floor"],
            browser_assertions=rules[1]["browser_assertions"]+["二级复核","预算调剂"])
        rules[2].update(
            acceptance=rules[2]["acceptance"]+"提供学院×费用类别交叉对账矩阵下钻与全校汇总 CSV 导出。",
            api_assertions=rules[2]["api_assertions"]+["test_reconciliation_summary_export"],
            browser_assertions=rules[2]["browser_assertions"]+["交叉对账"])
    if refresh and profile is finance:
        rules[2].update(acceptance="保留品牌和六学院数据，从 Taste Mode 重选布局，核对本版冻结主色、导航、指标和截图。"+profile.REQUIREMENTS[2][1],
                        browser_assertions=rules[2]["browser_assertions"]+["界面改版"])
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


def assertions(profile, result, browser, login=False, refresh=False, revision=None):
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
    for rule in contract(profile, login, refresh, revision):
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


def run_backend(root, *, restart_audit=False):
    from ..local_driver import _cleanup_group
    # The audit suite starts two additional isolated servers. Bound the entire
    # process tree, including servers inheriting the runner's output handles.
    timeout = 180 if restart_audit else 60
    with subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(root / "backend/checks.py")],
                          cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          start_new_session=sys.platform != "win32",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        stop = _cleanup_group(proc)
        try:
            output, errors = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ValueError(f"接口与数据库回归超过 {timeout} 秒，未取得完整报告。请检查本机服务启动和重启耗时。") from None
        finally:
            stop()
    if proc.returncode:
        # Only surface bounded identifiers. Tracebacks may contain local paths and example data.
        log = errors.decode("utf8", "replace")
        failed = list(dict.fromkeys(re.findall(r"^(?:ERROR|FAIL): (test_[a-z0-9_]{1,64})\b", log, re.M)))
        reasons = list(dict.fromkeys(re.findall(r"^([A-Za-z]{1,48}(?:Error|Timeout|Exception)):", log, re.M)))
        detail = " · ".join(failed[:4] + reasons[:2]) or f"退出码 {proc.returncode}"
        raise ValueError(f"接口与数据库检查未通过（{detail}），请在包内运行 python backend/checks.py 复核。")
    check = json.loads(output)
    if check["passed"] is not True or check["tests"] < 8:
        raise ValueError("缺少完整的接口与事务断言。")
    return check


def exercise(root, profile):
    result = _session(root, profile)
    if getattr(profile, "api_only", False) or "before_restart" in result:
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
            if prior is not None and "before_restart" in prior:
                after = appointment_proof.snapshot(url, root, prior["observation"])
                if after != prior["before_restart"]:
                    raise ValueError("重启后个人记录、分类占用或审计发生变化。")
                prior["after_restart"] = after
                prior["checks"].append("刷新 · 重启前后预约明细与审计逐条对账")
                prior["tests"] += 1
                return prior
            script = ("verify_finance_ui.cjs" if profile is finance else
                      "verify_exchange_ui.cjs" if profile.domain == "exchange" else
                      "verify_registry_ui.cjs" if profile.domain == "registry" else "verify_resource_ui.cjs")
            report = run_script(script, url)
            if not report["passed"]:
                raise ValueError("浏览器验收未通过 · " + report.get("error", "缺少结果"))
            if report.get("observation", {}).get("parallel"):
                report["before_restart"] = appointment_proof.snapshot(url, root, report["observation"])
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


def capture_evidence(state, report, engine=None):
    spec = state["spec"]
    if spec.get("confirmation"):
        appointment_proof.capture(report, engine, state)
    if (spec.get("ui_design") or {}).get("edition") == "workspace-2":
        expected = {"workspace": "财务工作台"}
        rev = spec.get("finance_revision")
        if rev in (3, 4, 5):
            expected["sign-in"] = "教学登录页"
        if rev == 5:
            expected["budgets"] = "预算预警与调剂"
            expected["reports"] = "交叉对账报表"
        record_images(report, expected, engine, state)


def check_project(state, solution, browser=False, *, engine=None):
    files = sources(state)
    validate_source(solution, files)
    with tempfile.TemporaryDirectory(prefix="heliu-check-") as folder:
        root = Path(folder)
        for name, data in files.items():
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_bytes(data.encode())
        profile = get_profile(state)
        report = exercise(root, profile) if browser else run_backend(root, restart_audit=bool(state["spec"].get("appointment_proof")))
        if browser:
            capture_evidence(state, report, engine)
        check_design(state, report, browser)
        rev = state["spec"].get("finance_revision")
        return dict(report, source_hash=signature(files), spec_hash=state["spec_hash"],
                    evidence_by_id=assertions(profile, report, browser, rev in (3, 4, 5),
                                              (state.get("architecture") or {}).get("ui_refresh"), rev))


def check_design(state, report, browser):
    spec = state["spec"]
    ui = spec.get("ui_design")
    if spec.get("appointment_proof"):
        expected = (["检索 · 逐分类核对目录与七天时段", "确认 · 切换日期放弃选择不写入", "取消 · 另一身份在原时段重新预约"]
                    if browser else ["test_schedule_and_audit"])
        if (spec["appointment_proof"] != appointment_proof.plan(state["architecture"])
                or not set(expected).issubset(report["checks"])):
            raise ValueError("预约验收缺少七日时段、重新预约或审计重启证据。")
        if appointment_proof.precise(state):
            added = ["权限 · 刷新期间锁定身份"] if browser else ["test_slot_cutoff", "test_rebook_stale_cancel"]
            if not set(added).issubset(report["checks"]):
                raise ValueError("缺少按时段取消、重约隔离或刷新期间的身份锁定证据。")
        if spec.get("confirmation"):
            added = ["确认 · 分类位置与时段逐项核对", "占用 · 冲突后自动刷新", "权限 · 两个独立浏览器会话刷新后保持各自身份及记录",
                     "占用 · 双会话并发一次成功并核对统计差额", "刷新 · 重启前后预约明细与审计逐条对账"] if browser else ["test_parallel_totals"]
            if not set(added).issubset(report["checks"]):
                raise ValueError("确认区字段、并发数量或冲突刷新缺少回归记录。")
    if ui != (state.get("meeting") or {}).get("ui_design"):
        raise ValueError("界面设计与冻结规格不一致")
    if browser and ui and ui.get("season")=="winter":
        visual = report.get("visual") or {}
        if spec.get("appointment_proof") and not all(visual.get(key) is True for key in ("pine","warm","topIdentity")):
            raise ValueError("顶部身份栏或冬日主题背景不符合设计要求。")
        for field, label in (("layout", "布局"), ("accent", "确认按钮背景色")):
            if visual.get(field) != ui[field]:
                raise ValueError(f"冬日主题{label}与冻结设计不符。要求 {ui[field]}，实测 {visual.get(field, '缺失')}。")
        if not visual.get("illustration") or visual.get("overflow")!=0 or visual.get("contrast",0)<4.5:
            raise ValueError("冬日主题缺少插画、无溢出或按钮对比度证据。")
    if not ui or state["variant"] != "finance":
        return
    for name in spec["identity_checks"]:
        if browser != name.startswith("test_") and not any(c.startswith(name) for c in report["checks"]):
            raise ValueError("缺少身份验证证据 · " + name)
    if browser:
        result = report.get("visual") or {}
        if (result.get("layout") != ui["layout"] or result.get("css") != ui["layout"]
                or result.get("accent") != ui["accent"] or result.get("contrast", 0) < 4.5
                or result.get("width") != 1440 or result.get("overflow") != 0):
            raise ValueError("实测工作台与前端规格不一致，检查布局、配色和导航可读性。")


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
    rev = state["spec"].get("finance_revision")
    login = rev in (3, 4, 5)
    refresh = (state.get("architecture") or {}).get("ui_refresh")
    if state["spec"]["requirements"] != contract(profile, login, refresh, rev):
        raise ValueError("验收标准有变化，请重新冻结规格并复测。")
    for stage in ("api", "e2e"):
        result = tests[stage]
        check_design(state, result, stage=="e2e")
        if (result.get("source_hash") != expected or result.get("spec_hash") != state["spec_hash"]
                or result.get("evidence_by_id") != assertions(profile, result, stage == "e2e", login, refresh, rev)):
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


def frontend_revision(engine, state, failed):
    """Rewind a verified prefix for a trusted UI fix or a versioned slot-policy repair."""
    if (failed["id"] != "review" or state.get("frontend_revision") or state.get("package")
            or state.get("contracts", {}).get("sealed_node") != "e2e_test"
            or not state.get("spec", {}).get("ui_design")):
        return None
    from . import quality, contracts
    registered = quality.inventory(state, engine._workspace(state))
    current = sources(state)
    slot_fix = (state["spec"].get("appointment_proof") and not appointment_proof.precise(state)
                and not state["spec"].get("component_plan")
                and "预约开始前" in state["spec"]["appointment_proof"].get("R3", "")
                and any("R3" in str(item.get("objection")) and "取消" in str(item.get("objection")) for item in
                        state.get("_seat_notes", {}).get("review", {}).values()))
    if slot_fix:
        # No worktree edits or replaced tests may enter via review feedback.
        validate_source(engine._workspace(state) / "solution", current)
        original = current["backend/checks.py"]
        current = sources(dict(state, frontend_revision={"policy":"slot_start"}))
        if current["backend/checks.py"].replace(appointment_proof.EXTRA, "", 1) != original:
            raise ValueError("返修只能追加取消边界用例，原有回归检查必须保持一致。")
    changes = {k:sha256(v.encode()).hexdigest() for k,v in current.items()
               if registered["solution/"+k]["sha256"] != sha256(v.encode()).hexdigest()}
    if slot_fix:
        if set(changes) != {"frontend/app.js", "backend/server.py", "backend/checks.py"}:
            raise ValueError("预约时限返修超出允许的组件范围。")
    elif not changes or not set(changes) <= {"frontend/app.js","frontend/index.html","frontend/style.css"}:
        return None
    plan = state["spec"].get("component_plan")
    if plan and not set(changes).issubset(plan["changed"]):
        return None
    contracts._replay(state, failed)
    coding = engine._node(state,"coding")
    prefix, _ = contracts._replay(state, coding, verified_prefix=True)
    revision = dict(before={p:registered["solution/"+p]["sha256"] for p in changes}, after=changes,
                    review=state["contracts"]["chain"], tests=state["test_summary"])
    if slot_fix:
        revision["policy"] = "slot_start"
    state["contracts"] = prefix
    state["frontend_revision"] = revision
    component_update.verify(state, current)
    state.pop("test_summary", None)
    for name in ("coding", "api_test", "e2e_test", "review"):
        engine._node(state, name).update(status="pending", error=None, summary="", checks=[], artifact_ids=[], proof={})
    state.update(status="ready", error=None, stage="coding", node=coding["code"])
    return revision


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
    proposal = state.get("architecture") or {}
    online = bool(state.get("service_id") or proposal)
    api_only = state["variant"] == "rest"
    login = profile is finance and proposal.get("finance_login") is True
    tier = proposal.get("finance_tier") if profile is finance else None
    rev = 5 if tier == "v5" else 4 if tier == "v4" else (3 if login else None)
    refresh = profile is finance and proposal.get("ui_refresh")
    reqs = contract(profile, login and stage != "meeting", refresh, rev if stage != "meeting" else None)
    if stage == "intake" and profile is finance and online:
        state["experience"] = experience.select(engine, state)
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
            if stage=="meeting" and role=="product" and appointment_proof.plan(proposal):
                payload["verification_plan"] = appointment_proof.plan(proposal)
                payload["verification_plan"]["R2"] += appointment_proof.CONFIRMATION
            if login and stage=="meeting" and role=="product":
                payload["requirements"] = contract(profile, True, refresh, rev)
                if rev == 5:
                    payload["identity_scope"] = "R1 四角色教学登录与权限隔离，R2 大额二级复核与预算调剂底线保护，R3 绑定本版工作台与交叉对账导出，按全部验收项依次映射。"
                elif rev == 4:
                    payload["identity_scope"] = "R1 教学登录、发票防重与撤回重提，R2 批量原子审批与并发互斥，R3 绑定本版工作台与角色隔离 CSV 导出，按全部验收项依次映射。"
                else:
                    payload["identity_scope"] = "R1 教学登录会话验收，R3 绑定本版工作台与六学院数据，按全部验收项依次映射。"
            if stage == "coding" and state["spec"].get("component_plan"):
                payload["project_files"] = component_update.assigned_files(api_only, role, payload["project_files"])
            prompt = ("你负责" + label + "。应按用户需求和冻结验收项设计。交付范围严格遵照 scope。"
                      "仅返回 JSON，summary 为 200 字内独立建议，不能宣称已运行任何测试。" + instructions)
            if payload.get("verification_plan"):
                prompt += ("verification_plan 是各契约的追加必验项，和 requirements 共同用于映射，"
                           "实际结果在后续执行，当前仅作覆盖计划。逐条核对全部预期，包含设计、审计与解压验证。")
            if stage=="review" and state["spec"].get("appointment_proof"):
                prompt += "spec.appointment_proof 为追加必验项。WB10 在本次审查通过后解压重跑，尚未实测，不得宣称已通过。"
            if stage == "review" and payload.get("version_isolation"):
                prompt += ("请核对 R4 的 version_isolation。该附加实测由合流独立启动两个版本，"
                           "使用真实版本标识及各自默认路径，共用临时用户目录，未覆盖个人数据。"
                           "请与单版本套件区分，依据实测数值和摘要裁决。WB10 在复核通过后另行解压重测。")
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
                    if payload.get("ui_catalog"):
                        result["ui_design"] = taste.choose(out.get("ui_design"), payload["ui_catalog"],
                                                           profile is finance, proposal.get("theme"))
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
        parent = (state.get("replan") or {}).get("components", {}).get("features", {})
        inherited = None if refresh else parent.get("ui_design")
        catalog = taste.brief(state, proposal, profile.PALETTE) if online and not api_only and not inherited else None
        design_notes = (taste.PROMPT if catalog else "")
        extra = dict(references=references)
        if refresh:
            if not catalog:
                raise ValueError("更换界面风格需要可核验的 Taste Mode 目录。")
            old = parent.get("ui_design") or {}
            catalog["layouts"] = {k:v for k,v in taste.LAYOUTS.items() if k != old.get("layout")}
            extra["previous_ui"] = old
            design_notes += ("本轮用户明确要求重新选型，previous_ui 仅供对照。必须从本轮 ui_catalog.layouts "
                             "可选键中选择新布局，结合至少两个本轮目录参考说明具体设计取舍。"
                             "布局、主色和图表样式由浏览器核验，列入统计工作台 R3，登录沿用 R1。")
        if catalog:
            extra["ui_catalog"] = catalog
            if catalog.get("season")=="winter":
                design_notes += "本项目组合手绘、红色与日历，不声称找到现成圣诞站。采用 composition 的构图，选择相符的参考并说明取舍。"
        if inherited:
            extra["previous_ui"] = inherited
            design_notes += "沿用前版已冻结的界面，保持原有业务。"
        if profile is finance and (catalog or inherited):
            design_notes += "支持两位模拟教师分别提交报销和一位财务审批，教师只读自己明细，统计可看全校。"
            if login:
                design_notes += "教学账号登录、拒绝无效口令、服务端会话、退出后拒绝访问，归入 R1。"
        advisors = consult([("product", "产品与同类系统调研"), ("architect", "接口与数据"), ("challenger", "异常路径")],
                           "以资料中的操作模式为参考，不照搬其他产品的规则。仅产品席另给 brand（2 至 6 字简称）、"
                           "decisions（对象，每个 references.id 为键，值为对象，action 取 adopt、adapt 或 reject，"
                           "reason 写明适用条件、采纳或舍弃理由与本项目做法）。observations 只表明附近出现了相关词，"
                           "proposal 为本地建议，不能当作原文或功能已实现的证明。"
                           "mapping（二维数组，按 architecture.acceptance 原顺序，每项列出能证明它的契约 ID 如"
                           "[[\"R1\"],[\"R2\",\"R3\"]]，无法覆盖填空数组，禁止虚报）。"
                           + design_notes, extra)
        product = advisors[0] if advisors else {}
        state.pop("coverage_audit", None)
        state["brand"] = proposal.get("brand") or parent.get("brand") or product.get("brand", profile.BRAND)
        theme = proposal.get("theme") or parent.get("theme")
        if theme:
            state["theme"] = theme
        state["meeting"] = dict(advisors=advisors, scope=profile.SCOPE, architecture="JSON HTTP → SQLite" if api_only else "浏览器 → JSON HTTP → SQLite",
                                workflow=profile.FLOW, decisions=product.get("decisions", {}), mapping=product.get("mapping", []))
        ui = product.get("ui_design") or inherited
        if ui:
            theme = proposal.get("theme") or ui["theme"]
            state["theme"] = theme
            state["meeting"]["ui_design"] = dict(ui, theme=theme, accent=ui["accent"] if ui.get("season") else profile.PALETTE[theme])
            if refresh:
                state["meeting"]["ui_design"]["edition"] = "workspace-2"
            if login:
                state["meeting"]["ui_design"]["forms"] = "教学登录、错误反馈与退出，按会话锁定申请人，校验金额与预算"
            engine._artifact(state, stage, "doc", "ui-design.json", "Taste Mode · 前端设计规格",
                             content.dump(dict(design=state["meeting"]["ui_design"], search=state.get("ui_research"),
                                               inherited=bool(inherited))), ui["name"] + " · " + ui["reason"][:90])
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
        if appointment_proof.plan(proposal):
            state["spec"]["appointment_proof"] = appointment_proof.plan(proposal)
            state["spec"]["slot_deadline"] = "start"
            state["spec"]["confirmation"] = appointment_proof.CONFIRMATION
        if state["meeting"].get("ui_design"):
            state["spec"]["ui_design"] = state["meeting"]["ui_design"]
            if profile is finance:
                fin_rev = rev if rev in (4, 5) else (3 if login else 2)
                state["spec"]["finance_revision"] = fin_rev
                state["spec"]["identity_checks"] = ["test_two_teacher_isolation", "双教师切换"]
                if login:
                    state["spec"]["identity_checks"] += ["test_login_and_logout", "登录会话"]
                    state["spec"]["api"] = profile.API + ["POST /api/login", "GET /api/session", "POST /api/logout"]
                if fin_rev >= 4:
                    state["spec"]["api"] += [
                        "POST /api/claims/{id}/withdraw",
                        "POST /api/claims/{id}/resubmit",
                        "POST /api/claims/batch-decision",
                        "GET /api/export/claims.csv",
                    ]
                if fin_rev == 5:
                    state["spec"]["identity_checks"] += ["test_director_role_separation", "主管权限"]
                    state["spec"]["api"] += [
                        "POST /api/claims/{id}/final-decision",
                        "POST /api/budgets/adjust",
                        "GET /api/export/summary.csv",
                    ]
        if "reference_links" in state["meeting"]:
            state["spec"]["reference_links"] = state["meeting"]["reference_links"]
            research.check_links(state)
        if state.get("theme"):
            state["spec"]["theme"] = state["theme"]
        if state["spec"].get("ui_design"):
            css = sources(state)["frontend/style.css"]
            state["spec"]["ui_rules_sha256"] = ui_rules.register(engine, state, stage, css)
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
        if state.get("frontend_revision"):
            changes = state["frontend_revision"]["after"]
            if any(sha256(current[p].encode()).hexdigest()!=digest for p,digest in changes.items()):
                raise ValueError("本轮返修组件已改变，请重新核对。")
            roles = [("logic","前端交互返修复核")] if set(changes)=={"frontend/app.js"} else component_update.seats(False,changes)
            focus = {k:current[k] for k in changes}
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
        if state.get("frontend_revision"):
            report["frontend_revision"] = state["frontend_revision"]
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
        result = check_project(state, solution, browser, engine=engine)
        state.setdefault("test_summary", {})["e2e" if browser else "api"] = result
        save("e2e" if browser else "api_test", result, result.get("summary") or f"通过 {result['tests']} 项接口与数据库检查", "test")
    elif stage == "review":
        verify_contract(state, profile)
        evidence = {}
        if (refresh and login and state.get("replan", {}).get("package")
                and engine._load(state["replan"]["parent"]).get("spec", {}).get("finance_revision") == 3):
            from . import finance_isolation
            evidence["version_isolation"] = finance_isolation.verify(engine, state)
        if state["spec"].get("confirmation") or proposal.get("ui_refresh"):
            evidence["research_records"] = research.briefing(state["research"])
            evidence["evidence_files"] = [{k:a[k] for k in ("path","sha256","size")}
                                          for a in state["artifacts"] if a["node"] in ("meeting","spec","e2e_test")]
            if state["spec"].get("ui_rules_sha256"):
                evidence["ui_rules"] = (solution.parent / ui_rules.PATH).read_text(encoding="utf8")
        reviews = consult([("product", "需求覆盖"), ("technology", "技术复核"), ("security", "数据边界")],
                          "逐项核实用户预期与证据。另给 verdict，只有本教学范围内无阻塞项时为 pass。"
                          "否则给 block，并在 summary 写明条款编号、位置、复现步骤、预期与实际、可核实的证据。",
                          dict(tests=state["test_summary"], project_files=sources(state), spec=state["spec"], **evidence))
        if "version_isolation" in evidence:
            engine._artifact(state, stage, "test", "version-isolation.json", "新旧版本启动与独立数据库对账",
                             content.dump(evidence["version_isolation"]))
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
    if appointment_proof.precise(state):
        guide = guide.replace("预约只能在使用日期之前取消。", "预约时段开始前可取消，按本机时间判断。")
    fin_rev = state["spec"].get("finance_revision")
    if fin_rev in (3, 4, 5):
        guide += ("\n## 教学登录\n\n在登录页点选示例账号后登录。教师提交报销，退出后选择财务账号审批。"
                  "本机教学密码公开，切勿输入真实凭据。刷新保留会话，退出后不可读业务数据。\n")
    if fin_rev in (4, 5):
        guide += ("\n## V4 业务闭环增强\n\n报销单支持选填发票号码（系统级在途/已批唯一防重校验，驳回或撤回后自动释放）与费用说明；"
                  "教师可撤回待审单，并对已驳回或已撤回单据保留原单号修改重提（自动递增修订版次 V2/V3）；"
                  "财务可在台账页勾选多笔待审单执行单事务批量通过或驳回（任一学院超额整批回滚）；"
                  "台账支持按角色权限隔离并带公式注入防护的 UTF-8 CSV 对账导出。\n")
    if fin_rev == 5:
        guide += ("\n## V5 财务治理升级\n\n新增第四角色「财务复核主管（director / lead-01）」："
                  "单笔 ≥ ¥10,000.00 的大额报销经财务初审后转入「待终审（review_l2）」（不扣预算），由主管执行终审通过后方可扣减学院预算；"
                  "新增「预算管理」工作区，自动按 75%/85% 阈值分级预警，支持主管在线追加/核减学院预算（严格拦截低于已批支出总额的核减）并记录调剂台账；"
                  "新增「对账报表」工作区，展示六学院 × 六类费用交叉对账矩阵（点击单元格直达明细）并支持导出全校汇总对账表 CSV。\n")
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
        cold = run_backend(root, restart_audit=bool(state["spec"].get("appointment_proof")))
        assertions(profile, cold, False)
        cold_probe = exercise(root, profile)
        capture_evidence(state, cold_probe)
        assertions(profile, cold_probe, True)
        check_design(state, cold, False)
        check_design(state, cold_probe, True)
        compare_recheck(state["test_summary"], cold, cold_probe)
    state["traceability"]["summary"]["package_verified"] = True
    package.update(verified=True, cold_start=cold, cold_probe=cold_probe)
    state.update(package=package, delivery_status="verified")
    state["nodes"][-1]["summary"] = f"已复验 ZIP 和解压后的 {cold['tests']} 项检查"

