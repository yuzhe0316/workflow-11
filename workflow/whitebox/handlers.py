"""白盒流水线 10 个节点的多 Agent 处理器。

方案设计与质量审查并发。节点内部只通过 `engine` 的公开工具写事件、
产物与检查项；所有落盘内容都是确定的、可复现的工程材料。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from hashlib import sha256
from pathlib import Path

from . import business_checks as business
from . import content, nodes


def run_node(engine, state, node_id):
    handler = _HANDLERS.get(node_id)
    if handler is None:
        raise ValueError(f"未知白盒节点：{node_id}")
    return handler(engine, state)


# ---------------------------------------------------------------------------
# WB01 需求录入
# ---------------------------------------------------------------------------


def intake(engine, state):
    node_id = "intake"
    baseline = content.intake_baseline(state["idea"])

    def product_work():
        return {
            "summary": f"把原始需求收敛为「{baseline['title']}」，明确目标与边界。",
            "goal": baseline["goal"],
            "constraints": baseline["constraints"],
            "assumptions": baseline["assumptions"],
        }

    def analyst_work():
        return {
            "summary": f"从需求中提取 {len(baseline['requirements'])} 条可测试需求。",
            "requirements": baseline["requirements"],
            "acceptance_ready": all(item["acceptance"] for item in baseline["requirements"]),
        }

    def recorder_work():
        return {
            "summary": "需求基线已冻结：目标、约束、假设与需求种子均已登记。",
            "frozen": True,
            "open_questions": ["首版是否需要持久化？", "多人协作是否进入本期范围？"],
        }

    engine._lead(
        state, node_id, "requirement",
        "统筹需求发现区块：把原始需求分派给产品、需求分析与基线记录 Agent，对目标、约束和验收边界负责。",
        {"idea": state["idea"], "handoff": nodes.BLOCK_BY_ID["requirement"]["handoff"]},
        lambda: {
            "summary": "需求发现区块已接管 WB01–WB03，先冻结基线，再进入三席会议与规格设计。",
            "block": "需求发现区块",
            "assigned": ["产品分析 Agent", "需求分析 Agent", "基线记录 Agent"],
            "handoff": nodes.BLOCK_BY_ID["requirement"]["handoff"],
        },
    )
    engine._agents(state, node_id, [
        {"role": "product", "label": "产品分析 Agent", "instruction": "提炼目标、硬约束与待验证假设。", "context": {"idea": state["idea"]}, "work": product_work},
        {"role": "analyst", "label": "需求分析 Agent", "instruction": "把目标拆成可测试需求，并给出验收条件。", "context": {"idea": state["idea"]}, "work": analyst_work},
        {"role": "recorder", "label": "基线记录 Agent", "instruction": "整理并冻结需求基线，标出开放问题。", "context": {"idea": state["idea"]}, "work": recorder_work},
    ])
    state["intake"] = baseline

    rows = "\n".join(
        f"| {item['id']} | {item['title']} | {item['priority']} | {item['acceptance']} |"
        for item in baseline["requirements"]
    )
    markdown = f"""# 需求录入 · {baseline['title']}

## 目标
{baseline['goal']}

## 硬约束
""" + "\n".join(f"- {item}" for item in baseline["constraints"]) + """

## 待验证假设
""" + "\n".join(f"- {item}" for item in baseline["assumptions"]) + f"""

## 需求种子
| 编号 | 需求 | 优先级 | 验收条件 |
| --- | --- | --- | --- |
{rows}

## 状态
需求基线已冻结，可进入多角色需求会议。
"""
    engine._artifact(state, node_id, "brief", "01-intake.md", "需求基线与目标", markdown, "需求录入节点产物")
    engine._artifact(state, node_id, "brief", "intake.json", "需求基线数据", content.dump(baseline), "结构化需求基线")
    engine._check(state, node_id, "idea", "原始需求可读", bool(state["idea"].strip()), "已获取需求原文")
    engine._check(state, node_id, "requirements", "需求种子已形成", len(baseline["requirements"]) >= 4, f"{len(baseline['requirements'])} 条")
    engine._check(state, node_id, "acceptance", "每条需求都有验收条件", all(item["acceptance"] for item in baseline["requirements"]), "验收条件完整")
    engine._node(state, node_id)["summary"] = f"冻结「{baseline['title']}」需求基线，形成 {len(baseline['requirements'])} 条可测试需求。"


# ---------------------------------------------------------------------------
# WB02 多角色需求会议
# ---------------------------------------------------------------------------


def meeting(engine, state):
    node_id = "meeting"
    baseline = state.get("intake") or content.intake_baseline(state["idea"])
    subject = baseline["title"]

    def proposal(role, label, focus, must_have, concerns):
        def work():
            return {
                "summary": f"{label}从{focus}出发，支持本期交付「{subject}」。",
                "stance": "support",
                "focus": focus,
                "must_have": must_have,
                "concerns": concerns,
            }
        return work

    proposal_specs = [
        {"role": "product", "label": "产品席 Agent", "instruction": "从用户价值与范围出发提出需求方案。", "context": {"baseline": baseline}, "work": proposal(
            "product", "产品席", "用户价值与范围",
            ["录入时必须能写清验收条件", "列表要能按状态筛选"],
            ["首版不做多人协作"],
        )},
        {"role": "architect", "label": "架构席 Agent", "instruction": "从可测试性与演进成本出发提出方案。", "context": {"baseline": baseline}, "work": proposal(
            "architect", "架构席", "可测试性与演进成本",
            ["核心逻辑与 CLI 分离", "状态枚举集中校验"],
            ["持久化延后，但接口要留扩展点"],
        )},
        {"role": "challenger", "label": "质疑席 Agent", "instruction": "主动指出范围膨胀、不可验证和失败模式。", "context": {"baseline": baseline}, "work": proposal(
            "challenger", "质疑席", "风险与反例",
            ["验收条件必须可执行", "错误路径要有测试"],
            ["不能把模板产物当成真实测试结果", "避免引入第三方依赖"],
        )},
    ]
    proposal_records = engine._agents(state, node_id, proposal_specs)
    proposals = [
        {
            "seat": record["role"],
            "label": record["label"].replace(" Agent", ""),
            "summary": record["output"].get("summary"),
            "must_have": record["output"].get("must_have") or [],
            "concerns": record["output"].get("concerns") or [],
        }
        for record in proposal_records
    ]
    by_seat = {item["seat"]: item for item in proposals}

    critique_specs = []
    for record in proposal_records:
        seat = record["role"]
        others = [item for item in proposals if item["seat"] != seat]
        other_text = "；".join(f"{item['label']}：{item['summary']}" for item in others)
        critique_specs.append({
            "role": seat,
            "label": f"{record['label'].replace(' Agent', '')} · 交叉质疑",
            "instruction": "审阅另外两席的提案，指出冲突、遗漏和可验证性缺口。",
            "context": {"own": by_seat.get(seat), "others": others},
            "work": (lambda seat=seat, other_text=other_text: {
                "summary": f"{seat} 完成交叉质疑，要求把关键约束写成可执行验收。",
                "reviewed": [item["seat"] for item in others],
                "objections": [
                    f"对 {other_text[:40]} 的范围提出复核",
                    "所有错误路径必须进入接口测试",
                ],
            }),
        })
    critique_records = engine._agents(state, node_id, critique_specs)
    critiques = [
        {
            "seat": record["role"],
            "label": record["label"],
            "summary": record["output"].get("summary"),
            "reviewed": record["output"].get("reviewed") or [],
            "objections": record["output"].get("objections") or [],
        }
        for record in critique_records
    ]

    def recorder_work():
        return {
            "summary": "三席完成提案与交叉质疑，收敛为录入、筛选、状态、统计四条需求。",
            "consensus": [
                "首版只做单机内存看板，不引入外部依赖",
                "核心逻辑与 CLI 分离，测试直接调用核心",
                "错误路径要有一致退出码与提示",
                "统计必须随增删改实时更新",
            ],
            "decisions": [
                {"id": "D1", "text": "接受产品席的范围建议", "status": "accepted"},
                {"id": "D2", "text": "接受架构席的分层建议", "status": "accepted"},
                {"id": "D3", "text": "把质疑席的错误路径纳入测试计划", "status": "accepted"},
            ],
        }

    recorder = engine._agents(state, node_id, [{
        "role": "recorder", "label": "会议记录 Agent",
        "instruction": "汇总三席提案与交叉质疑，形成可执行共识。",
        "context": {"proposals": proposals, "critiques": critiques},
        "work": recorder_work,
    }])[0]
    consensus = recorder["output"].get("consensus") or []
    decisions = recorder["output"].get("decisions") or []
    state["meeting"] = {"proposals": proposals, "critiques": critiques, "consensus": consensus, "decisions": decisions}

    proposal_lines = "\n".join(
        f"### {item['label']}\n{item['summary']}\n- 必须满足：{'；'.join(item['must_have'])}\n- 关注风险：{'；'.join(item['concerns'])}"
        for item in proposals
    )
    critique_lines = "\n".join(
        f"### {item['label']}\n{item['summary']}\n" + "\n".join(f"- {entry}" for entry in item["objections"])
        for item in critiques
    )
    markdown = f"""# 多角色需求会议 · {subject}

