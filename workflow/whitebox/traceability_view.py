"""C01 & C02: Per-requirement 7-link traceability view and uncovered-requirement audit.

- C01: Works on ANY run state (in-progress, failed, blocked, or completed). Clicking any
  requirement or user statement reveals the full 7-step chain:
  1) 用户原话 (user_quote)
  2) 冻结条款 (clause)
  3) 任务 (tasks)
  4) 源码 (sources)
  5) 测试 (tests)
  6) 证据 (evidence)
  7) 最终包摘要 (package)
  Every missing or stale link is explicitly flagged.

- C02: Detects uncovered or empty-mapped user requirement statements (such as Xuesong WB02
  empty mapping `[]`) and classifies every gap cleanly into:
  - `missing_implementation` (缺少实现)
  - `missing_verification` (缺少验证)
  - `ambiguous_phrasing` (表述有歧义)
"""
from __future__ import annotations

import re

CATEGORY_LABELS = {
    "missing_implementation": "缺少实现",
    "missing_verification": "缺少验证",
    "ambiguous_phrasing": "表述有歧义",
    "covered": "已覆盖",
}

_AMBIGUOUS_HINTS = (
    "好用", "美观", "漂亮", "合理", "适当", "尽量", "尽快", "差不多",
    "等等", "之类", "相关功能", "常见功能", "优化体验", "体验好", "更流畅",
    "合适", "完善", "简洁大方", "高级感",
)
_CONCRETE_HINTS = (
    "必须", "禁止", "不能", "只能", "仅", "拦截", "拒绝", "取消", "审批", "刷新",
    "并发", "回滚", "审计", "登录", "退出", "隔离", "导出", "查询", "筛选",
    "下钻", "对账", "重启", "预算", "余额", "预约", "号源", "时段", "超额",
)


def is_ambiguous_statement(statement: str) -> tuple[bool, str]:
    """Identify vague, non-testable requirement wording lacking concrete observable rules."""
    text = (statement or "").strip()
    if len(text) < 4:
        return True, "需求表述过短，缺少具体角色、动作与可核验结果。"
    matched_vague = [w for w in _AMBIGUOUS_HINTS if w in text]
    has_concrete = any(w in text for w in _CONCRETE_HINTS) or bool(re.search(r"\d", text))
    if matched_vague and not has_concrete:
        return True, f"包含模糊措辞（{'、'.join(matched_vague[:3])}），未明确角色、触发条件或可量化的验收标准。"
    if re.search(r"(?:或者|或|也许|可能).{0,6}(?:支持|处理|展示)", text) and not has_concrete:
        return True, "包含未定边界的选择性表述，尚未明确最终必须实现的规则。"
    return False, ""


def _split_user_statements(state: dict) -> list[str]:
    arch = state.get("architecture") or {}
    acceptance = arch.get("acceptance")
    if isinstance(acceptance, list) and any(isinstance(x, str) and x.strip() for x in acceptance):
        return [str(x).strip() for x in acceptance if isinstance(x, str) and x.strip()]
    mapping = (state.get("spec") or {}).get("mapping") or (state.get("meeting") or {}).get("mapping") or []
    if isinstance(mapping, list) and mapping and isinstance(mapping[0], dict):
        items = [str(m.get("expectation") or "").strip() for m in mapping if m.get("expectation")]
        if items:
            return items
    idea = str((state.get("intake") or {}).get("idea") or state.get("idea") or "").strip()
    if not idea:
        return []
    parts = [s.strip(" -•*0123456789.、\t") for s in re.split(r"[。\n；;]+", idea)]
    return [p for p in parts if len(p) >= 4]


def _extract_mapping_pairs(state: dict, statements: list[str], mapping_override=None) -> list[tuple[str, list[str]]]:
    raw = mapping_override
    if raw is None:
        raw = (state.get("spec") or {}).get("mapping")
    if raw is None:
        raw = (state.get("meeting") or {}).get("mapping")
    pairs = []
    if isinstance(raw, list) and raw:
        if isinstance(raw[0], dict):
            for entry in raw:
                exp = str(entry.get("expectation") or "").strip()
                contracts = [str(c) for c in (entry.get("contracts") or []) if isinstance(c, str) and c.strip()]
                if exp:
                    pairs.append((exp, contracts))
            if pairs:
                return pairs
        elif isinstance(raw[0], list):
            for idx, stmt in enumerate(statements):
                row = raw[idx] if idx < len(raw) else []
                contracts = [str(c) for c in row if isinstance(c, str) and c.strip()] if isinstance(row, list) else []
                pairs.append((stmt, contracts))
            return pairs
    # Fallback: match statements against spec requirements by keyword overlap
    reqs = (state.get("spec") or {}).get("requirements") or []
    for stmt in statements:
        hits = []
        for req in reqs:
            rid = str(req.get("id") or "")
            hay = f"{req.get('title', '')} {req.get('acceptance', '')}"
            if rid and (stmt in hay or any(tok in hay for tok in re.findall(r"[\u4e00-\u9fff]{2,}", stmt)[:3])):
                hits.append(rid)
        pairs.append((stmt, hits))
    return pairs


