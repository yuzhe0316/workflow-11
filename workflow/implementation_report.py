"""简洁版实施报告（v2）：说人话。

v1 的问题（用户反馈"看不懂"）：
- 满屏 W01/W02/C-1/REQ-3 内部编号，不查任务表根本不知道指什么
- 「产品角色执行 W01，技术角色执行 W02」——描述流程，不是告诉你做什么
- 七节太散，第四节工作量里塞了 token 数，用户不关心

v2 原则：
1. **一句话总结放最前**：这是什么、做几件事、主要风险是什么
2. **去掉所有内部编号**，只留人话
3. **四节**：要做什么 / 有哪些风险 / 大概多久 / 怎么验收
4. 数字只留用户会关心的（几条功能、几次人工确认），不塞 token

数据仍然全部来自运行记录，缺什么写"未评估"，不编。
"""

from __future__ import annotations

from datetime import datetime


def _text(value, limit=None) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit] if limit else text


def _clean(text: str) -> str:
    """去掉内部编号。

    这些编号对读者毫无意义（"与W03并行时，W04可能…"），一律抹掉，
    并清掉因此留下的空括号和连续标点。宁可句子短一点，也不要留编号。
    """
    import re

    result = str(text or "")
    # 一步到位：所有出现的 字母+数字 编号，不管前后是什么字
    result = re.sub(r"(?<![A-Za-z])(W|REQ|C|A|P|T|D|E|O|K|S|N)-?\d{1,3}(?![\d])", "", result)
    # 删编号后可能变成「与并行时」「、」这种，清理标点残渣
    result = re.sub(r"[（(]\s*[、,，;；\s]*[）)]", "", result)
    result = re.sub(r"[、,，;；]\s*(?=[）)。，、;；])", "", result)
    result = re.sub(r"(?<=[（(])[、,，;；\s]+", "", result)
    result = re.sub(r"^\s*[、,，;；]\s*", "", result)
    result = re.sub(r"\s*[、,，;；]\s*$", "", result)
    # 「与并行时」→「并行时」，避免留下孤立连接词
    result = re.sub(r"^[与和及]\s*", "", result.strip())
    # 模型有时把英文键名写进括号：(conditions)、(reason)、(evidence)
    result = re.sub(r"[（(]\s*(conditions?|reasons?|notes?|evidences?|ids?|status|scope)\s*[）)]",
                    "", result, flags=re.I)
    result = re.sub(r"\s{2,}", " ", result)
    return result.strip(" ，、;；（）()")


def _get(run, kind):
    for artifact in reversed(run.get("artifacts") or []):
        if artifact.get("kind") == kind:
            return artifact
    return None


def _content(run, kind):
    return (_get(run, kind) or {}).get("content") or {}


def _split_constraints(text: str) -> list[str]:
    """把「两周上线；先做 H5；不接支付」拆成三条。"""
    parts = []
    for chunk in str(text or "").replace("；", ";").replace("。", ";").split(";"):
        item = _clean(chunk)
        if item:
            parts.append(item)
    return parts