## 三席独立提案
{proposal_lines}

## 交叉质疑
{critique_lines}

## 收敛共识
""" + "\n".join(f"- {item}" for item in consensus) + """

## 会议决议
""" + "\n".join(f"- {item['id']} {item['text']}（{item['status']}）" for item in decisions) + "\n"
    engine._artifact(state, node_id, "meeting", "02-meeting.md", "多角色需求会议纪要", markdown, "三席并发 + 交叉质疑")
    engine._artifact(state, node_id, "meeting", "meeting.json", "会议结构化记录", content.dump(state["meeting"]), "提案、质疑与决议")
    engine._check(state, node_id, "seats", "三席均已独立提案", len(proposals) == 3, f"{len(proposals)} / 3 席")
    engine._check(state, node_id, "critique", "交叉质疑覆盖另外两席", all(len(item["reviewed"]) == 2 for item in critiques), f"{len(critiques)} 份质疑")
    engine._check(state, node_id, "objections", "每个席位都提出可验证异议", all(item["objections"] for item in critiques), "异议已登记")
    engine._check(state, node_id, "consensus", "会议形成明确共识", len(consensus) >= 3, f"{len(consensus)} 条共识")
    engine._node(state, node_id)["summary"] = f"三席并发提案 + 交叉质疑，收敛出 {len(consensus)} 条共识与 {len(decisions)} 项决议。"


# ---------------------------------------------------------------------------
# WB03 设计规格
# ---------------------------------------------------------------------------


def spec(engine, state):
    node_id = "spec"
    spec_data = content.spec_data(state["idea"])
    meeting_data = state.get("meeting") or {}

    def architect_work():
        return {
            "summary": "确定 Core → CLI → Tests 的分层单体结构。",
            "architecture": spec_data["architecture"],
            "decisions": spec_data["architecture"]["decisions"],
        }

    def data_work():
        return {
            "summary": "定义 Requirement 实体及 7 个字段约束。",
            "data_model": spec_data["data_model"],
            "indexes": ["按 id 排序", "按 status / priority 过滤"],
        }

    def api_work():
        return {
            "summary": "锁定 5 个公开方法及其错误语义。",
            "api": spec_data["api"],
            "errors": ["RequirementError 覆盖空值、长度、枚举与不存在编号"],
        }

    def ux_work():
        return {
            "summary": "CLI 提供 add / list / done / stats 四个入口，统一 JSON 输出。",
            "flows": [
                "add → 打印 REQ 编号",
                "list → 按状态或优先级过滤",
                "done → 状态流转为已完成",
                "stats → 输出总数与分布",
            ],
        }

    records = engine._agents(state, node_id, [
        {"role": "architect", "label": "架构 Agent", "instruction": "给出分层架构、组件职责与关键决策。", "context": {"meeting": meeting_data}, "work": architect_work},
        {"role": "data", "label": "数据模型 Agent", "instruction": "给出实体字段、类型与约束。", "context": {"meeting": meeting_data}, "work": data_work},
        {"role": "api", "label": "接口契约 Agent", "instruction": "给出公开接口、参数、返回与错误。", "context": {"meeting": meeting_data}, "work": api_work},
        {"role": "ux", "label": "交互流程 Agent", "instruction": "给出用户操作流程与输出约定。", "context": {"meeting": meeting_data}, "work": ux_work},
    ])
    recorder = engine._agents(state, node_id, [{
        "role": "recorder", "label": "规格汇总 Agent",
        "instruction": "把架构、数据、接口与交互合并为冻结的设计规格。",
        "context": {"outputs": [record["output"] for record in records]},
        "work": lambda: {
            "summary": "设计规格已冻结：4 条需求、3 个组件、5 个接口、3 层测试策略。",
            "frozen": True,
            "requirements": spec_data["requirements"],
        },
    }])[0]
    spec_data["seat_notes"] = {record["role"]: record["output"].get("summary") for record in records}
    spec_data["summary"] = recorder["output"].get("summary") or spec_data["summary"]
    state["spec"] = spec_data

    engine._artifact(state, node_id, "spec", "03-spec.md", "设计规格", content.spec_markdown(spec_data), "架构、数据、接口与验收条件")
    engine._artifact(state, node_id, "spec", "spec.json", "设计规格数据", content.dump(spec_data), "结构化规格")
    requirements = spec_data["requirements"]
    engine._check(state, node_id, "requirements", "需求规格完整", len(requirements) == 4, f"{len(requirements)} 条")
    engine._check(state, node_id, "acceptance", "每条需求可验收", all(item["acceptance"] for item in requirements), "验收条件完整")
    engine._check(state, node_id, "api", "接口契约已冻结", len(spec_data["api"]) >= 5, f"{len(spec_data['api'])} 个接口")
    engine._check(state, node_id, "data", "数据字段约束明确", len(spec_data["data_model"]["fields"]) >= 6, f"{len(spec_data['data_model']['fields'])} 个字段")
    engine._check(state, node_id, "architecture", "组件职责清晰", len(spec_data["architecture"]["components"]) >= 3, "3 个组件")
    engine._node(state, node_id)["summary"] = "冻结设计规格：4 条需求、5 个接口、3 层测试策略与完整数据模型。"


# ---------------------------------------------------------------------------
# WB04 任务编排
# ---------------------------------------------------------------------------


def _acyclic(tasks):
    remaining = {task["id"]: set(task.get("depends_on") or []) for task in tasks}
    done = set()
    while remaining:
        ready = {task_id for task_id, deps in remaining.items() if deps <= done}
        if not ready:
            return False
        done.update(ready)
        for task_id in ready:
            remaining.pop(task_id)
    return True


def planning(engine, state):
    node_id = "planning"
    spec_data = state["spec"]
    def pm_work():
        tasks = content.plan_tasks(spec_data)
        return {
            "summary": f"拆出 {len(tasks)} 个任务，覆盖全部 {len(spec_data['requirements'])} 条需求。",
            "tasks": tasks,
        }

    def scheduler_work():
        tasks = content.plan_tasks(spec_data)
        path = content.critical_path(tasks)
        return {
            "summary": f"依赖 DAG 无环，关键路径为 {' → '.join(path)}。",
            "critical_path": path,
            "critical_hours": sum(float(task["estimate_hours"]) for task in tasks if task["id"] in path),
        }

    def estimator_work():
        hours = {}
        for task in content.plan_tasks(spec_data):
            role = task["role"]
            hours[role] = hours.get(role, 0.0) + float(task["estimate_hours"])
        total = sum(hours.values())
        return {"summary": f"总估算 {total:.1f} 人时。", "total_hours": total, "by_role": hours}

    engine._lead(
        state, node_id, "planning",
        "统筹计划治理区块：把设计规格拆成 WBS 与依赖 DAG，并在编码前完成测试计划、风险和准入评审。",
        {
            "spec_summary": spec_data.get("summary"),
            "requirements": [item["id"] for item in spec_data["requirements"]],
            "handoff": nodes.BLOCK_BY_ID["planning"]["handoff"],
        },
        lambda: {
            "summary": "计划治理区块已接管 WB04–WB05，编码前必须先过测试计划与风险门。",
            "block": "计划治理区块",
            "steps": ["PM", "排期", "估算", "测试负责人", "风险经理"],
            "handoff": nodes.BLOCK_BY_ID["planning"]["handoff"],
        },
    )
    records = engine._agents(state, node_id, [
        {"role": "pm", "label": "PM", "instruction": "做 WBS 拆解并映射需求。", "context": {"spec": spec_data}, "work": pm_work},
        {"role": "scheduler", "label": "排期", "instruction": "检查 DAG 依赖并计算关键路径。", "context": {"spec": spec_data}, "work": scheduler_work},
        {"role": "estimator", "label": "估算", "instruction": "给出工作量、角色分布与风险缓冲。", "context": {"spec": spec_data}, "work": estimator_work},
    ])
    tasks = [dict(task) for task in records[0]["output"]["tasks"]]
    path = records[1]["output"]["critical_path"]
    total_hours = records[2]["output"]["total_hours"]
    if path != content.critical_path(tasks) or total_hours != sum(t["estimate_hours"] for t in tasks):
        raise ValueError("三席的任务、依赖或估算不一致")
    for task in tasks:
        task["critical"] = task["id"] in path
    state["work_plan"] = tasks
    state["plan"] = {"tasks": tasks, "critical_path": path, "total_hours": total_hours}
    engine._artifact(state, node_id, "plan", "04-plan.md", "任务编排", content.plan_markdown(tasks, path, total_hours), "WBS、依赖与关键路径")
    engine._artifact(state, node_id, "plan", "plan.json", "任务编排数据", content.dump(state["plan"]), "结构化任务 DAG")
    requirement_ids = {item["id"] for item in spec_data["requirements"]}
    covered = {req for task in tasks for req in task["requirement_ids"]}
    engine._check(state, node_id, "dag", "任务依赖无环", _acyclic(tasks), f"{len(tasks)} 个任务")
    engine._check(state, node_id, "coverage", "全部规格需求被任务覆盖", requirement_ids <= covered, f"{len(covered)} / {len(requirement_ids)} 条")
    engine._check(state, node_id, "critical", "关键路径已计算", bool(path), " → ".join(path))
    engine._check(state, node_id, "estimate", "工作量估算完整", all(task.get("estimate_hours") for task in tasks), f"{total_hours:.1f} 人时")
    engine._node(state, node_id)["summary"] = f"拆出 {len(tasks)} 个任务，DAG 无环，关键路径 {' → '.join(path)}，总估算 {total_hours:.1f} 人时。"


# ---------------------------------------------------------------------------
# WB05 前置设计评审
# ---------------------------------------------------------------------------


def design_review(engine, state):
    node_id = "design_review"
    spec_data = state["spec"]
    plan = content.test_plan(spec_data)
    risks = content.rmmm()

    def test_lead_work():
        return {
            "summary": f"测试计划覆盖 {len(plan['suites'])} 个层级、{sum(len(item['cases']) for item in plan['suites'])} 条用例。",
            "suites": plan["suites"],
            "entry_criteria": plan["entry_criteria"],
            "exit_criteria": plan["exit_criteria"],
        }

    def risk_work():
        return {
            "summary": f"识别 {len(risks)} 项风险，全部给出缓解措施与负责人。",
            "risks": risks,
        }

    def reviewer_work():
        checks = [
            ("每条需求都有验收条件", bool(spec_data["requirements"]) and all(r.get("acceptance") for r in spec_data["requirements"])),
            ("任务依赖无环", _acyclic(state["plan"]["tasks"])),
            ("测试计划覆盖三层", len(plan["suites"]) >= 3 and all(s["cases"] for s in plan["suites"])),
            ("风险均有负责人及缓解措施", bool(risks) and all(r.get("owner") and r.get("mitigation") for r in risks)),
        ]
        return {
            "summary": "设计检查完成",
            "checklist": [{"item": title, "passed": ok} for title, ok in checks],
        }

    records = engine._reviewers(state, node_id, [
        {"role": "test_lead", "label": "测试负责人", "instruction": "制定单元、接口、E2E 三层测试计划与准出条件。", "context": {"spec": spec_data, "plan": state.get("plan")}, "work": test_lead_work},
        {"role": "risk_manager", "label": "风险经理", "instruction": "建立 RMMM 风险矩阵并指定缓解措施。", "context": {"spec": spec_data, "plan": state.get("plan")}, "work": risk_work},
        {"role": "reviewer", "label": "设计评审", "instruction": "按检查清单核对设计可实施性与可测试性。", "context": {"spec": spec_data}, "work": reviewer_work},
    ])
    if not all(check["passed"] for check in records[-1]["output"]["checklist"]):
        raise ValueError("设计审查未通过，请检查任务依赖、验收条件与风险清单")
    chair = engine._agents(state, node_id, [{
        "role": "chair", "label": "评审主席",
        "instruction": "汇总测试计划、风险与检查清单，给出准入结论。",
        "context": {"reviews": [record["output"] for record in records]},
        "work": lambda: {
            "summary": "前置设计评审通过：测试计划、风险矩阵与检查清单均已就绪。",
            "verdict": "pass",
            "conditions": ["编码节点必须真实运行单元测试", "发布节点必须做 ZIP 冷启动复验"],
        },
    }])[0]
    state["design_review"] = {
        "verdict": chair["output"].get("verdict", "pass"),
        "summary": chair["output"].get("summary"),
        "test_plan": plan,
        "risks": risks,
        "conditions": chair["output"].get("conditions") or [],
    }
    markdown = f"""# 前置设计评审

