"""白盒流水线的确定性内容生成器。

这里生成的是**可核验的工程产物**：需求基线、设计规格、任务 DAG、
测试计划、风险矩阵，以及一个真实可运行的 Python「需求看板」项目。
所有内容都只依赖运行输入，不联网，保证演示模式与自动化验收可重复。
"""

from __future__ import annotations

import json
import re


def topic(idea: str) -> str:
    """从需求原文里取一个短标题，保留原意但避免整段文字进标题。"""
    text = " ".join(str(idea or "").split())
    if not text:
        return "离线需求看板"
    text = re.split(r"[。！？；\n]", text, maxsplit=1)[0].strip()
    return text[:30] or "离线需求看板"


def requirements(idea: str) -> list[dict]:
    """四条可测试的规格需求，后续任务、接口、E2E 都围绕它们展开。"""
    subject = topic(idea)
    return [
        {
            "id": "R1",
            "title": "录入需求并校验必填字段",
            "description": f"为「{subject}」录入需求标题、优先级和验收条件。",
            "acceptance": "标题为空、超过 120 字或优先级非法时拒绝保存并给出明确提示；合法输入返回 REQ-xxx 编号。",
            "priority": "high",
            "source": "meeting",
        },
        {
            "id": "R2",
            "title": "查询与筛选需求列表",
            "description": "按状态、优先级筛选需求，结果按编号稳定排序。",
            "acceptance": "无筛选时返回全部；按状态或优先级筛选时只返回匹配项，且不改变原数据。",
            "priority": "high",
            "source": "meeting",
        },
        {
            "id": "R3",
            "title": "更新需求状态并记录时间",
            "description": "支持待办、进行中、已完成三种状态流转。",
            "acceptance": "合法状态更新成功并刷新 updated_at；非法状态被拒绝；不存在的编号返回错误。",
            "priority": "medium",
            "source": "meeting",
        },
        {
            "id": "R4",
            "title": "统计需求数量与优先级分布",
            "description": "输出总数、按状态计数和按优先级计数。",
            "acceptance": "统计结果与当前条目一致；空看板返回全 0；删除条目后统计立即更新。",
            "priority": "medium",
            "source": "spec",
        },
    ]


def intake_baseline(idea: str) -> dict:
    subject = topic(idea)
    reqs = requirements(idea)
    return {
        "title": subject,
        "idea": str(idea or "").strip(),
        "goal": f"交付一个可运行、可测试的「{subject}」最小产品骨架。",
        "constraints": [
            "只使用 Python 标准库，离线可运行",
            "核心逻辑与 CLI 分离，便于单元测试",
            "所有需求必须有可执行的验收条件",
        ],
        "assumptions": [
            "首版用 Python 标准库 SQLite 持久化，不引入外部服务",
            "用户通过命令行使用核心能力，每次调用都能读写同一数据库",
            "权限与多人协作列入下一迭代，不影响离线可运行与小范围交付",
        ],
        "requirements": reqs,
        "status": "frozen",
    }


def spec_data(idea: str) -> dict:
    subject = topic(idea)
    reqs = requirements(idea)
    return {
        "title": f"{subject} · 设计规格",
        "summary": "采用「领域核心 + SQLite 持久化 + CLI 适配 + 自动化测试」四层结构，交付重启后仍可用的离线产品。",
        "requirements": reqs,
        "architecture": {
            "style": "分层单体（Core → SQLite → CLI → Tests）",
            "components": [
                {"name": "reqboard.core", "responsibility": "需求实体、校验、状态流转、统计与 SQLite 持久化"},
                {"name": "reqboard.cli", "responsibility": "命令行入口，通过 --db 绑定数据库并把动作转成核心调用"},
                {"name": "tests", "responsibility": "单元、接口契约、跨进程持久化与端到端验收"},
            ],
            "decisions": [
                "核心层不依赖 argparse 或标准输出，便于直接测试",
                "每条写操作提交 SQLite 事务，进程退出后数据仍在",
                "非法输入统一抛 RequirementError，CLI 转成退出码 2",
                "排序固定按编号，避免测试受插入顺序影响",
            ],
        },
        "data_model": {
            "entity": "Requirement",
            "fields": [
                {"name": "id", "type": "str", "rule": "REQ-001 起递增"},
                {"name": "title", "type": "str", "rule": "1..120 字，去除首尾空白"},
                {"name": "priority", "type": "str", "rule": "low / medium / high / critical"},
                {"name": "status", "type": "str", "rule": "todo / in_progress / done"},
                {"name": "acceptance", "type": "str", "rule": "0..500 字"},
                {"name": "created_at", "type": "str", "rule": "UTC ISO 时间"},
                {"name": "updated_at", "type": "str", "rule": "状态变化时刷新"},
            ],
        },
        "api": [
            {"name": "add", "signature": "add(title, priority='medium', acceptance='') -> Requirement", "error": "RequirementError"},
            {"name": "list", "signature": "list(status=None, priority=None) -> list[Requirement]", "error": "RequirementError"},
            {"name": "update_status", "signature": "update_status(requirement_id, status) -> Requirement", "error": "RequirementError"},
            {"name": "stats", "signature": "stats() -> dict", "error": "无"},
            {"name": "remove", "signature": "remove(requirement_id) -> Requirement", "error": "RequirementError"},
        ],
        "quality": {
            "unit_tests": "覆盖校验、筛选、状态、统计与删除。",
            "api_tests": "锁定公开方法的输入输出契约与错误类型。",
            "e2e_tests": "通过 CLI 跑通录入 → 列表 → 完成 → 统计。",
        },
    }