def build_implementation_report(run) -> dict:
    spec = _content(run, "specification")
    plan = _content(run, "plan")
    brief = _content(run, "brief_baseline") or _content(run, "brief")
    implementation = _content(run, "implementation")
    tests = _content(run, "implementation_test")
    review = _content(run, "implementation_review")

    requirements = spec.get("requirements") or []
    tasks = implementation.get("tasks") or []
    usage = run.get("usage") or {}
    implemented = {task.get("requirement_id") for task in tasks}

    # 只留用户关心的判断：这条需求是不是「准备类」（澄清/评估/审查），
    # 还是「功能类」（能做出点什么）。功能类才是他要的。
    prep_words = ("澄清", "评估", "核对", "审查", "验证", "挑战", "追溯", "输出", "收敛", "清单")
    functions, preparations = [], []
    for row in requirements:
        title = _clean(row.get("title") or "")
        if not title:
            continue
        item = {
            "title": _text(title, 60),
            "acceptance": _text(_clean(row.get("acceptance") or ""), 90),
            "covered": row.get("id") in implemented,
        }
        (preparations if any(word in title for word in prep_words) else functions).append(item)

    # 风险：方案里的 risks + 简报里的 assumptions（assumptions 往往更真实）
    risks = [_text(_clean(r), 90) for r in (plan.get("risks") or []) if _clean(r)]
    for a in (brief.get("assumptions") or []):
        cleaned = _text(_clean(a), 90)
        if cleaned and not any(cleaned[:12] in existing for existing in risks):
            risks.append(cleaned)
    risks = risks[:6]

    constraints = []
    for c in (brief.get("constraints") or []):
        constraints.extend(_split_constraints(c))
    constraints = list(dict.fromkeys(constraints))[:6]

    checks = tests.get("checks") or []
    failed = [item for item in checks if not item.get("passed")]
    human = len([e for e in (run.get("events") or [])
                 if e.get("type") in ("human.approved", "human.returned")])

    # 一句话总结
    title = _text(run.get("title"), 30)
    if functions:
        summary = f"「{title}」拆成 {len(functions)} 项功能"
        if preparations:
            summary += f"、{len(preparations)} 项前期准备"
    elif requirements:
        summary = f"「{title}」拆成 {len(requirements)} 条需求，但都是前期准备，没有具体功能"
    else:
        summary = f"「{title}」还没有产出需求"
    if risks:
        # 风险句只取第一个分句，避免截断出「可能导」这种半句
        first = _clean(risks[0])
        for sep in ("，", ",", "；", ";", "。", "（", "("):
            head, found, _rest = first.partition(sep)
            if found and head.strip():
                first = head.strip()
                break
        first = first[:30].rstrip("。，,;；、的与和及")
        if first:
            summary += f"；主要风险是{first}"
    summary += "。"

    return {
        "title": run.get("title"),
        "summary": summary,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": run.get("status"),
        "constraints": constraints,
        "functions": functions,
        "preparations": preparations,
        "risks": risks,
        "effort": {
            "functions": len(functions),
            "preparations": len(preparations),
            "tasks": len(tasks),
            "human": human,
            "cost": usage.get("estimated_cost_usd"),
            "billed": (usage.get("billed_calls") or 0) > 0,
        },
        "verification": {
            "total": len(checks),
            "passed": len(checks) - len(failed),
            "failed": [
                {"title": _text(_clean(item.get("requirement_id") or ""), 40),
                 "check": _text(_clean(item.get("check") or ""), 50)}
                for item in failed
            ],
            "blockers": [_text(_clean(b), 90) for b in (review.get("blockers") or [])],
        },
    }


def report_markdown(run) -> str:
    data = build_implementation_report(run)
    lines = []
    add = lines.append

    add(f"# {data['title']} · 实施报告")
    add("")
    # 一句话总结放最前——用户最先要的是这个
    add(f"**{data['summary']}**")
    add("")
    if data["constraints"]:
        add("**已明确的限制**：" + "；".join(data["constraints"]))
        add("")

    # ---- 一、要做什么
    add("## 一、要做什么")
    add("")
    if data["functions"]:
        for index, item in enumerate(data["functions"], 1):
            mark = "" if item["covered"] else "（未安排实现）"
            add(f"{index}. **{item['title']}**{mark}")
            if item["acceptance"]:
                add(f"   验收：{item['acceptance']}")
    elif data["preparations"]:
        add("没有具体功能，只有前期准备事项（澄清、评估、审查）。")
        add("")
        add("> 这说明输入的需求太笼统，系统只能先安排「把需求问清楚」，还没到「做什么」。")
        add("> 想拿到功能清单，在输入里直接写清楚：给谁用、要哪些功能。")
    else:
        add("（还没有产出需求）")

    if data["preparations"] and data["functions"]:
        add("")
        add("**前期准备**（这些不产出功能，只是把需求问清楚）：")
        for item in data["preparations"]:
            add(f"- {item['title']}")
    add("")

    # ---- 二、风险
    add("## 二、要注意什么")
    add("")
    if data["risks"]:
        for item in data["risks"]:
            add(f"- {item}")
    else:
        add("（没有登记风险）")
    add("")

    # ---- 三、要多久
    effort = data["effort"]
    add("## 三、大概要多久")
    add("")
    if effort["functions"]:
        add(f"{effort['functions']} 项功能要做，"
            + (f"{effort['preparations']} 项前期准备，" if effort["preparations"] else "")
            + f"拆成 {effort['tasks']} 个实现任务，需要 {effort['human']} 次人工确认。")
    else:
        add(f"目前只有 {effort['preparations']} 项前期准备，还没有可估算的功能工作量。")
    if effort["billed"] and effort["cost"] is not None:
        add("")
        add(f"（本次生成消耗模型费用约 ${effort['cost']:.4f}）")
    add("")

    # ---- 四、怎么算做完
    verify = data["verification"]
    add("## 四、怎么算做完")
    add("")
    if verify["total"]:
        add(f"验收检查 {verify['passed']}/{verify['total']} 通过。")
    else:
        add("（还没有执行验收检查）")
    if verify["failed"]:
        add("")
        add("**没有通过的**：")
        for item in verify["failed"]:
            add(f"- {item['title'] or '某项'}：{item['check']}")
    if verify["blockers"]:
        add("")
        add("**被挡住的原因**：")
        for item in verify["blockers"]:
            add(f"- {item}")
    add("")
    return "\n".join(lines)