## 结论
{state['design_review']['summary']}

## 准入条件
""" + "\n".join(f"- {item}" for item in state["design_review"]["conditions"]) + """

## 测试计划
见 `05-test-plan.md`。

## 风险矩阵
见 `05-rmmm.md`。
"""
    engine._artifact(state, node_id, "review", "05-test-plan.md", "前置测试计划", content.test_plan_markdown(plan), "三层测试计划")
    engine._artifact(state, node_id, "review", "05-rmmm.md", "RMMM 风险矩阵", content.rmmm_markdown(risks), "风险与缓解措施")
    engine._artifact(state, node_id, "review", "05-design-review.md", "前置设计评审报告", markdown, "评审结论与准入条件")
    engine._artifact(state, node_id, "review", "design_review.json", "设计评审数据", content.dump(state["design_review"]), "结构化评审结果")
    engine._check(state, node_id, "test_plan", "测试计划覆盖三层", len(plan["suites"]) == 3, "单元 / 接口 / E2E")
    engine._check(state, node_id, "rmmm", "风险矩阵完整", len(risks) >= 4 and all(item["mitigation"] for item in risks), f"{len(risks)} 项风险")
    engine._check(state, node_id, "checklist", "设计检查清单通过", all(item["passed"] for item in records[-1]["output"]["checklist"]), "4 / 4 项")
    engine._check(state, node_id, "verdict", "评审结论为准入", state["design_review"]["verdict"] == "pass", "允许进入编码")
    engine._node(state, node_id)["summary"] = "前置设计评审通过：3 层测试计划、4 项风险与 4 条检查清单全部就绪。"


# ---------------------------------------------------------------------------
# WB06 编码与单元自测
# ---------------------------------------------------------------------------


def coding(engine, state):
    node_id = "coding"
    spec_data = state["spec"]
    files = {}
    owned = {"backend": {}, "frontend": {}, "qa": {}}

    def backend_work():
        owned["backend"].update({"reqboard/core.py": content.CORE_PY, "spec.json": content.dump(spec_data)})
        return {
            "summary": "实现 Requirement 与 RequirementBoard，集中处理校验、筛选、状态与统计。",
            "files": ["reqboard/core.py", "spec.json"],
            "decisions": ["非法输入统一抛 RequirementError", "列表按编号稳定排序"],
        }

    def cli_work():
        sources = owned["frontend"]
        sources.update({"reqboard/cli.py": content.CLI_PY, "reqboard/__init__.py": content.INIT_PY,
                        "README.md": content.README_MD + "\n## 方案来源\n\n规格指纹：" + state["spec_hash"] + "\n"})
        if state.get("variant") == "web":
            template = Path(__file__).with_name("board.html").read_text(encoding="utf8")
            payload = content.dump(spec_data).replace("<", r"\u003c")
            sources["index.html"] = template.replace("<!--SPEC-->", payload)
            sources["README.md"] += "\n双击 index.html 使用离线看板。浏览器本地数据和 CLI 的 SQLite 数据各自独立。\n"
        return {
            "summary": "实现 add / list / done / stats 四个 CLI 入口，统一 JSON 输出。",
            "files": list(sources),
            "decisions": ["argparse 只做参数解析", "错误输出到 stderr 并返回退出码 2"],
        }

    def qa_work():
        owned["qa"].update({
            "tests/test_core.py": content.TEST_CORE_PY,
            "tests/test_api.py": business.extend_suite(content.TEST_API_PY, business.API_CASES),
            "tests/test_e2e.py": business.extend_suite(content.TEST_E2E_PY, business.E2E_CASES),
        })
        return {
            "summary": "编写单元、接口契约与 E2E 测试，覆盖正常路径和错误路径。",
            "files": ["tests/test_core.py", "tests/test_api.py", "tests/test_e2e.py"],
            "decisions": ["测试直接调用核心与 CLI，不 mock 业务逻辑"],
        }

    engine._lead(
        state, node_id, "delivery",
        "统筹实现验证区块：分工实现后端、CLI 与测试编码，随后用单元、接口、E2E 三层证据验收。",
        {
            "spec_summary": spec_data.get("summary"),
            "api": [item["name"] for item in spec_data.get("api") or []],
            "handoff": nodes.BLOCK_BY_ID["delivery"]["handoff"],
        },
        lambda: {
            "summary": "实现验证区块已接管 WB06–WB08，编码完成后必须逐层跑真实测试。",
            "block": "实现验证区块",
            "steps": ["后端编码", "CLI 编码", "测试编码", "接口测试", "端到端执行"],
            "handoff": nodes.BLOCK_BY_ID["delivery"]["handoff"],
        },
    )
    records = engine._agents(state, node_id, [
        {"role": "backend", "label": "后端编码", "instruction": "实现核心领域模型与校验。", "context": {"spec": spec_data}, "work": backend_work},
        {"role": "frontend", "label": "CLI 编码", "instruction": "实现命令行适配层与 JSON 输出。", "context": {"spec": spec_data}, "work": cli_work},
        {"role": "qa", "label": "测试编码", "instruction": "实现三层自动化测试。", "context": {"spec": spec_data}, "work": qa_work},
    ])
    owners = {}
    for record in records:
        sources = owned[record["role"]]
        if set(sources) != set(record["output"]["files"]):
            raise ValueError("编码角色申报的文件与实际输出不一致")
        for path in sources:
            if path in owners:
                raise ValueError(f"编码任务文件冲突或未定义：{path}")
            owners[path] = record["actor_id"]
            files[path] = sources[path]
    if not set(content.files_for_coding()) <= set(owners):
        raise ValueError("部分交付文件未分配到编码任务")
    for relative, text in files.items():
        kind = "code" if relative.endswith((".py", ".html")) else "doc"
        engine._write_file(state, node_id, kind, f"solution/{relative}", relative, text, f"{relative} · {owners[relative]}")
    result = engine._run_tests(state, "test_core.py", "单元自测")
    state["business_version"] = 2
    result["passed"] &= business.check_cases(engine, state, node_id, result)
    state.setdefault("test_summary", {})["coding"] = result

    output_text = result["output"]
    engine._write_file(state, node_id, "test", "solution/test-core-output.txt", "单元测试输出", output_text, "真实 unittest 输出")
    markdown = f"""# 编码与单元自测报告