def spec_markdown(spec: dict) -> str:
    req_lines = "\n".join(
        f"| {item['id']} | {item['title']} | {item['priority']} | {item['acceptance']} |"
        for item in spec["requirements"]
    )
    api_lines = "\n".join(
        f"- `{item['signature']}` — 错误：{item['error']}" for item in spec["api"]
    )
    components = "\n".join(
        f"- **{item['name']}**：{item['responsibility']}" for item in spec["architecture"]["components"]
    )
    fields = "\n".join(
        f"- `{item['name']}` ({item['type']})：{item['rule']}" for item in spec["data_model"]["fields"]
    )
    return f"""# {spec['title']}

## 1. 目标与范围
{spec['summary']}

## 2. 需求规格
| 编号 | 需求 | 优先级 | 验收条件 |
| --- | --- | --- | --- |
{req_lines}

## 3. 架构设计
架构风格：{spec['architecture']['style']}

{components}

关键决策：
""" + "\n".join(f"- {item}" for item in spec["architecture"]["decisions"]) + f"""

## 4. 数据模型
实体：`{spec['data_model']['entity']}`

{fields}

## 5. 服务接口契约
{api_lines}

## 6. 质量策略
- 单元测试：{spec['quality']['unit_tests']}
- 接口测试：{spec['quality']['api_tests']}
- 端到端：{spec['quality']['e2e_tests']}
"""


def plan_tasks(spec: dict) -> list[dict]:
    return [
        {
            "id": "T1",
            "title": "实现 Requirement 实体与 RequirementBoard 核心",
            "role": "backend",
            "difficulty": "high",
            "tier": "strong",
            "depends_on": [],
            "estimate_hours": 4.0,
            "requirement_ids": ["R1", "R2", "R3", "R4"],
        },
        {
            "id": "T2",
            "title": "实现命令行适配层与 JSON 输出",
            "role": "frontend",
            "difficulty": "medium",
            "tier": "balanced",
            "depends_on": ["T1"],
            "estimate_hours": 2.5,
            "requirement_ids": ["R1", "R2", "R3", "R4"],
        },
        {
            "id": "T3",
            "title": "编写并运行核心单元测试",
            "role": "qa",
            "difficulty": "medium",
            "tier": "balanced",
            "depends_on": ["T1"],
            "estimate_hours": 2.0,
            "requirement_ids": ["R1", "R2", "R3", "R4"],
        },
        {
            "id": "T4",
            "title": "锁定接口契约测试与错误语义",
            "role": "qa",
            "difficulty": "medium",
            "tier": "balanced",
            "depends_on": ["T1"],
            "estimate_hours": 1.5,
            "requirement_ids": ["R1", "R3"],
        },
        {
            "id": "T5",
            "title": "编写 CLI 端到端验收脚本",
            "role": "qa",
            "difficulty": "high",
            "tier": "strong",
            "depends_on": ["T2", "T3"],
            "estimate_hours": 2.5,
            "requirement_ids": ["R1", "R2", "R3", "R4"],
        },
        {
            "id": "T6",
            "title": "质量审查、打包与冷启动复验",
            "role": "review",
            "difficulty": "high",
            "tier": "strong",
            "depends_on": ["T3", "T4", "T5"],
            "estimate_hours": 3.0,
            "requirement_ids": ["R1", "R2", "R3", "R4"],
        },
    ]


def critical_path(tasks: list[dict]) -> list[str]:
    """按估算工时计算 DAG 关键路径；任务图来自本模块，保证无环。"""
    by_id = {task["id"]: task for task in tasks}
    memo: dict[str, tuple[float, list[str]]] = {}
    visiting: set[str] = set()

    def longest(task_id: str) -> tuple[float, list[str]]:
        if task_id in memo:
            return memo[task_id]
        if task_id in visiting:
            raise ValueError("任务图存在环")
        visiting.add(task_id)
        task = by_id[task_id]
        best_hours = 0.0
        best_path: list[str] = []
        for dep in task.get("depends_on", []):
            hours, path = longest(dep)
            if hours > best_hours:
                best_hours, best_path = hours, path
        visiting.discard(task_id)
        memo[task_id] = (best_hours + float(task["estimate_hours"]), [*best_path, task_id])
        return memo[task_id]

    return max((longest(task_id) for task_id in by_id), key=lambda item: item[0])[1]


def plan_markdown(tasks: list[dict], path: list[str], total_hours: float) -> str:
    rows = "\n".join(
        f"| {task['id']} | {task['title']} | {task['role']} | {task['estimate_hours']:.1f}h | "
        f"{'、'.join(task['depends_on']) or '无'} | {task['difficulty']} |"
        for task in tasks
    )
    return f"""# 任务编排

## WBS
| 任务 | 内容 | 角色 | 估算 | 前置 | 难度 |
| --- | --- | --- | --- | --- | --- |
{rows}

## 关键路径
{' → '.join(path)}

总估算：{total_hours:.1f} 人时；关键路径决定最短交付周期。

## 覆盖检查
每条规格需求（R1–R4）都至少被一个实现任务和一个测试任务覆盖。
"""