def _collect_requirement_links(state: dict) -> tuple[list[dict], dict[str, dict]]:
    """Build C01 7-link trace rows and a quick status map keyed by requirement ID."""
    spec = state.get("spec") or {}
    reqs = spec.get("requirements") or (state.get("intake") or {}).get("requirements") or []
    contracts_book = state.get("contracts") or {}
    layers = {layer.get("key"): layer for layer in (contracts_book.get("layers") or []) if isinstance(layer, dict)}
    req_layer_sha = (layers.get("requirements") or {}).get("sha256")
    contract_trace = {row.get("id"): row for row in (contracts_book.get("trace") or []) if isinstance(row, dict)}

    work_plan = state.get("work_plan") or (state.get("plan") or {}).get("tasks") or []
    artifacts = state.get("artifacts") or []
    solution_files = [
        {"id": a.get("id"), "path": a.get("path"), "sha256": a.get("sha256"), "node": a.get("node")}
        for a in artifacts
        if isinstance(a.get("path"), str) and a["path"].startswith("solution/")
    ]
    # Keep latest version per path
    latest_solution = {}
    for sf in solution_files:
        latest_solution[sf["path"]] = sf
    solution_list = list(latest_solution.values())

    checks = state.get("checks") or []
    test_summary = state.get("test_summary") or {}
    defects = state.get("defects") or []
    package = state.get("package") or {}
    nodes_by_id = {n.get("id"): n for n in (state.get("nodes") or []) if isinstance(n, dict)}

    statements = _split_user_statements(state)
    pairs = _extract_mapping_pairs(state, statements)
    quotes_by_rid: dict[str, list[str]] = {}
    for stmt, rids in pairs:
        for rid in rids:
            quotes_by_rid.setdefault(rid, []).append(stmt)

    # Also build requirement list if spec not frozen yet but statements exist
    if not reqs and statements:
        reqs = [{"id": f"U{i}", "title": stmt[:36], "acceptance": "", "_unfrozen": True}
                for i, stmt in enumerate(statements, 1)]

    rows = []
    by_rid = {}
    for req in reqs:
        rid = str(req.get("id") or "")
        unfrozen = bool(req.get("_unfrozen"))
        # 1. User quote (用户原话)
        matched_quotes = quotes_by_rid.get(rid, [])
        if not matched_quotes and unfrozen:
            matched_quotes = [req.get("title", "")]
        if not matched_quotes and state.get("idea"):
            matched_quotes = [str(state["idea"]).strip()[:140]]
            quote_inferred = True
        else:
            quote_inferred = False
        user_quote_link = {
            "present": bool(matched_quotes),
            "quotes": matched_quotes,
            "inferred": quote_inferred,
            "missing_reason": "" if matched_quotes else "未关联到具体用户原话",
        }

        # 2. Frozen clause (冻结条款)
        clause_present = (not unfrozen) and bool(req.get("acceptance"))
        clause_link = {
            "present": clause_present,
            "id": rid,
            "title": req.get("title", ""),
            "acceptance": req.get("acceptance", ""),
            "frozen_sha256": req_layer_sha,
            "missing_reason": "" if clause_present else "WB03 尚未冻结该需求验收条款",
        }

        # 3. Tasks (任务)
        linked_tasks = []
        for t in work_plan:
            if rid in (t.get("requirement_ids") or []):
                linked_tasks.append({
                    "id": t.get("id"),
                    "title": t.get("title"),
                    "role": t.get("role") or t.get("owner") or "",
                    "depends_on": list(t.get("depends_on") or []),
                    "status": t.get("status") or (nodes_by_id.get("coding", {}).get("status") or "pending"),
                })
        tasks_link = {
            "present": bool(linked_tasks),
            "items": linked_tasks,
            "missing_reason": "" if linked_tasks else "尚未在 WB04 分配承接任务",
        }

        # 4. Source files (源码)
        task_paths = {t.get("path") for t in work_plan if rid in (t.get("requirement_ids") or []) and t.get("path")}
        if task_paths:
            matched_sources = [sf for sf in solution_list if any(sf["path"].endswith(p) for p in task_paths)]
            if not matched_sources:
                matched_sources = solution_list
        else:
            matched_sources = solution_list if linked_tasks else []
        sources_link = {
            "present": bool(matched_sources),
            "items": matched_sources,
            "missing_reason": "" if matched_sources else "WB06 尚未产出关联源码文件",
        }

        # 5. Tests (测试)
        test_items = []
        for stage_key, node_name in (("api", "api_test"), ("e2e", "e2e_test")):
            report = test_summary.get(stage_key) or {}
            assertions = (report.get("evidence_by_id") or {}).get(rid) or []
            if assertions:
                test_items.append({
                    "node": node_name,
                    "passed": bool(report.get("passed")),
                    "assertions": list(assertions),
                })
        for chk in checks:
            ckey = str(chk.get("key") or "")
            if ckey in (f"dom_{rid}", f"evidence_{rid}") or (rid and rid in str(chk.get("detail") or "")):
                test_items.append({
                    "node": chk.get("node"),
                    "id": chk.get("id"),
                    "label": chk.get("label"),
                    "passed": bool(chk.get("passed")),
                    "detail": chk.get("detail", ""),
                })
        tests_passed = bool(test_items) and all(item.get("passed") is True for item in test_items)
        tests_link = {
            "present": bool(test_items),
            "passed": tests_passed,
            "items": test_items,
            "missing_reason": "" if tests_passed else ("测试存在失败项" if test_items else "缺少针对该条款的自动测试记录"),
        }

        # 6. Evidence (证据)
        ev_items = list((contract_trace.get(rid) or {}).get("evidence") or [])
        linked_defects = [
            {
                "id": d.get("id"),
                "title": d.get("title"),
                "status": d.get("status"),
                "evidence": d.get("evidence") or (d.get("verification") or {}).get("evidence")
                if isinstance(d.get("verification"), dict) else d.get("evidence"),
            }
            for d in defects
            if d.get("requirement_id") == rid or (rid and rid in str(d.get("acceptance") or ""))
        ]
        has_current = any(e.get("current") is True for e in ev_items)
        stale = (not has_current) and any(e.get("current") is False for e in ev_items)
        open_defects = [d for d in linked_defects if d.get("status") != "closed"]
        has_evidence = (has_current or (not ev_items and tests_passed)) and not stale and not open_defects
        ev_reason = ""
        if open_defects:
            ev_reason = f"存在 {len(open_defects)} 条待核销缺陷"
        elif stale:
            ev_reason = "已有证据对应旧版源码，当前版本需重新核验"
        elif not ev_items and not tests_passed:
            ev_reason = "尚未生成可核验的实测证据"
        evidence_link = {
            "present": has_evidence,
            "stale": stale,
            "items": ev_items,
            "defects": linked_defects,
            "missing_reason": ev_reason,
        }

        # 7. Final package digest (最终包摘要)
        pkg_present = bool(package.get("verified") and package.get("sha256"))
        package_link = {
            "present": pkg_present,
            "filename": package.get("filename"),
            "sha256": package.get("sha256"),
            "verified": bool(package.get("verified")),
            "cold_start_passed": bool((package.get("cold_start") or {}).get("passed")),
            "missing_reason": "" if pkg_present else "尚未完成 WB10 封包与冷启动复验",
        }

        missing_links = []
        for label, link_obj in (
            ("用户原话", user_quote_link),
            ("冻结条款", clause_link),
            ("任务", tasks_link),
            ("源码", sources_link),
            ("测试", tests_link),
            ("证据", evidence_link),
            ("最终包摘要", package_link),
        ):
            if not link_obj.get("present") or (label == "测试" and not link_obj.get("passed")):
                missing_links.append(label)

        row_status = "complete" if not missing_links else (
            "failed" if (test_items and not tests_passed) or open_defects else "incomplete"
        )
        row = {
            "id": rid,
            "title": req.get("title", ""),
            "acceptance": req.get("acceptance", ""),
            "status": row_status,
            "complete": len(missing_links) == 0,
            "missing_links": missing_links,
            "chain": {
                "user_quote": user_quote_link,
                "clause": clause_link,
                "tasks": tasks_link,
                "sources": sources_link,
                "tests": tests_link,
                "evidence": evidence_link,
                "package": package_link,
            },
        }
        rows.append(row)
        by_rid[rid] = row
    return rows, by_rid