## 分工编码结果
- 后端编码：`reqboard/core.py`
- CLI 编码：`reqboard/cli.py`、`reqboard/__init__.py`、`README.md`
- 测试编码：`tests/test_core.py`、`tests/test_api.py`、`tests/test_e2e.py`

## 单元自测
- 命令：`python -m unittest discover -s tests -p test_core.py -v`
- 结果：{'通过' if result['passed'] else '失败'}
- 用例数：{result['tests']}

```text
{output_text.strip()}
```
"""
    engine._artifact(state, node_id, "test", "06-coding-report.md", "编码与单元自测报告", markdown, "真实落盘代码与单测结果")
    engine._artifact(state, node_id, "test", "coding.json", "编码节点数据", content.dump({
        "files": list(files),
        "unit_test": {key: result[key] for key in ("passed", "tests", "returncode")},
    }), "文件清单与单测摘要")
    engine._check(state, node_id, "files", "源码与测试已写入磁盘", all((engine._workspace(state) / "solution" / name).is_file() for name in files), f"{len(files)} 个文件")
    engine._check(state, node_id, "unit", "单元测试通过", result["passed"], f"{result['tests']} 个用例")
    engine._check(state, node_id, "unit_count", "核心单测覆盖关键路径", result["tests"] >= 6, f"{result['tests']} 个用例")
    engine._node(state, node_id)["summary"] = (
        f"交付 {len(files)} 个文件，单元测试 {result['tests']} 个用例{'全部通过' if result['passed'] else '未通过'}。"
    )


# ---------------------------------------------------------------------------
# WB07 自动化接口测试
# ---------------------------------------------------------------------------


def api_test(engine, state):
    node_id = "api_test"
    spec_data = state["spec"]

    def contract_work():
        return {
            "result": engine._run_tests(state, "test_api.py", "接口测试"),
            "summary": "按 5 个公开接口生成契约矩阵，覆盖正常返回与错误类型。",
            "endpoints": [item["name"] for item in spec_data["api"]],
            "cases": [
                "add 返回完整字段",
                "list 稳定排序",
                "update_status 返回更新实体",
                "stats 结构完整",
                "未知编号抛 RequirementError",
            ],
        }

    def verifier_work():
        return {
            "result": engine._run_tests(state, "test_core.py", "边界校验", "reject"),
            "summary": "补充边界与错误路径：空标题、非法枚举、不存在编号。",
            "negative_cases": ["空标题", "非法优先级", "非法状态", "不存在编号"],
        }

    records = engine._agents(state, node_id, [
        {"role": "api_tester", "label": "接口测试", "instruction": "按契约生成并执行接口测试矩阵。", "context": {"spec": spec_data}, "work": contract_work},
        {"role": "verifier", "label": "独立校验", "instruction": "补充边界与错误路径，核对覆盖率。", "context": {"spec": spec_data}, "work": verifier_work},
    ])
    result, boundary = [r["output"]["result"] for r in records]
    covered = business.check_cases(engine, state, node_id, result)
    result["passed"] &= covered
    engine._check(state, node_id, "boundary", "独立边界测试", boundary["passed"] and boundary["tests"] > 0, boundary["output"][-500:])
    state.setdefault("test_summary", {})["api"] = result
    engine._write_file(state, node_id, "test", "solution/test-api-output.txt", "接口测试输出", result["output"], "真实 unittest 输出")
    markdown = f"""# 自动化接口测试报告

## 契约矩阵
""" + "\n".join(f"- `{item['name']}`：{item['signature']}" for item in spec_data["api"]) + f"""

## 执行结果
- 命令：`python -m unittest discover -s tests -p test_api.py -v`
- 结果：{'通过' if result['passed'] else '失败'}
- 用例数：{result['tests']}