def test_plan(spec: dict) -> dict:
    return {
        "strategy": "测试左移：设计评审阶段先锁定单元、接口、E2E 三层用例，编码后逐层执行。",
        "suites": [
            {
                "id": "UT",
                "name": "单元测试",
                "target": "reqboard.core",
                "cases": [
                    "新增需求返回递增编号与默认状态",
                    "空标题、超长标题、非法优先级被拒绝",
                    "按状态与优先级筛选且稳定排序",
                    "状态更新刷新 updated_at，非法状态被拒绝",
                    "统计随新增/删除实时变化",
                ],
            },
            {
                "id": "API",
                "name": "接口契约测试",
                "target": "RequirementBoard 公开方法",
                "cases": [
                    "add 返回完整字段",
                    "list 返回列表且不暴露内部引用",
                    "update_status 返回更新后的实体",
                    "stats 返回 total / by_status / by_priority",
                    "不存在的编号统一抛 RequirementError",
                ],
            },
            {
                "id": "E2E",
                "name": "端到端集成验收",
                "target": "reqboard.cli",
                "cases": [
                    "CLI add 输出合法 JSON 并生成 REQ-001",
                    "CLI list --status todo 只返回待办项",
                    "CLI done 把需求置为已完成",
                    "CLI stats 汇总数量与状态分布",
                ],
            },
        ],
        "entry_criteria": ["设计规格已冻结", "任务 DAG 无环且覆盖全部需求"],
        "exit_criteria": ["所有层级用例通过", "无阻塞级缺陷", "ZIP 冷启动复验通过"],
    }


def rmmm() -> list[dict]:
    return [
        {
            "id": "RISK-1",
            "risk": "输入字段缺少校验导致脏数据进入看板",
            "probability": "中",
            "impact": "高",
            "mitigation": "核心层集中校验，空标题/非法枚举直接拒绝；单元测试覆盖。",
            "owner": "backend",
            "trigger": "测试出现非法输入被接受",
        },
        {
            "id": "RISK-2",
            "risk": "CLI 与核心层耦合，端到端场景难以稳定复现",
            "probability": "中",
            "impact": "中",
            "mitigation": "CLI 仅做参数解析与 JSON 输出，业务逻辑全部下沉到 core。",
            "owner": "frontend",
            "trigger": "CLI 测试需要 monkey patch 内部函数",
        },
        {
            "id": "RISK-3",
            "risk": "Windows 与 Linux 路径/编码差异导致测试失败",
            "probability": "中",
            "impact": "中",
            "mitigation": "统一 pathlib、UTF-8 输出与绝对路径；ZIP 冷启动跨目录复验。",
            "owner": "qa",
            "trigger": "冷启动阶段出现 ImportError 或编码错误",
        },
        {
            "id": "RISK-4",
            "risk": "交付包遗漏源码或报告，验收无法复现",
            "probability": "低",
            "impact": "高",
            "mitigation": "生成 MANIFEST.sha256，解压到临时目录后重新跑完整测试。",
            "owner": "release",
            "trigger": "清单文件数与 ZIP 内容不一致",
        },
    ]


def test_plan_markdown(plan: dict) -> str:
    lines = []
    for suite in plan["suites"]:
        lines.append(f"### {suite['id']} · {suite['name']}")
        lines.append(f"对象：{suite['target']}")
        lines.extend(f"- {case}" for case in suite["cases"])
        lines.append("")
    return f"""# 前置测试计划

{plan['strategy']}

## 准入 / 准出
- 准入：{'；'.join(plan['entry_criteria'])}
- 准出：{'；'.join(plan['exit_criteria'])}

## 测试套件
""" + "\n".join(lines)


def rmmm_markdown(risks: list[dict]) -> str:
    rows = "\n".join(
        f"| {item['id']} | {item['risk']} | {item['probability']} | {item['impact']} | {item['mitigation']} | {item['owner']} |"
        for item in risks
    )
    return f"""# RMMM 风险矩阵

| 编号 | 风险 | 概率 | 影响 | 缓解措施 | 负责人 |
| --- | --- | --- | --- | --- | --- |
{rows}

## 跟踪方式
每个风险都有触发条件；编码、测试、审查节点分别核对一次，发布前确认无未缓解的高影响风险。
"""


def review_opinions(spec: dict) -> list[dict]:
    return [
        {
            "seat": "product",
            "label": "产品席",
            "verdict": "changes_requested",
            "summary": "四条需求覆盖录入、查询、状态与统计，验收条件可执行；但使用文档缺退出码说明。",
            "findings": ["DF-01：CLI 退出码约定没有写进 README，排障成本高。"],
        },
        {
            "seat": "technology",
            "label": "技术席",
            "verdict": "changes_requested",
            "summary": "分层结构清晰，标准库即可运行；但重复完成会刷新 updated_at，破坏幂等语义。",
            "findings": ["DF-02：状态未变化时不应改写更新时间。"],
        },
        {
            "seat": "security",
            "label": "安全席",
            "verdict": "changes_requested",
            "summary": "输入校验覆盖标题、优先级、状态与长度；但幂等与组合筛选缺少回归断言。",
            "findings": ["DF-03：需要新增缺陷回归测试，防止返修后再次退化。"],
        },
    ]