def analyze_requirement_coverage(
    state: dict,
    *,
    acceptance_override: list[str] | None = None,
    mapping_override=None,
) -> dict:
    """C02: Audit every user requirement statement and distinguish missing_implementation,
    missing_verification, and ambiguous_phrasing (including WB02 empty mapping `[]`).
    """
    statements = (
        [str(s).strip() for s in acceptance_override if isinstance(s, str) and str(s).strip()]
        if acceptance_override is not None
        else _split_user_statements(state)
    )
    pairs = _extract_mapping_pairs(state, statements, mapping_override=mapping_override)
    _, by_rid = _collect_requirement_links(state)

    items = []
    counts = {
        "missing_implementation": 0,
        "missing_verification": 0,
        "ambiguous_phrasing": 0,
        "covered": 0,
    }
    for idx, (stmt, mapped_ids) in enumerate(pairs, 1):
        ambiguous, amb_reason = is_ambiguous_statement(stmt)
        if not mapped_ids:
            if ambiguous:
                cat = "ambiguous_phrasing"
                reason = f"WB02 映射为空且表述模糊：{amb_reason}"
                suggestion = "请先将模糊表述改写为可观测、可核验的具体业务规则，再重新映射。"
            else:
                cat = "missing_implementation"
                reason = "WB02 映射为空数组 []，当前方案尚未将该用户需求关联到任何实现契约（R1–R4）。"
                suggestion = "请补充对应实现模块并在冻结规格中绑定验收条款。"
        else:
            linked_rows = [by_rid[rid] for rid in mapped_ids if rid in by_rid]
            has_impl = bool(linked_rows) and all(
                r["chain"]["tasks"]["present"] or r["chain"]["sources"]["present"]
                for r in linked_rows
            )
            has_verif = bool(linked_rows) and all(
                r["chain"]["tests"]["passed"] and r["chain"]["evidence"]["present"]
                for r in linked_rows
            )
            if ambiguous and not has_verif:
                cat = "ambiguous_phrasing"
                reason = f"已关联 {'、'.join(mapped_ids)}，但原话存在歧义：{amb_reason}"
                suggestion = "请明确具体角色、边界条件与预期结果，避免测试口径不一致。"
            elif linked_rows and not has_impl and state.get("stage") not in ("intake", "meeting", "spec"):
                cat = "missing_implementation"
                reason = f"已关联 {'、'.join(mapped_ids)}，但缺少对应的承接任务或实现源码。"
                suggestion = "请在任务编排与编码阶段补齐对应任务与文件。"
            elif linked_rows and not has_verif:
                cat = "missing_verification"
                reason = f"已关联 {'、'.join(mapped_ids)}，但尚缺通过的自动化测试或当前版本实测证据。"
                suggestion = "请运行或补齐针对该条款的接口/浏览器验证并核验证据。"
            else:
                cat = "covered"
                reason = f"已覆盖并关联至 {'、'.join(mapped_ids)}。"
                suggestion = ""

        counts[cat] += 1
        items.append({
            "index": idx,
            "statement": stmt,
            "mapped_ids": list(mapped_ids),
            "category": cat,
            "category_label": CATEGORY_LABELS[cat],
            "covered": cat == "covered",
            "reason": reason,
            "suggestion": suggestion,
        })

    uncovered = [item for item in items if not item["covered"]]
    return {
        "total_statements": len(items),
        "covered_count": counts["covered"],
        "uncovered_count": len(uncovered),
        "counts": {k: counts[k] for k in ("missing_implementation", "missing_verification", "ambiguous_phrasing")},
        "items": items,
        "uncovered": uncovered,
    }


def build_requirement_trace(state: dict) -> dict:
    """Build complete C01+C02 payload usable at any lifecycle stage (including failed runs)."""
    rows, _ = _collect_requirement_links(state)
    # Prefer persisted WB02 coverage audit if WB02 failed with an empty mapping gap
    persisted = state.get("coverage_audit")
    live_audit = analyze_requirement_coverage(state)
    coverage = persisted if (isinstance(persisted, dict) and persisted.get("uncovered_count", 0) > live_audit.get("uncovered_count", 0)) else live_audit
    complete_count = sum(1 for r in rows if r["complete"])
    failed_count = sum(1 for r in rows if r["status"] == "failed")
    return {
        "format_version": 2,
        "run_id": state.get("id"),
        "stage": state.get("stage"),
        "status": state.get("status"),
        "requirements": rows,
        "coverage_audit": coverage,
        "summary": {
            "requirements": len(rows),
            "complete": complete_count,
            "incomplete": len(rows) - complete_count,
            "failed": failed_count,
            "uncovered_statements": coverage["uncovered_count"],
            "package_verified": bool((state.get("package") or {}).get("verified")),
        },
    }