```text
{result['output'].strip()}
```
"""
    engine._artifact(state, node_id, "test", "07-api-test-report.md", "自动化接口测试报告", markdown, "契约矩阵与真实测试输出")
    engine._artifact(state, node_id, "test", "api_test.json", "接口测试数据", content.dump({
        "endpoints": [item["name"] for item in spec_data["api"]],
        "passed": result["passed"],
        "tests": result["tests"],
    }), "接口测试摘要")
    engine._check(state, node_id, "passed", "接口测试全部通过", result["passed"], f"{result['tests']} 个用例")
    endpoints = {item["name"] for item in spec_data["api"]}
    expected = {"add", "list", "update_status", "stats", "remove"}
    engine._check(state, node_id, "coverage", "公开接口均有契约用例", covered and endpoints == expected, "、".join(sorted(endpoints)))
    negative = "test_api.test_unknown_requirement_raises" in business.successful_tests(result["output"])
    engine._check(state, node_id, "negative", "错误路径已覆盖", negative and boundary["passed"], "不存在编号及无效参数")
    engine._node(state, node_id)["summary"] = f"接口契约测试 {result['tests']} 个用例{'全部通过' if result['passed'] else '未通过'}。"


# ---------------------------------------------------------------------------
# WB08 端到端集成验收
# ---------------------------------------------------------------------------


def e2e_test(engine, state):
    node_id = "e2e_test"
    spec_data = state["spec"]

    def runner_work():
        return {
            "result": engine._run_tests(state, "test_e2e.py", "端到端验收"),
            "summary": "从 CLI 入口跑通录入 → 列表 → 完成 → 统计的完整生命周期。",
            "scenario": ["add", "list --status todo", "done", "stats"],
            "entry": "reqboard.cli.run",
        }

    def acceptance_work():
        return {
            "result": engine._run_tests(state, "test_e2e.py", "边界校验", "error_path"),
            "summary": "4 条规格需求均映射到端到端断言。",
            "mapping": {
                "R1": "CLI add 输出 REQ-001",
                "R2": "list --status todo 只返回待办",
                "R3": "done 后状态为已完成",
                "R4": "stats 总数与状态分布正确",
            },
        }

    records = engine._agents(state, node_id, [
        {"role": "e2e_runner", "label": "端到端执行", "instruction": "从用户入口执行完整生命周期。", "context": {"spec": spec_data}, "work": runner_work},
        {"role": "acceptance", "label": "验收分析", "instruction": "把验收条件逐条映射到 E2E 断言。", "context": {"spec": spec_data}, "work": acceptance_work},
    ])
    result, boundary = [r["output"]["result"] for r in records]
    covered = business.check_cases(engine, state, node_id, result)
    result["passed"] &= covered
    engine._check(state, node_id, "boundary", "独立边界测试", boundary["passed"] and boundary["tests"] > 0, boundary["output"][-500:])
    state.setdefault("test_summary", {})["e2e"] = result
    engine._write_file(state, node_id, "test", "solution/test-e2e-output.txt", "端到端测试输出", result["output"], "真实 unittest 输出")
    markdown = f"""# 端到端集成验收报告

## 场景
1. `add` 录入需求并输出 JSON
2. `list --status todo` 查询待办
3. `done REQ-001` 完成需求
4. `stats` 核对统计

## 验收映射
- R1 → add 输出 REQ-001
- R2 → list 只返回待办
- R3 → done 后状态为 done
- R4 → stats 总数与分布正确

## 执行结果
- 命令：`python -m unittest discover -s tests -p test_e2e.py -v`
- 结果：{'通过' if result['passed'] else '失败'}
- 用例数：{result['tests']}