def review_defects() -> list[dict]:
    """WB09 的混合缺陷台账：文档、代码、测试各一条，逐条返修与独立核销。"""
    return [
        {
            "id": "DF-01",
            "severity": "minor",
            "type": "documentation",
            "seat": "product",
            "title": "CLI 退出码约定没有写进使用文档",
            "location": "README.md",
            "detail": "README 只有使用与测试命令，排障人员无法从文档判断退出码 2 的含义。",
            "acceptance": "README 增加「退出码」章节，明确 0 成功、2 参数或业务错误。",
            "blocking": False,
            "fix": {
                "kind": "append",
                "path": "README.md",
                "description": "只追加退出码章节，不重写整份文档",
                "marker": "## 退出码",
                "content": "\n## 退出码\n\n- `0`：命令执行成功。\n- `2`：参数校验失败或业务错误，错误信息写入 stderr。\n",
            },
            "verify": {
                "kind": "file_contains",
                "path": "README.md",
                "needle": "## 退出码",
                "description": "README 已包含退出码章节",
            },
        },
        {
            "id": "DF-02",
            "severity": "major",
            "type": "code",
            "seat": "technology",
            "title": "重复完成同一需求会无意义刷新 updated_at",
            "location": "reqboard/core.py",
            "detail": "对已经是 done 的需求再次执行 done，仍会改写 updated_at，破坏幂等语义。",
            "acceptance": "update_status 只在状态真正变化时刷新 updated_at。",
            "blocking": True,
            "fix": {
                "kind": "replace",
                "path": "reqboard/core.py",
                "description": "只在状态变化时刷新更新时间",
                "old": "        item = self.get(requirement_id)\n        item.status = status\n        item.updated_at = _now()\n        self.conn.execute(\n            \"UPDATE requirements SET status=?, updated_at=? WHERE id=?\",\n            (item.status, item.updated_at, requirement_id),\n        )",
                "new": "        item = self.get(requirement_id)\n        if item.status != status:\n            item.status = status\n            item.updated_at = _now()\n            self.conn.execute(\n                \"UPDATE requirements SET status=?, updated_at=? WHERE id=?\",\n                (item.status, item.updated_at, requirement_id),\n            )",
            },
            "verify": {
                "kind": "file_contains",
                "path": "reqboard/core.py",
                "needle": "if item.status != status:",
                "description": "核心更新逻辑已加入幂等保护",
            },
        },
        {
            "id": "DF-03",
            "severity": "major",
            "type": "test",
            "seat": "security",
            "title": "重复完成与组合筛选缺少回归断言",
            "location": "tests/test_rework.py",
            "detail": "现有测试没有锁定幂等更新，也没有覆盖状态 + 优先级组合筛选。",
            "acceptance": "新增 test_rework.py，包含幂等更新与组合筛选两个用例并通过。",
            "blocking": True,
            "fix": {
                "kind": "create",
                "path": "tests/test_rework.py",
                "description": "新增缺陷回归测试文件，不修改既有测试",
                "content": TEST_REWORK_PY,
            },
            "verify": {
                "kind": "test",
                "path": "tests/test_rework.py",
                "pattern": "test_rework.py",
                "minimum": 2,
                "description": "缺陷回归测试至少 2 个用例通过",
            },
        },
    ]


def defects_markdown(defects: list[dict]) -> str:
    rows = []
    for defect in defects:
        status = "已核销" if defect.get("status") == "closed" else "待处理"
        fix_agent = defect.get("fix_agent_id") or "—"
        verify_agent = defect.get("verify_agent_id") or "—"
        evidence = (defect.get("verification") or {}).get("evidence") or "尚无验证证据"
        rows.append(
            f"| {defect['id']} | {defect['severity']} | {defect['type']} | {defect['title']} | "
            f"{status} | {fix_agent} | {verify_agent} | {evidence} |"
        )
    closed = sum(1 for item in defects if item.get("status") == "closed")
    return f"""# 混合缺陷逐条核销台账

- 缺陷总数：{len(defects)}
- 已核销：{closed}
- 未关闭：{len(defects) - closed}

| 编号 | 级别 | 类型 | 缺陷 | 状态 | 返修 Agent | 核销 Agent | 核销证据 |
| --- | --- | --- | --- | --- | --- | --- | --- |
""" + "\n".join(rows) + """

## 返修原则
1. 一条缺陷一个最小补丁，不做整包回退。
2. 由项目执行器返修，原审查席核销，核销必须给出可执行证据。
3. 全部缺陷关闭后才允许进入发布封存。
"""


