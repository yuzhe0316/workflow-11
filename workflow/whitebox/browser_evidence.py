"""核验服务端本轮离线浏览器报告。摘要用于绑定交付包，不认证外部上传的报告。"""

from hashlib import sha256
import json
import re

from .browser_checks import browser_plan

VIEWPORTS = ((1280, 900), (1360, 850), (1600, 900))


def current_evidence(state):
    """Never inherit a pass from a previous package, different spec, or legacy layout-only check."""
    package, evidence = state.get("package"), state.get("browser_evidence")
    if not isinstance(package, dict) or not isinstance(evidence, dict):
        return False
    digest, manifest = package.get("sha256"), package.get("manifest")
    if (package.get("verified") is not True or not isinstance(digest, str)
            or not re.fullmatch("[0-9a-f]{64}", digest) or evidence.get("package_sha256") != digest
            or not isinstance(manifest, str) or not manifest or evidence.get("status") != "passed"):
        return False
    try:
        result = evaluate_report(state, evidence.get("report"), sha256(manifest.encode()).hexdigest())
    except (TypeError, ValueError, KeyError, AttributeError):
        return False
    return result["status"] == "passed" and all(evidence.get(k) == v for k, v in result.items())


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _steps_digest(steps):
    # 与 verify_delivery_browser.cjs 的数组顺序一致，不在报告里复制输入框内容。
    data = [[s["op"], s["id"], s.get("value")] for s in steps]
    return sha256(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _result(row, viewport, label, failures):
    _require(isinstance(row, dict) and type(row.get("width")) is int and type(row.get("height")) is int
             and (row["width"], row["height"]) == viewport,
             f"{label} 视口不匹配")
    errors = row.get("failures")
    _require(isinstance(errors, list) and all(isinstance(s, str) and s.strip() for s in errors)
             and row.get("passed") is (not errors), f"{label} 判定与错误记录不一致")
    if errors:
        # 崩溃、超时和断言失败可能发生在页面测量之前。保留原始原因，绝不计入通过。
        failures.append(f"{label} · {errors[0][:300]}")
        return False
    overflow = row.get("overflow_px")
    _require(type(overflow) is int and 0 <= overflow <= 1 and row.get("collapsed_inputs") == [],
             f"{label} 缺少有效布局证据或布局异常")
    return True


def evaluate_report(state, report, manifest_sha256):
    """从逐项观测重算覆盖。格式或版本不可信时拒收，页面执行失败和覆盖不足分别保留。"""
    _require(isinstance(report, dict) and "error" not in report, "没有完整的浏览器报告")
    _require(isinstance(manifest_sha256, str) and re.fullmatch("[0-9a-f]{64}", manifest_sha256)
             and report.get("manifest_sha256") == manifest_sha256, "浏览器报告与本轮交付清单摘要不一致")
    manifest = (state.get("package") or {}).get("manifest")
    if manifest is not None:
        _require(isinstance(manifest, str) and sha256(manifest.encode()).hexdigest() == manifest_sha256,
                 "本轮封存的交付清单已变化")
    browser = report.get("browser")
    _require(isinstance(browser, str) and 0 < len(browser) <= 100 and browser.strip(), "缺少浏览器版本")
    spec = state.get("spec") or {}
    requirements = spec.get("requirements")
    _require(state.get("variant", "custom") == "custom" and isinstance(requirements, list) and requirements,
             "缺少本轮网页需求")
    ids = {}
    for req in requirements:
        _require(isinstance(req, dict) and all(isinstance(req.get(k), str) and req[k] for k in ("id", "element"))
                 and req["id"] not in ids and req["element"] not in ids.values(), "需求编号或页面入口无效")
        ids[req["id"]] = req["element"]
    plan = state.get("browser_plan") or {"probes": []}
    _require(isinstance(plan, dict) and isinstance(plan.get("probes"), list)
             and browser_plan(spec, [plan])["probes"] == plan["probes"], "冻结的浏览器用例无效")
    rejected = plan.get("rejected", 0)
    _require(type(rejected) is int and rejected >= 0, "浏览器用例拒收数量无效")
    preflight_rejected = (state.get("preflight") or {}).get("rejected", 0)
    _require(type(preflight_rejected) is int and 0 <= preflight_rejected <= rejected,
             "最终用例未完整计入开发前拒收的检查，请重新生成验收清单")
    layouts, probes = report.get("layouts"), report.get("probes")
    _require(isinstance(layouts, list) and len(layouts) == len(VIEWPORTS), "缺少三种桌面视口的布局证据")
    _require(isinstance(probes, list) and len(probes) == len(plan["probes"]), "实测用例数量与冻结清单不一致")

    failures = []
    for viewport, row in zip(VIEWPORTS, layouts):
        width = viewport[0]
        if not _result(row, viewport, f"{width}px", failures):
            continue
        dom = row.get("dom")
        _require(isinstance(dom, dict) and dom.keys() == ids.keys(), f"{width}px 需求编号不匹配")
        for ref, element in ids.items():
            item = dom[ref]
            # 隐藏面板可由操作打开，初始可见性仅作观测。执行时断言目标必须可见。
            _require(isinstance(item, dict) and item.get("id") == element and type(item.get("count")) is int
                     and item["count"] == 1 and type(item.get("visible")) is bool,
                     f"{width}px {ref} 入口 #{element} 证据不一致")

    passed = 0
    tested, failed = set(), set()
    for index, (test, row) in enumerate(zip(plan["probes"], probes), 1):
        ref = test["requirement_id"]
        label = f"{ref} 用例 #{index}"
        ok = _result(row, VIEWPORTS[0], label, failures)
        _require(type(row.get("index")) is int and row["index"] == index and row.get("requirement_id") == ref
                 and row.get("expect") == test["expect"] and row.get("steps_sha256") == _steps_digest(test["steps"]),
                 f"{label} 与本轮冻结用例不匹配")
        tested.add(ref)
        if not ok:
            failed.add(ref)
            continue
        hits = row.get("entry_hits")
        _require(isinstance(hits, list) and len(hits) == len(test["steps"]) + 1
                 and all(type(item) is bool for item in hits) and any(hits)
                 and all(hit or t["id"] != ids[ref] for hit, t in zip(hits, [*test["steps"], test["expect"]])),
                 f"{label} 没有触达当前需求入口")
        expect = test["expect"]
        _require(not (expect["kind"] == "value" and any(
            s["id"] == expect["id"] and s["op"] in ("fill", "select") and expect["contains"] in s["value"]
            for s in test["steps"])), f"{label} 仅回读输入内容")
        before = row.get("before_contains")
        _require(isinstance(before, list) and len(before) == len(test["steps"])
                 and all(type(item) is bool for item in before) and not all(before),
                 f"{label} 未观察到交互变化")
        actual = row.get("actual")
        wanted = expect["contains"]
        _require(isinstance(actual, str) and wanted in actual,
                 f"{label} 实际结果与预期不一致")
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", wanted):
            _require(re.search(r"(?<![0-9.])" + re.escape(wanted) + r"(?![0-9.])", actual),
                     f"{label} 数值与预期不一致")
        if wanted == "通过":
            _require(not re.search(r"(?:未|不|没有)通过", actual), f"{label} 结果含否定判定")
        passed += 1
    _require(type(report.get("probes_passed")) is int and report["probes_passed"] == passed
             and report.get("passed") is (not failures), "浏览器汇总与逐项结果不一致")

    covered = [ref for ref in ids if ref in tested and ref not in failed]
    missing = [ref for ref in ids if ref not in covered]
    status = "failed" if failures else "incomplete" if missing or rejected else "passed"
    title = {"failed": "浏览器实测失败", "incomplete": "交互证据不足", "passed": "浏览器用例通过"}[status]
    summary = f"{title} · 交互通过 {passed}/{len(probes)} · 需求覆盖 {len(covered)}/{len(ids)}"
    if rejected:
        summary += f" · {rejected} 条用例格式不符或超出容量，需补验"
    binding = json.dumps([state.get("id"), spec, plan, state.get("spec_hash")], sort_keys=True,
                         ensure_ascii=False, separators=(",", ":"))
    return dict(status=status, summary=summary, covered=covered, missing=missing, failures=failures,
                binding_sha256=sha256(binding.encode()).hexdigest(),
                manifest_sha256=manifest_sha256, browser=browser, probes_passed=passed, probes_total=len(probes))