```text
{result['output'].strip()}
```
"""
    engine._artifact(state, node_id, "test", "08-e2e-report.md", "端到端集成验收报告", markdown, "完整生命周期与验收映射")
    engine._artifact(state, node_id, "test", "e2e.json", "端到端验收数据", content.dump({
        "passed": result["passed"], "tests": result["tests"], "scenario": ["add", "list", "done", "stats"],
    }), "E2E 摘要")
    engine._check(state, node_id, "passed", "端到端场景全部通过", result["passed"], f"{result['tests']} 个场景")
    requirement_ids = [r["id"] for r in spec_data["requirements"]]
    engine._check(state, node_id, "coverage", "四条需求均有验收映射", covered and sorted(requirement_ids) == sorted(business.UNIT), "R1–R4")
    engine._check(state, node_id, "entry", "从真实用户入口执行", covered, "CLI 入口")
    engine._node(state, node_id)["summary"] = f"端到端验收 {result['tests']} 个场景{'全部通过' if result['passed'] else '未通过'}。"


# ---------------------------------------------------------------------------
# WB09 质量审查与返修
# ---------------------------------------------------------------------------


def _prepare_defect_patch(engine, state, defect):
    """各返修席并行读取自己的目标，返回待合入结果与基准摘要。"""
    patch = defect["fix"]
    solution = engine._workspace(state) / "solution"
    target = solution / patch["path"]
    before = target.read_bytes() if target.is_file() else None
    if patch["kind"] == "create":
        text = patch["content"]
    else:
        current = before.decode("utf-8").replace("\r\n", "\n") if before is not None else ""
        if patch["kind"] == "append":
            marker = patch.get("marker")
            text = current if marker and marker in current else current + patch["content"]
        elif patch["kind"] == "replace":
            if patch.get("new") and patch["new"] in current:
                text = current
            elif patch.get("old") and patch["old"] in current:
                text = current.replace(patch["old"], patch["new"], 1)
            else:
                raise ValueError(f"返修补丁找不到目标片段：{defect['id']}")
        else:
            raise ValueError(f"未知补丁类型：{patch['kind']}")
    kind = "code" if target.suffix == ".py" else "doc"
    if patch["path"].replace("\\", "/").startswith("tests/"):
        kind = "test"
    return target, kind, text, sha256(before).hexdigest() if before is not None else None


def _apply_defect_patch(engine, state, node_id, defect, prepared):
    patch = defect["fix"]
    target, kind, text, base = prepared
    current = sha256(target.read_bytes()).hexdigest() if target.is_file() else None
    if current != base:
        raise ValueError(f"{defect['id']} 返修基准已变更，请复核 {patch['path']} 后重试。")
    engine._write_file(
        state, node_id, kind, f"solution/{patch['path']}", target.name, text,
        f"{defect['id']} 返修补丁：{patch['description']}",
    )


def _exit_codes_documented(text):
    section = text.partition("## 退出码")[2].partition("\n## ")[0]
    return bool(re.search(r"`0`[^\n]*成功", section)
                and re.search(r"`2`[^\n]*参数[^\n]*业务[^\n]*(?:错误|失败)", section))


def review(engine, state):
    node_id = "review"
    spec_data = state["spec"]

    # 审查前先跑一次完整回归，作为后续逐条核销的基线。
    suite_before = engine._run_tests(state, "test_*.py", "审查前完整回归")
    defects = content.review_defects()
    prior = {item["id"]: item for item in state.get("defects", []) if item.get("node_id") == node_id}
    for defect in defects:
        if defect["id"] == "DF-02":
            defect["verify"] = {
                "kind": "test", "path": "tests/test_rework.py", "pattern": "test_rework.py",
                "select": "test_repeated_done_is_idempotent", "minimum": 1,
                "description": "用固定时钟验证连续完成同一需求不会刷新时间",
            }
        if defect["id"] == "DF-01":
            defect["verify"]["description"] = "README 说明成功和参数或业务错误对应的退出码"
    engine._lead(
        state, node_id, "assurance",
        "统筹审查发布区块：逐项审查并登记混合缺陷；返修与核销分离，全部关闭后才允许封存。",
        {
            "spec_summary": spec_data.get("summary"),
            "defect_count": len(defects),
            "suite": {"passed": suite_before["passed"], "tests": suite_before["tests"]},
            "handoff": nodes.BLOCK_BY_ID["assurance"]["handoff"],
        },
        lambda: {
            "summary": f"审查发布区块已接管 WB09–WB10：先检查 {len(defects)} 项潜在缺陷，再逐条返修核销。",
            "block": "审查发布区块",
            "steps": ["产品席", "技术席", "安全席", "返修", "核销", "审查主席"],
            "policy": "一条缺陷一个最小补丁；返修与核销分离；全部关闭才发布。",
            "handoff": nodes.BLOCK_BY_ID["assurance"]["handoff"],
        },
    )

    opinions = content.review_opinions(spec_data)

    def opinion_work(opinion):
        def inspect():
            defect = next(d for d in defects if d["seat"] == opinion["seat"])
            patch = defect["fix"]
            target = engine._workspace(state) / "solution" / patch["path"]
            text = target.read_text(encoding="utf8") if target.is_file() else ""
            expected = patch.get("marker") or patch.get("new") or patch.get("content")
            conflict = ""
            if patch["kind"] == "replace" and expected not in text and patch["old"] not in text:
                conflict = "目标实现已变化，请检查该方法后重新验证"
            if patch["kind"] == "create" and target.exists() and text != expected:
                conflict = "已有回归文件与计划不同，保留原文件，等待核对"
            if patch["kind"] == "append" and expected in text and not _exit_codes_documented(text):
                conflict = "已有退出码章节缺少 0 或 2 的正确说明，等待核对"
            found = expected not in text or bool(conflict)
            return {
                "summary": conflict or (opinion["summary"] if found else "检查通过，目标文件已满足要求。"),
                "verdict": "changes_requested" if found else "pass",
                "findings": opinion["findings"] if found else [],
                "defects": [defect["id"]] if found else [],
                "conflict": conflict,
                "evidence": {"path": patch["path"], "sha256": sha256(text.encode()).hexdigest()},
                "suite_passed": suite_before["passed"],
            }
        return inspect

    records = engine._reviewers(state, node_id, [
        {
            "role": opinion["seat"],
            "label": f"{opinion['label']}",
            "instruction": "独立审查设计、实现与测试证据，登记缺陷并给出返修建议。",
            "context": {
                "spec_summary": spec_data.get("summary"),
                "test_summary": {key: suite_before[key] for key in ("passed", "tests")},
                "defects": [
                    {key: item[key] for key in ("id", "severity", "type", "title", "acceptance")}
                    for item in defects
                ],
            },
            "work": opinion_work(opinion),
        }
        for opinion in opinions
    ])

    findings = {key for r in records for key in r["output"]["defects"]}
    conflicts = {key: r["output"]["conflict"] for r in records
                 if r["output"].get("conflict") for key in r["output"]["defects"]}
    # 重试保留原登记，文件中已有补丁也需要复验，不能因本轮未再次报告而消失。
    defects = [d for d in defects if d["id"] in findings or d["id"] in prior]
    for defect in defects:
        previous = prior.get(defect["id"], {})
        defect.update(
            node_id=node_id,
            status="open",
            fix_agent_id=previous.get("fix_agent_id"),
            verify_agent_id=None,
            fix_summary=previous.get("fix_summary", ""),
            verification={},
        )
        if previous:
            continue
        engine._append(state, "objection.raised", f"{defect['id']} {defect['title']}", {
            "objection_id": defect["id"],
            "defect_id": defect["id"],
            "node_id": node_id,
            "severity": defect["severity"],
            "kind": defect["type"],
            "blocking": defect["blocking"],
            "location": defect["location"],
            "acceptance": defect["acceptance"],
        })
    state["defects"] = defects

    # 正文只在内存暂存，审计事件只记录本条缺陷和摘要。串行合入时核对基准。
    prepared = {}

    def fix_work(defect):
        def work():
            candidate = _prepare_defect_patch(engine, state, defect)
            prepared[defect["id"]] = candidate
            return {
                "base_sha256": candidate[-1],
                "patch_sha256": sha256(candidate[2].encode("utf-8")).hexdigest(),
                "summary": f"{defect['id']} 已提交最小补丁：{defect['fix']['description']}",
                "defect_id": defect["id"],
                "patch_path": defect["fix"]["path"],
                "verification_hint": defect["acceptance"],
            }
        return work

    repairs = [item for item in defects if item["id"] in findings and item["id"] not in conflicts]
    fix_records = engine._agents(state, node_id, [
        {
            "role": f"fixer_{defect['id'].lower().replace('-', '_')}",
            "label": f"返修 · {defect['id']}",
            "instruction": (
                f"只针对 {defect['id']}（{defect['type']}）提交最小补丁："
                f"{defect['fix']['description']}。不要整包重写，不要修改无关文件。"
            ),
            "context": {
                "defect": {key: defect[key] for key in ("id", "severity", "type", "title", "detail", "location", "acceptance")},
                "fix": defect["fix"],
            },
            "layer": "worker",
            "block": "assurance",
            "work": fix_work(defect),
        }
        for defect in repairs
    ])
    for defect, record in zip(repairs, fix_records):
        defect["fix_agent_id"] = record["actor_id"]
        defect["fix_summary"] = record["summary"]
        _apply_defect_patch(engine, state, node_id, defect, prepared[defect["id"]])

    # 核销波：逐条独立验证，核销依赖实际检查结果。
    def verify_work(defect):
        def work():
            check = defect["verify"]
            solution = engine._workspace(state) / "solution"
            if defect["id"] in conflicts:
                reason = conflicts[defect["id"]]
                return {"summary": reason, "passed": False, "evidence": reason, "defect_id": defect["id"]}
            if check["kind"] == "file_contains":
                path = solution / check["path"]
                text = path.read_text(encoding="utf-8") if path.is_file() else ""
                passed = _exit_codes_documented(text)
                return {
                    "summary": f"{defect['id']} {'核销通过' if passed else '核销未通过'}：{check['description']}",
                    "defect_id": defect["id"],
                    "passed": passed,
                    "evidence": check["description"] if passed else "未找到完整的退出码说明",
                    "path": check["path"],
                }
            result = engine._run_tests(state, check["pattern"], f"核销 {defect['id']}", check.get("select"))
            expected = {name for names in business.cases(state, "review").values() for name in names}
            if check.get("select"):
                expected = {"test_rework." + check["select"]}
            missing = expected - business.successful_tests(result["output"])
            passed = result["passed"] and not missing
            evidence = ("已复验 · " + "、".join(sorted(expected)) if passed else
                        "未通过或未执行 · " + "、".join(sorted(missing or expected)))
            return {
                "summary": f"{defect['id']} {evidence}",
                "defect_id": defect["id"],
                "passed": passed,
                "tests": result["tests"],
                "evidence": evidence,
                "output": result["output"][-1600:],
            }
        return work

    verifiers = engine._reviewers(state, node_id, [{
            "role": defect["seat"],
            "label": f"核销 · {defect['id']}",
            "instruction": (
                f"独立核销 {defect['id']}：按验收条件「{defect['acceptance']}」检查证据，"
                "按实际测试和文件内容核销。"
            ),
            "context": {
                "defect": {key: defect[key] for key in ("id", "severity", "type", "title", "acceptance", "location")},
                "fix_agent_id": defect["fix_agent_id"],
                "verify": defect["verify"],
            },
            "layer": "worker",
            "block": "assurance",
            "work": verify_work(defect),
        } for defect in defects])
    for defect, verifier in zip(defects, verifiers):
        output = verifier["output"] or {}
        defect["verify_agent_id"] = verifier["actor_id"]
        defect["verification"] = {
            key: output.get(key) for key in ("passed", "tests", "evidence", "summary")
        }
        closed = output.get("passed") and defect["verify_agent_id"] != defect["fix_agent_id"]
        defect["status"] = "closed" if closed else "open"
        if closed and prior.get(defect["id"], {}).get("status") != "closed":
            engine._append(state, "objection.resolved", f"{defect['id']} 已核销", {
                "objection_id": defect["id"],
                "decision": "verified",
                "defect_id": defect["id"],
                "node_id": node_id,
                "fix_agent_id": defect["fix_agent_id"],
                "verify_agent_id": defect["verify_agent_id"],
                "evidence": defect["verification"].get("evidence"),
            })

    # 全部核销后重跑完整回归；失败则不允许进入发布。
    suite_after = engine._run_tests(state, "test_*.py", "核销后完整回归")
    complete = business.check_cases(engine, state, node_id, suite_after)
    suite_after["passed"] &= complete
    state.setdefault("test_summary", {})["full"] = suite_after
    state.setdefault("test_summary", {})["review_before"] = suite_before
    engine._write_file(state, node_id, "test", "solution/test-full-output.txt", "完整回归输出", suite_after["output"], "核销后的完整测试输出")

    open_defects = [item for item in defects if item["status"] != "closed"]
    chair = engine._agents(state, node_id, [{
        "role": "chair", "label": "审查主席",
        "instruction": "汇总三项意见与缺陷核销台账，确认全部关闭且完整回归通过后给出最终结论。",
        "context": {
            "opinions": [
                {"seat": record["role"], "verdict": record["output"].get("verdict"), "findings": record["output"].get("findings")}
                for record in records
            ],
            "defects": [
                {"id": item["id"], "status": item["status"], "evidence": (item["verification"] or {}).get("evidence")}
                for item in defects
            ],
            "suite": {key: suite_after[key] for key in ("passed", "tests")},
        },
        "work": lambda: {
            "summary": (
                f"审查登记 {len(defects)} 条混合缺陷，逐条核销 {len(defects) - len(open_defects)}/{len(defects)}；"
                f"完整回归 {suite_after['tests']} 个用例{'通过' if suite_after['passed'] else '存在失败'}。"
            ),
            "verdict": "pass" if not open_defects and suite_after["passed"] else "blocked",
            "blocking": [
                *(item["id"] for item in open_defects),
                *([] if suite_after["passed"] else ["完整回归存在失败"]),
            ],
        },
    }])[0]
    verdict = chair["output"].get("verdict")
    state["review"] = {
        "verdict": verdict,
        "summary": chair["output"].get("summary"),
        "opinions": [
            {"seat": record["role"], "label": record["label"], "verdict": record["output"].get("verdict"), "summary": record["output"].get("summary"), "findings": record["output"].get("findings") or []}
            for record in records
        ],
        "defects": [
            {
                "id": item["id"], "severity": item["severity"], "type": item["type"],
                "title": item["title"], "status": item["status"],
                "fix_agent_id": item["fix_agent_id"], "verify_agent_id": item["verify_agent_id"],
                "evidence": (item["verification"] or {}).get("evidence"),
            }
            for item in defects
        ],
        "suite": {key: suite_after[key] for key in ("passed", "tests", "returncode")},
        "suite_before": {key: suite_before[key] for key in ("passed", "tests", "returncode")},
        "blocking": chair["output"].get("blocking") or [],
    }
    markdown = content.review_markdown(spec_data["title"], state["review"]["opinions"], suite_after, defects)
    engine._artifact(state, node_id, "review", "09-defect-ledger.md", "混合缺陷逐条核销台账", content.defects_markdown(defects), "逐条返修与独立核销证据")
    engine._artifact(state, node_id, "review", "09-review-report.md", "质量审查与返修报告", markdown, "三项检查意见、缺陷核销与最终结论")
    engine._artifact(state, node_id, "review", "defects.json", "缺陷台账数据", content.dump(defects), "结构化缺陷与核销结果")
    engine._artifact(state, node_id, "review", "review.json", "审查数据", content.dump(state["review"]), "结构化审查结果")
    engine._check(state, node_id, "seats", "三个维度均已审查", len(records) == 3, f"{len(records)} / 3 项")
    engine._check(state, node_id, "mixed", "每条审查发现均已登记", findings <= {item["id"] for item in defects}, f"{len(defects)} 条 / {len({item['type'] for item in defects})} 类")
    engine._check(state, node_id, "closure", "全部缺陷逐条核销", not open_defects, f"{len(defects) - len(open_defects)} / {len(defects)} 条")
    engine._check(state, node_id, "separation", "返修与核销身份分离", all(item["fix_agent_id"] != item["verify_agent_id"] for item in defects), "逐条复验")
    engine._check(state, node_id, "suite", "核销后完整回归通过", suite_after["passed"], f"{suite_after['tests']} 个用例")
    engine._check(state, node_id, "regression", "回归覆盖缺陷修复", complete, f"{suite_after['tests']} 个用例")
    engine._check(state, node_id, "blocking", "无未关闭阻塞缺陷", not state["review"]["blocking"], "、".join(state["review"]["blocking"]) or "无阻塞项")
    engine._node(state, node_id)["summary"] = (
        f"质量审查登记 {len(defects)} 条混合缺陷，逐条返修核销 "
        f"{len(defects) - len(open_defects)}/{len(defects)}，完整回归 {suite_after['tests']} 个用例"
        f"{'通过' if suite_after['passed'] else '未通过'}。"
    )


# ---------------------------------------------------------------------------
# WB10 ZIP 封存复验
# ---------------------------------------------------------------------------


def _build_package(engine, state):
    from . import ui_rules
    ui_rules.ensure(engine, state)
    workspace = engine._workspace(state)
    solution = workspace / "solution"
    artifacts = workspace / "artifacts"
    entries = []
    for folder in (solution, artifacts):
        for path in sorted(folder.rglob("*")):
            if not path.is_file():
                continue
            # 复验报告在封存后生成，重试时不要把上一轮的报告当成本次的证据。
            if folder == artifacts and path.name in {"10-release-report.md", "10-manifest.sha256", "release.json"}:
                continue
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            entries.append((f"{folder.name}/{path.relative_to(folder).as_posix()}", path))
    manifest_lines = []
    for arcname, path in entries:
        digest = sha256(path.read_bytes()).hexdigest()
        manifest_lines.append(f"{digest}  {arcname}")
    manifest = "\n".join(manifest_lines) + "\n"
    dist = workspace / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    manifest_path = dist / "MANIFEST.sha256"
    manifest_path.write_bytes(manifest.encode("utf-8"))
    archive_path = dist / f"{state['id']}-delivery.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for arcname, path in entries:
            archive.write(path, arcname)
        archive.write(manifest_path, "MANIFEST.sha256")
    payload = archive_path.read_bytes()
    return {
        "id": "PKG-01",
        "filename": archive_path.name,
        "path": f"dist/{archive_path.name}",
        "size": len(payload),
        "sha256": sha256(payload).hexdigest(),
        "file_count": len(entries) + 1,
        "manifest": manifest,
        "manifest_path": "dist/MANIFEST.sha256",
    }


def _cold_start(archive_path, required=()):
    """在全新目录解压后跑测试，并用四个独立进程验证 CLI 数据持久化。"""
    with tempfile.TemporaryDirectory(prefix="wb-cold-") as folder:
        try:
            with zipfile.ZipFile(archive_path) as archive:
                if not business.manifest_matches(archive):
                    raise ValueError("ZIP 内容与文件清单不一致")
                archive.extractall(folder)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
            return {"passed": False, "manifest_verified": False, "returncode": None,
                    "tests": 0, "output": str(error)}
        solution = Path(folder) / "solution"
        tests = solution / "tests"
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"

        def run_command(command, timeout=120):
            return subprocess.run(
                command,
                cwd=str(solution),
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=env,
            )

        try:
            completed = run_command(
                [sys.executable, "-m", "unittest", "discover", "-s", str(tests), "-v"]
            )
            output = (completed.stdout or "") + (completed.stderr or "")
            matched = re.search(r"Ran (\d+) tests?", output)
            cases = business.successful_tests(output)
            missing = set(required) - cases
            tests_passed = completed.returncode == 0 and bool(cases) and not missing
            if missing:
                output += "\n未通过或未执行 · " + "、".join(sorted(missing))

            database = solution / "cold-start.sqlite3"
            if database.exists():
                database.unlink()
            steps = [
                ["add", "冷启动持久化", "--priority", "high", "--acceptance", "四次进程调用后仍在"],
                ["done", "REQ-001"],
                ["stats"],
                ["list"],
            ]
            cli_outputs = []
            responses = []
            persistence_passed = True
            for argv in steps:
                result = run_command(
                    [sys.executable, "-m", "reqboard.cli", "--db", str(database), *argv],
                    timeout=30,
                )
                cli_outputs.append(
                    f"$ python -m reqboard.cli --db cold-start.sqlite3 {' '.join(argv)}\n"
                    + (result.stdout or "").strip()
                    + (("\n" + (result.stderr or "").strip()) if result.stderr else "")
                )
                if result.returncode != 0 or result.stderr.strip():
                    persistence_passed = False
                responses.append(result.stdout)
            if persistence_passed:
                try:
                    created, done, stats, listed = map(json.loads, responses)
                    expected = {
                        "id": "REQ-001", "title": "冷启动持久化", "priority": "high",
                        "acceptance": "四次进程调用后仍在",
                    }
                    persistence_passed = (
                        all(created.get(key) == done.get(key) == value for key, value in expected.items())
                        and created.get("status") == "todo" and done.get("status") == "done"
                        and created.get("created_at") == done.get("created_at") and bool(done.get("created_at"))
                        and listed == [done]
                        and stats == {
                            "total": 1, "by_status": {"todo": 0, "in_progress": 0, "done": 1},
                            "by_priority": {"low": 0, "medium": 0, "high": 1, "critical": 0},
                        }
                    )
                except (ValueError, IndexError, AttributeError):
                    persistence_passed = False

            full_output = output + "\n=== CLI 跨进程持久化复验 ===\n" + "\n".join(cli_outputs)
            return {
                "passed": bool(tests_passed and persistence_passed),
                "manifest_verified": True,
                "cases": sorted(cases),
                "returncode": completed.returncode,
                "tests": int(matched.group(1)) if matched else 0,
                "persistence": {
                    "passed": persistence_passed,
                    "commands": len(steps),
                    "database": "cold-start.sqlite3",
                },
                "output": full_output[-16000:],
                "extracted_to": folder,
            }
        except (OSError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
            return {"passed": False, "manifest_verified": True, "returncode": None,
                    "tests": 0, "output": f"{type(error).__name__}: {error}"}


def release(engine, state):
    node_id = "release"
    workspace = engine._workspace(state)

    def packager_work():
        return {
            "summary": "把源码、测试、文档、追溯矩阵与报告打入同一 ZIP，并生成校验和清单。",
            "include": ["solution/", "artifacts/", "MANIFEST.sha256"],
        }

    def manifest_work():
        return {
            "summary": "对包内每个文件计算 SHA-256，发布前逐项核对。",
            "algorithm": "sha256",
        }

    def trace_work():
        return {
            "summary": "把每条需求连到任务、测试、检查、产物与事件，作为交付证据。",
            "link_order": "需求 → 任务 → 测试 → 检查 → 产物 → 事件",
        }

    engine._agents(state, node_id, [
        {"role": "packager", "label": "打包", "instruction": "确定交付包目录结构与包含项。", "context": {"run": state["id"]}, "work": packager_work},
        {"role": "manifest", "label": "清单", "instruction": "生成并核对文件校验和清单。", "context": {"run": state["id"]}, "work": manifest_work},
        {"role": "verifier", "label": "追溯", "instruction": "生成需求到证据的追溯矩阵。", "context": {"run": state["id"]}, "work": trace_work},
    ])

    # 先做一次不带追溯矩阵的冷启动，拿到“包真的可运行、数据真的持久化”的证据。
    first_package = _build_package(engine, state)
    required = {name for names in business.cases(state).values() for name in names}
    first_cold = _cold_start(workspace / first_package["path"], required)
    events = engine.store.events(state["id"])
    matrix = content.traceability_matrix(state, events, package_verified=bool(first_cold.get("passed")))
    business.trace(matrix, state, events, first_cold)
    state["traceability"] = matrix
    engine._artifact(
        state, node_id, "review", "traceability.json", "需求证据追溯矩阵",
        content.dump(matrix), "需求 → 任务 → 测试 → 检查 → 产物 → 事件",
    )
    engine._artifact(
        state, node_id, "review", "traceability.md", "追溯矩阵说明",
        content.traceability_markdown(matrix), "逐条列出可核查的编号链",
    )

    # 把追溯矩阵并入交付包后再封存一次，避免 ZIP 内缺少最终证据。
    package = _build_package(engine, state)
    archive_path = workspace / package["path"]
    verifier = engine._agents(state, node_id, [{
        "role": "verifier", "label": "冷启复验",
        "instruction": "把最终 ZIP 解压到全新目录，重跑测试、跨进程验证持久化并核对校验和。",
        "context": {"package": {key: package[key] for key in ("filename", "size", "sha256", "file_count")}},
        "work": lambda: {
            "summary": "最终 ZIP 已完成冷启动测试与跨进程持久化复验。",
            "cold_start": _cold_start(archive_path, required),
            "checksum": sha256(archive_path.read_bytes()).hexdigest(),
        },
    }])[0]
    cold = verifier["output"].get("cold_start") or {}
    checksum_ok = verifier["output"].get("checksum") == package["sha256"]
    package["cold_start"] = {
        key: cold.get(key) for key in ("passed", "returncode", "tests", "manifest_verified", "cases")
    }
    package["cold_start"]["persistence"] = cold.get("persistence") or {}
    package["cold_start"]["output"] = (cold.get("output") or "")[-12000:]
    package["traceability"] = matrix["summary"]
    package["verified"] = bool(
        cold.get("passed") and cold.get("manifest_verified") and checksum_ok
        and matrix["summary"]["verified"] == matrix["summary"]["requirements"]
    )
    package["manifest_sha256"] = sha256(package["manifest"].encode("utf-8")).hexdigest()
    state["package"] = package
    engine._artifact(state, node_id, "release", "10-manifest.sha256", "交付包校验和清单", package["manifest"], "包内文件 SHA-256")
    persistence = package["cold_start"].get("persistence") or {}
    report = f"""# ZIP 封存复验报告