def review_markdown(subject: str, opinions: list[dict], suite: dict, defects: list[dict] | None = None) -> str:
    lines = []
    for item in opinions:
        findings = "；".join(item["findings"])
        lines.append(f"### {item['label']} · {item['verdict'].upper()}")
        lines.append(item["summary"])
        lines.append(f"发现：{findings}")
        lines.append("")
    test_line = (
        f"完整测试：{suite.get('tests', 0)} 个用例，"
        f"{'全部通过' if suite.get('passed') else '存在失败'}"
    )
    defects = defects or []
    closed = sum(1 for item in defects if item.get("status") == "closed")
    ledger = "\n".join(
        f"- {item['id']} · {item['title']} · {'已核销' if item.get('status') == 'closed' else '待处理'}"
        for item in defects
    ) or "- 无登记缺陷。"
    return f"""# 质量审查与返修报告 · {subject}

## 结论
逐项审查登记 {len(defects)} 条混合缺陷，逐条返修并独立核销 {closed}/{len(defects)} 后放行。{test_line}。

## 各席意见
""" + "\n".join(lines) + f"""
## 缺陷核销
{ledger}

## 遗留项
- 持久化、权限与多人协作列入下一迭代，不影响本次交付验收。
"""


# ---------------------------------------------------------------------------
# 真实可运行的目标项目模板
# ---------------------------------------------------------------------------

CORE_PY = '''# 需求看板核心领域模型（由白盒流水线编码节点生成）
from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

PRIORITIES = ("low", "medium", "high", "critical")
STATUSES = ("todo", "in_progress", "done")


class RequirementError(ValueError):
    """需求数据不满足约束。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Requirement:
    id: str
    title: str
    priority: str = "medium"
    status: str = "todo"
    acceptance: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class RequirementBoard:
    """基于 SQLite 的需求看板：每次写操作立即持久化，重启后可继续。"""

    def __init__(self, db_path=None) -> None:
        self.db_path = str(db_path or ":memory:")
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS requirements (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                priority TEXT NOT NULL,
                status TEXT NOT NULL,
                acceptance TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_requirements_status ON requirements(status)"
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def _next_id(self) -> str:
        row = self.conn.execute(
            "SELECT COALESCE(MAX(CAST(SUBSTR(id, 5) AS INTEGER)), 0) + 1 AS n "
            "FROM requirements"
        ).fetchone()
        return f"REQ-{int(row['n']):03d}"

    def _to_item(self, row) -> Requirement:
        return Requirement(**dict(row))

    def add(self, title: str, priority: str = "medium", acceptance: str = "") -> Requirement:
        title = str(title or "").strip()
        if not title:
            raise RequirementError("需求标题不能为空")
        if len(title) > 120:
            raise RequirementError("需求标题不能超过 120 字")
        if priority not in PRIORITIES:
            raise RequirementError("优先级必须是 " + ", ".join(PRIORITIES))
        acceptance = str(acceptance or "").strip()
        if len(acceptance) > 500:
            raise RequirementError("验收条件不能超过 500 字")
        stamp = _now()
        item = Requirement(
            id=self._next_id(),
            title=title,
            priority=priority,
            status="todo",
            acceptance=acceptance,
            created_at=stamp,
            updated_at=stamp,
        )
        self.conn.execute(
            "INSERT INTO requirements(id, title, priority, status, acceptance, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (item.id, item.title, item.priority, item.status,
             item.acceptance, item.created_at, item.updated_at),
        )
        self.conn.commit()
        return item

    def get(self, requirement_id: str) -> Requirement:
        row = self.conn.execute(
            "SELECT * FROM requirements WHERE id=?", (requirement_id,)
        ).fetchone()
        if row is None:
            raise RequirementError(f"需求不存在：{requirement_id}")
        return self._to_item(row)

    def list(self, status: str | None = None, priority: str | None = None) -> list[Requirement]:
        if status is not None and status not in STATUSES:
            raise RequirementError("状态必须是 " + ", ".join(STATUSES))
        if priority is not None and priority not in PRIORITIES:
            raise RequirementError("优先级必须是 " + ", ".join(PRIORITIES))
        sql = "SELECT * FROM requirements"
        conditions, params = [], []
        if status is not None:
            conditions.append("status=?")
            params.append(status)
        if priority is not None:
            conditions.append("priority=?")
            params.append(priority)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY id"
        return [self._to_item(row) for row in self.conn.execute(sql, params).fetchall()]

    def update_status(self, requirement_id: str, status: str) -> Requirement:
        if status not in STATUSES:
            raise RequirementError("状态必须是 " + ", ".join(STATUSES))
        item = self.get(requirement_id)
        item.status = status
        item.updated_at = _now()
        self.conn.execute(
            "UPDATE requirements SET status=?, updated_at=? WHERE id=?",
            (item.status, item.updated_at, requirement_id),
        )
        self.conn.commit()
        return self.get(requirement_id)

    def remove(self, requirement_id: str) -> Requirement:
        item = self.get(requirement_id)
        self.conn.execute("DELETE FROM requirements WHERE id=?", (requirement_id,))
        self.conn.commit()
        return item

    def stats(self) -> dict:
        total = self.conn.execute("SELECT COUNT(*) AS n FROM requirements").fetchone()["n"]
        by_status = {status: 0 for status in STATUSES}
        by_priority = {priority: 0 for priority in PRIORITIES}
        for row in self.conn.execute("SELECT status, priority FROM requirements").fetchall():
            by_status[row["status"]] += 1
            by_priority[row["priority"]] += 1
        return {"total": int(total), "by_status": by_status, "by_priority": by_priority}
'''

