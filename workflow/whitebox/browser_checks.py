"""Pure data for optional, offline browser verification of the sealed delivery."""
import re

INSTRUCTIONS = (
    "每条 probe 至少一个操作或断言目标必须是本条需求入口或其后代，禁止仅回显刚刚填写的值作为验证。"
    "静态审阅源码，按需求编号列出可手动复现的步骤和预期。返回 cases 字符串数组，每条以 R1 等真实编号开头，"
    "相同场景合并，控制在 32 条内。不要声称运行了网页。"
    "另返回 probes 数组，按职责逐条覆盖可实测的需求，主流程席负责正常路径，异常边界席负责拒绝和恢复，每席至多 32 条。每例从初始页面独立开始，"
    "使用源码中实际存在的可见控件 id，不带 #。操作只用 click、fill、select、check、uncheck，"
    "fill 和 select 的 value 必须是字符串。操作后仅断言一个可见元素的 text 或表单 value 包含指定的非空字符串，"
    "预期值按用户需求独立推算，不要把初始值当成交互结果。无法用这些操作描述的只写入 cases。"
    '示例 {"requirement_id":"R1","steps":[{"op":"fill","id":"amount","value":"25"},'
    '{"op":"click","id":"calculate"}],"expect":{"id":"total","kind":"text","contains":"50.00"}}。'
)


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", value)


def _probe(raw, requirements):
    if not isinstance(raw, dict) or raw.get("requirement_id") not in requirements:
        return
    steps, expect = raw.get("steps"), raw.get("expect")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12 or not isinstance(expect, dict):
        return
    contains = expect.get("contains")
    if (not _identifier(expect.get("id")) or expect.get("kind") not in ("text", "value")
            or not isinstance(contains, str) or not contains.strip() or len(contains) > 1000):
        return
    operations = []
    for step in steps:
        if not isinstance(step, dict) or not _identifier(step.get("id")):
            return
        op, value = step.get("op"), step.get("value")
        if op not in ("click", "fill", "select", "check", "uncheck"):
            return
        item = dict(op=op, id=step["id"])
        if op in ("fill", "select"):
            if not isinstance(value, str) or len(value) > 1000:
                return
            item["value"] = value
        operations.append(item)
    return dict(requirement_id=raw["requirement_id"], steps=operations,
                expect=dict(id=expect["id"], kind=expect["kind"], contains=contains))


def browser_plan(spec, reports):
    requirements = [r["id"] for r in spec["requirements"]]
    probes, rejected = [], 0
    for report in reports:
        group = report.get("probes", [])
        if not isinstance(group, list):
            rejected += 1
            continue
        for raw in group:
            item = _probe(raw, requirements)
            if item is None:
                rejected += 1
            elif item in probes:
                continue
            elif len(probes) >= 64:
                rejected += 1
            else:
                probes.append(item)
    return dict(probes=probes, rejected=rejected)


def cases_for(req_id, groups):
    pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(req_id) + r"(?![A-Za-z0-9_])")
    return [line for group in groups for line in group if pattern.search(line)]