## 交付包
- 文件：`{package['filename']}`
- 大小：{package['size']} 字节
- 文件数：{package['file_count']}
- SHA-256：`{package['sha256']}`

## 冷启动复验
- 解压目录：全新临时目录
- 复验命令：`python -m unittest discover -s solution/tests -v`
- 结果：{'通过' if cold.get('passed') else '失败'}
- 用例数：{cold.get('tests', 0)}
- 跨进程持久化：{'通过' if persistence.get('passed') else '未通过'}（{persistence.get('commands', 0)} 次 CLI 调用）
- 校验和复核：{'一致' if checksum_ok else '不一致'}

## 追溯闭环
- 需求闭合：{matrix['summary']['verified']} / {matrix['summary']['requirements']} 条
- 任务：{matrix['summary']['tasks']} 个；检查：{matrix['summary']['checks']} 项；产物：{matrix['summary']['artifacts']} 份；事件：{matrix['summary']['events']} 条
- 矩阵：见 `artifacts/traceability.json` 与 `artifacts/traceability.md`

```text
{(cold.get('output') or '').strip()}
```
"""
    engine._artifact(state, node_id, "release", "10-release-report.md", "ZIP 封存复验报告", report, "交付包、冷启动与追溯闭环结果")
    engine._artifact(state, node_id, "release", "release.json", "发布数据", content.dump(package), "包元数据与复验结果")
    engine._check(state, node_id, "archive", "ZIP 已生成", archive_path.is_file() and package["size"] > 0, f"{package['size']} 字节")
    engine._check(state, node_id, "checksum", "包校验和复核一致", checksum_ok, package["sha256"][:16])
    engine._check(state, node_id, "manifest", "逐文件复核 ZIP 清单", bool(cold.get("manifest_verified")), f"{package['file_count'] - 1} 个文件")
    engine._check(state, node_id, "cold_start", "冷启动测试通过", bool(cold.get("passed")), f"{cold.get('tests', 0)} 个用例")
    engine._check(state, node_id, "persistence", "跨进程数据持久化通过", bool(persistence.get("passed")), f"{persistence.get('commands', 0)} 次 CLI 调用")
    engine._check(
        state, node_id, "traceability", "需求到证据的追溯链闭合",
        matrix["summary"]["verified"] == matrix["summary"]["requirements"],
        f"{matrix['summary']['verified']} / {matrix['summary']['requirements']} 条需求",
    )
    engine._node(state, node_id)["summary"] = (
        f"封存复验{'通过' if package['verified'] else '未通过'}，冷启动执行 {cold.get('tests', 0)} 个用例，"
        f"{matrix['summary']['verified']} 条需求可追溯。"
    )


_HANDLERS = {
    "intake": intake,
    "meeting": meeting,
    "spec": spec,
    "planning": planning,
    "design_review": design_review,
    "coding": coding,
    "api_test": api_test,
    "e2e_test": e2e_test,
    "review": review,
    "release": release,
}