CLI_PY = '''# 需求看板命令行入口
from __future__ import annotations

import argparse
import json
import sys

from .core import PRIORITIES, STATUSES, RequirementBoard, RequirementError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reqboard", description="需求看板命令行")
    parser.add_argument(
        "--db", default="reqboard.sqlite3",
        help="SQLite 数据库路径（默认当前目录 reqboard.sqlite3）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="新增需求")
    add.add_argument("title")
    add.add_argument("--priority", default="medium", choices=PRIORITIES)
    add.add_argument("--acceptance", default="")

    show = sub.add_parser("list", help="列出需求")
    show.add_argument("--status", choices=STATUSES)
    show.add_argument("--priority", choices=PRIORITIES)

    done = sub.add_parser("done", help="把需求标记为已完成")
    done.add_argument("id")

    sub.add_parser("stats", help="查看统计")
    return parser


def run(argv=None, board: RequirementBoard | None = None) -> int:
    args = build_parser().parse_args(argv)
    own_board = board is None
    board = board or RequirementBoard(args.db)
    try:
        if args.command == "add":
            item = board.add(args.title, args.priority, args.acceptance)
            print(json.dumps(item.to_dict(), ensure_ascii=False))
        elif args.command == "list":
            items = [item.to_dict() for item in board.list(args.status, args.priority)]
            print(json.dumps(items, ensure_ascii=False))
        elif args.command == "done":
            print(json.dumps(board.update_status(args.id, "done").to_dict(), ensure_ascii=False))
        else:
            print(json.dumps(board.stats(), ensure_ascii=False))
    except RequirementError as error:
        print(f"错误：{error}", file=sys.stderr)
        return 2
    finally:
        if own_board:
            board.close()
    return 0


def main() -> None:
    raise SystemExit(run(sys.argv[1:]))


if __name__ == "__main__":
    main()
'''

INIT_PY = '''from .core import PRIORITIES, STATUSES, Requirement, RequirementBoard, RequirementError

__all__ = [
    "PRIORITIES",
    "STATUSES",
    "Requirement",
    "RequirementBoard",
    "RequirementError",
]
'''

TEST_CORE_PY = '''import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from reqboard.core import RequirementBoard, RequirementError


class RequirementBoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "board.sqlite"
        self.board = RequirementBoard(self.db)
        self.addCleanup(self.board.close)

    def test_add_assigns_sequence_and_defaults(self):
        first = self.board.add("离线录入")
        second = self.board.add("筛选需求", priority="high", acceptance="可以按状态筛选")
        self.assertEqual(first.id, "REQ-001")
        self.assertEqual(second.id, "REQ-002")
        self.assertEqual(first.status, "todo")
        self.assertEqual(first.priority, "medium")

    def test_reject_blank_or_too_long_title(self):
        with self.assertRaises(RequirementError):
            self.board.add("   ")
        with self.assertRaises(RequirementError):
            self.board.add("x" * 121)

    def test_reject_unknown_priority_and_acceptance_limit(self):
        with self.assertRaises(RequirementError):
            self.board.add("非法优先级", priority="urgent")
        with self.assertRaises(RequirementError):
            self.board.add("验收超长", acceptance="x" * 501)

    def test_filter_by_status_and_priority(self):
        self.board.add("待办高优", priority="high")
        self.board.add("已完成低优", priority="low")
        self.board.update_status("REQ-002", "done")
        self.assertEqual([item.id for item in self.board.list(status="todo")], ["REQ-001"])
        self.assertEqual([item.id for item in self.board.list(priority="low")], ["REQ-002"])
        self.assertEqual(len(self.board.list()), 2)

    def test_update_status_and_reject_unknown_status(self):
        self.board.add("状态流转")
        updated = self.board.update_status("REQ-001", "in_progress")
        self.assertEqual(updated.status, "in_progress")
        with self.assertRaises(RequirementError):
            self.board.update_status("REQ-001", "blocked")
        with self.assertRaises(RequirementError):
            self.board.update_status("REQ-999", "done")

    def test_stats_and_remove(self):
        self.board.add("统计一", priority="high")
        self.board.add("统计二", priority="low")
        self.board.update_status("REQ-002", "done")
        stats = self.board.stats()
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["by_status"]["todo"], 1)
        self.assertEqual(stats["by_status"]["done"], 1)
        self.assertEqual(stats["by_priority"]["high"], 1)
        self.board.remove("REQ-001")
        self.assertEqual(self.board.stats()["total"], 1)

    def test_data_survives_reopen(self):
        self.board.add("持久化需求", priority="high", acceptance="重启后仍在")
        self.board.close()
        reopened = RequirementBoard(self.db)
        self.addCleanup(reopened.close)
        self.assertEqual([item.title for item in reopened.list()], ["持久化需求"])
        self.assertEqual(reopened.stats()["total"], 1)


if __name__ == "__main__":
    unittest.main()
'''

TEST_API_PY = '''import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from reqboard.core import PRIORITIES, STATUSES, RequirementBoard, RequirementError


class ApiContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "api.sqlite"
        self.board = RequirementBoard(self.db)
        self.addCleanup(self.board.close)

    def test_add_returns_complete_contract(self):
        item = self.board.add("接口契约", priority="critical", acceptance="字段完整")
        data = item.to_dict()
        self.assertEqual(
            set(data),
            {"id", "title", "priority", "status", "acceptance", "created_at", "updated_at"},
        )
        self.assertIn(data["priority"], PRIORITIES)
        self.assertIn(data["status"], STATUSES)

    def test_list_returns_stable_sorted_items(self):
        self.board.add("第二条")
        self.board.add("第一条")
        items = self.board.list()
        self.assertIsInstance(items, list)
        self.assertEqual([item.id for item in items], ["REQ-001", "REQ-002"])

    def test_update_status_contract(self):
        self.board.add("契约更新")
        item = self.board.update_status("REQ-001", "done")
        self.assertEqual(item.status, "done")
        self.assertTrue(item.updated_at)

    def test_stats_contract(self):
        self.board.add("契约统计")
        stats = self.board.stats()
        self.assertEqual(set(stats), {"total", "by_status", "by_priority"})
        self.assertEqual(set(stats["by_status"]), set(STATUSES))
        self.assertEqual(set(stats["by_priority"]), set(PRIORITIES))

    def test_unknown_requirement_raises(self):
        with self.assertRaises(RequirementError):
            self.board.get("REQ-404")
        with self.assertRaises(RequirementError):
            self.board.remove("REQ-404")

    def test_storage_file_is_created(self):
        self.board.add("落盘契约")
        self.assertTrue(self.db.is_file())
        self.assertGreater(self.db.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
'''

TEST_E2E_PY = '''import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from reqboard.cli import run


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "cli.sqlite"

    def call(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = run(["--db", str(self.db), *argv])
        return code, out.getvalue().strip(), err.getvalue().strip()

    def test_cli_lifecycle_persists_between_invocations(self):
        code, out, err = self.call(
            ["add", "离线可用", "--priority", "high", "--acceptance", "断网也能记录"]
        )
        self.assertEqual((code, err), (0, ""))
        created = json.loads(out)
        self.assertEqual(created["id"], "REQ-001")
        self.assertEqual(created["priority"], "high")

        code, out, _ = self.call(["list", "--status", "todo"])
        self.assertEqual(code, 0)
        self.assertEqual([item["id"] for item in json.loads(out)], ["REQ-001"])

        code, out, _ = self.call(["done", "REQ-001"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "done")

        code, out, _ = self.call(["stats"])
        self.assertEqual(code, 0)
        stats = json.loads(out)
        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["by_status"]["done"], 1)

    def test_cli_error_path(self):
        code, out, err = self.call(["add", "   "])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("标题不能为空", err)
        code, _, err = self.call(["done", "REQ-404"])
        self.assertEqual(code, 2)
        self.assertIn("需求不存在", err)


if __name__ == "__main__":
    unittest.main()
'''

TEST_REWORK_PY = '''import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import reqboard.core as core


class ReworkRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.board = core.RequirementBoard(Path(self.tmp.name) / "rework.sqlite")
        self.addCleanup(self.board.close)

    def test_repeated_done_is_idempotent(self):
        stamps = iter([
            "2026-01-01T00:00:00+00:00",
            "2026-01-01T00:00:01+00:00",
            "2026-01-01T00:00:02+00:00",
        ])
        original = core._now
        core._now = lambda: next(stamps)
        try:
            self.board.add("幂等完成")
            first = self.board.update_status("REQ-001", "done")
            stamp = first.updated_at
            again = self.board.update_status("REQ-001", "done")
        finally:
            core._now = original
        self.assertEqual(again.status, "done")
        self.assertEqual(again.updated_at, stamp)

    def test_combined_status_and_priority_filter(self):
        self.board.add("高优待办", priority="high")
        self.board.add("高优完成", priority="high")
        self.board.add("低优待办", priority="low")
        self.board.update_status("REQ-002", "done")
        matched = self.board.list(status="todo", priority="high")
        self.assertEqual([item.id for item in matched], ["REQ-001"])


if __name__ == "__main__":
    unittest.main()
'''

README_MD = """# 需求看板（可运行交付版）

由白盒研发流水线生成的离线 CLI 产品，只依赖 Python 标准库。数据写入 SQLite，进程退出后不丢失。

## 运行

在 `solution/` 目录执行：

```bash
python -m reqboard.cli --db reqboard.sqlite3 add "离线录入" --priority high --acceptance "断网也能记录"
python -m reqboard.cli --db reqboard.sqlite3 list --status todo
python -m reqboard.cli --db reqboard.sqlite3 done REQ-001
python -m reqboard.cli --db reqboard.sqlite3 stats
```

`--db` 可省略，默认在当前目录创建 `reqboard.sqlite3`。所有命令以 JSON 输出，错误写入 stderr。

## 测试

```bash
python -m unittest discover -s tests -v
```

`tests/test_e2e.py` 用独立数据库路径连续调用 CLI，验证多次进程调用之间数据仍然存在。

## 交付物

- `reqboard/core.py`：领域模型与 SQLite 持久化。
- `reqboard/cli.py`：四个命令与 `--db` 入口。
- `tests/`：单元、接口契约、端到端与返工回归测试。
- `../artifacts/traceability.json` / `traceability.md`：需求 → 任务 → 测试 → 检查 → 事件的可核查链。
- `../artifacts/10-release-report.md`：ZIP 冷启动复验结果。

## 退出码

- `0`：成功。
- `2`：参数或业务校验失败。
"""


def files_for_coding() -> dict[str, str]:
    """编码节点要写入磁盘的真实源码与测试。"""
    return {
        "reqboard/core.py": CORE_PY,
        "reqboard/cli.py": CLI_PY,
        "reqboard/__init__.py": INIT_PY,
        "tests/test_core.py": TEST_CORE_PY,
        "tests/test_api.py": TEST_API_PY,
        "tests/test_e2e.py": TEST_E2E_PY,
        "README.md": README_MD,
    }


TRACE_NODES = {"spec", "planning", "coding", "api_test", "e2e_test", "review", "release"}


def traceability_matrix(state: dict, events: list[dict], package_verified: bool = False) -> dict:
    """把需求、设计、任务、测试、检查、产物与事件串成一张可核查的矩阵。

    这里的“可核查”不是一句结论：每一行都能顺着编号回到工作台里的具体记录。
    交付包是否通过冷启动复验，是判定整条链是否闭合的最后一道证据。
    """
    spec = state.get("spec") or spec_data(str(state.get("idea") or ""))
    requirements = spec.get("requirements") or []
    tasks = state.get("work_plan") or []
    checks = state.get("checks") or []
    artifacts = state.get("artifacts") or []
    test_files = ["tests/test_core.py", "tests/test_api.py", "tests/test_e2e.py"]
    defects = state.get("defects") or []
    if defects and all(item.get("status") == "closed" for item in defects):
        test_files.append("tests/test_rework.py")

    rows = []
    for requirement in requirements:
        rid = requirement["id"]
        task_ids = [
            task["id"] for task in tasks
            if rid in (task.get("requirement_ids") or [])
        ]
        linked_checks = [
            {"id": check["id"], "node": check.get("node"), "key": check.get("key")}
            for check in checks if check.get("node") in TRACE_NODES
        ]
        linked_artifacts = [
            {"id": item["id"], "path": item.get("path")}
            for item in artifacts
            if item.get("node") in TRACE_NODES
            and item.get("kind") in {"code", "test", "spec", "plan", "review", "release"}
        ]
        linked_events = []
        for event in events:
            detail_text = json.dumps(event.get("details") or {}, ensure_ascii=False)
            if event.get("node") in TRACE_NODES or rid in detail_text:
                linked_events.append({
                    "seq": event.get("seq"),
                    "id": event.get("id"),
                    "type": event.get("type"),
                    "node": event.get("node"),
                })
        verified = bool(
            task_ids and test_files and linked_checks
            and linked_artifacts and linked_events and package_verified
        )
        rows.append({
            "id": rid,
            "title": requirement.get("title", ""),
            "acceptance": requirement.get("acceptance", ""),
            "source": requirement.get("source", ""),
            "tasks": task_ids,
            "tests": test_files,
            "checks": linked_checks,
            "artifacts": linked_artifacts,
            "events": linked_events[:40],
            "verified": verified,
        })

    return {
        "format_version": 1,
        "run_id": state.get("id"),
        "generated_at": state.get("updated_at"),
        "nodes": sorted(TRACE_NODES),
        "requirements": rows,
        "summary": {
            "requirements": len(rows),
            "verified": sum(1 for row in rows if row["verified"]),
            "tasks": len(tasks),
            "checks": len(checks),
            "artifacts": len(artifacts),
            "events": len(events),
            "package_verified": bool(package_verified),
        },
    }


def traceability_markdown(matrix: dict) -> str:
    lines = [
        "# 需求到证据的追溯矩阵",
        "",
        "每一行都能从需求编号追到任务、测试、检查、产物与事件；"
        "只有交付包通过冷启动复验，整条链才算闭合。",
        "",
        "| 需求 | 验收条件 | 任务 | 测试 | 检查 | 产物 | 事件 | 状态 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in matrix["requirements"]:
        lines.append(
            "| {id} | {acceptance} | {tasks} | {tests} | {checks} | {artifacts} | {events} | {status} |".format(
                id=row["id"],
                acceptance=row["acceptance"].replace("|", "\\|"),
                tasks="、".join(row["tasks"]) or "—",
                tests="、".join(row["tests"]) or "—",
                checks="、".join(item["id"] for item in row["checks"]) or "—",
                artifacts="、".join(item["path"] for item in row["artifacts"][:6]) or "—",
                events="、".join(f"#{item['seq']}" for item in row["events"][:6]) or "—",
                status="已验证" if row["verified"] else "未闭合",
            )
        )
    summary = matrix["summary"]
    lines.extend([
        "",
        "## 汇总",
        "",
        f"- 需求：{summary['verified']} / {summary['requirements']} 条闭合",
        f"- 任务：{summary['tasks']} 个；检查：{summary['checks']} 项；产物：{summary['artifacts']} 份",
        f"- 事件：{summary['events']} 条；冷启动复验：{'通过' if summary['package_verified'] else '未通过'}",
    ])
    return "\n".join(lines) + "\n"


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)
