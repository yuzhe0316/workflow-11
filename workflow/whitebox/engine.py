"""白盒 10 节点流水线引擎。

设计要点：
- 复用现有 `RunStore` 的事件、快照、检查点与回放能力，不另起数据库。
- 运行 ID 使用 `wb-` 前缀，HTTP 层据此把请求路由到本引擎，旧六阶段引擎不受影响。
- 方案阶段并发，多席编排、分工实现与验证，多席并发评审；Agent 的提示词、输出、耗时与产物全部持久化。
- 节点完成后写入 `node.completed` 与 `gate.checked`；全部完成后写 `run.completed`。
- 产物真实落盘到 `data/whitebox/<run-id>/`，发布节点生成真实 ZIP 并冷启动复验。
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from threading import Lock, RLock
from uuid import uuid4

from ..engine import InvalidOutput, WorkflowError, required_text
from ..provider import ProviderError, supports_web_generation
from ..store import utcnow
from ..architecture import GENERATED, SPLIT
from . import content, handlers, nodes, quality, router, versions, experience, traceability_view
from .request_ledger import Ledger


LOGGER = logging.getLogger(__name__)

DEFAULT_IDEA = "请提出一个面向日常学习或协作的轻量软件需求，列出假设和适用场景。"
IMAGE_SUFFIXES = {".md", ".json", ".txt", ".py", ".sha256", ".csv", ".toml", ".yaml", ".yml", ".log", ".html", ".js", ".css"}
# 每个 Agent 的上下文预算。超出后先做结构化压缩，再按预算裁剪，
# 避免“上下文爆炸”把每次调用都变成整库转储。
PROMPT_CONTEXT_BUDGET = 4200
IDEA_PROMPT_LIMIT = 800


class WhiteboxError(WorkflowError):
    """白盒流水线的可预期错误。"""


from . import stability


class WhiteboxEngine:
    def __init__(self, store, root=None, provider=None):
        self.provider = provider or (lambda: None)
        self.store = store
        self.ledger = Ledger(store)
        versions.install(store)
        self.full_access = set()  # Never restore host-wide access from persisted state.
        self.root = Path(root) if root else Path(store.path).resolve().parent / "whitebox"
        self._guard = Lock()
        self._run_locks: dict[str, RLock] = {}

    # ------------------------------------------------------------------ 运行生命周期

    def _lock(self, run_id):
        with self._guard:
            return self._run_locks.setdefault(run_id, RLock())

    def _load(self, run_id):
        state = self.store.get(run_id)
        if state is None or state.get("flow") != nodes.WORKFLOW_ID:
            raise WhiteboxError("没有找到该白盒运行。", 404, "not_found")
        return state

    def _append(self, state, event_type, title, details=None, **kwargs):
        if state.get("variant") in GENERATED and event_type not in ("agent.started", "artifact.created"):
            stability.refresh(self, state)
            if event_type == "node.failed" and (state.get("pause") or {}).get("reason") in (
                    "stalled", "review_dispute", "retry_limit") and not (
                    state.get("review_hold") and not state["review_hold"]["escalated"]):
                candidate = versions.recovery_base(self, state)
                if candidate:
                    details = dict(details or {}, recovery_base=candidate)
        return self.store.append(state, event_type, title, details, **kwargs)

    def recover_interrupted(self):
        stability.recover(self)

    def project_provider(self, state):
        permission = state.get("permission", "")
        if permission == "full" and state["id"] not in self.full_access:
            raise WhiteboxError("完全访问授权已过期，请从桌面确认后再继续。", 403, "permission_expired")
        return self.run_provider(state.get("service_id", ""), state.get("model", ""),
                                 reasoning=state.get("reasoning", ""), permission=permission)

    def run_provider(self, service_id="", model="", *, reasoning="", permission=""):
        hub = self.provider()
        if not service_id and not model:
            return hub
        if not hasattr(hub, "for_run"):
            raise WhiteboxError("当前环境不支持切换项目模型。", code="invalid_service")
        try:
            if service_id == "@codex":
                return hub.for_run(service_id, model, reasoning=reasoning, permission=permission)
            return hub.for_run(service_id, model)
        except ValueError as error:
            raise WhiteboxError(str(error), code="invalid_service") from None

    def create_run(self, title, idea, input_mode="own", review_policy="auto", source_id="", variant="web", revision="",
                   *, service_id="", model="", request_limit=50, reasoning="", permission="", confirmed=False, architecture=None,
                   resource_limits=None, previous_id=""):
        if previous_id and (source_id or variant not in GENERATED):
            raise WhiteboxError("沿用规格与重新规划只能选择一种。", code="invalid_source")
        if previous_id:
            source = self._load(previous_id)
            if source["variant"] not in GENERATED:
                raise WhiteboxError("原项目不支持跨架构迭代。", code="invalid_source")
        if service_id == "@codex" and not model:
            model = self.run_provider(service_id, model, reasoning=reasoning, permission=permission).selected_model
        if permission == "full" and not confirmed:
            raise WhiteboxError("请在桌面端确认完全访问范围。", 403, "permission_required")
        if service_id != "@codex" and (permission or reasoning):
            raise WhiteboxError("仅原生 Codex 支持推理强度与工具权限。")
        if variant not in ("web", "cli", *GENERATED):
            raise WhiteboxError("不支持的交付版本。", code="invalid_variant")
        if variant in ("resource", "rest") and (not isinstance(architecture, dict) or
                architecture.get("domain") not in ("reservation", "marketplace", "registry", "exchange") or
                architecture.get("kind") != ("rest_api" if variant == "rest" else "split_web")):
            raise WhiteboxError("请先通过对话确认工程形态与业务约束。", code="invalid_variant")
        if variant not in GENERATED and (service_id or model):
            raise WhiteboxError("该流程不支持指定模型。", code="invalid_service")
        if (variant == "custom" or (variant in SPLIT and service_id)) and not supports_web_generation(
                self.run_provider(service_id, model, reasoning=reasoning, permission=permission)):
            raise WhiteboxError("按需生成需要为所有网页研发角色配置可用的模型服务。", code="provider_required")
        if variant == "custom" and not source_id and not (idea or "").strip():
            raise WhiteboxError("请填写要生成的应用需求。", code="missing_idea")
        if source_id:
            with self._lock(source_id):
                source = self._load(source_id)
                if source.get("flow") != "whitebox" or source["nodes"][2]["status"] != "completed":
                    raise WhiteboxError("请先完成方案设计。", code="missing_spec")
                if (variant == "custom") != (source.get("variant") == "custom") or variant in SPLIT or source.get("variant") in SPLIT:
                    raise WhiteboxError("按需项目与模板的规格不兼容，请新建运行。", code="invalid_variant")
                idea, input_mode = source["idea"], source["input_mode"]
                inherited = []
                for item in source["artifacts"]:
                    if item["node"] in nodes.NODE_IDS[:3]:
                        path = self._workspace(source) / item["path"]
                        if not path.is_file():
                            raise WhiteboxError("原方案文件缺失。", code="missing_spec")
                        data = path.read_text(encoding="utf8")
                        if sha256(data.encode()).hexdigest() != item["sha256"]:
                            raise WhiteboxError("原方案文件已变更。", code="invalid_spec")
                        inherited.append((item, data))
        if input_mode not in ("own", "assisted"):
            raise WhiteboxError("请选择需求输入方式。", code="invalid_run")
        if review_policy not in ("auto", "strict"):
            raise WhiteboxError("审核策略只支持自动门禁或关键节点人工确认。", code="invalid_run")
        if input_mode == "assisted" and (not isinstance(idea, str) or not idea.strip()):
            idea = DEFAULT_IDEA
        try:
            idea = required_text(idea, "需求", 12000)
            title = required_text(title or idea[:40], "标题", 120)
        except InvalidOutput as exc:
            raise WhiteboxError(str(exc), code="invalid_run") from None

        run_id = f"wb-{uuid4().hex[:10]}"
        state = {
            "id": run_id,
            "variant": variant,
            "service_id": service_id,
            "reasoning": reasoning,
            "architecture": architecture,
            "permission": permission,
            "model": model,
            "revision": revision,
            "multi_execution": True,
            "source_id": source_id,
            "executor_id": f"{run_id}/builder",
            "flow": nodes.WORKFLOW_ID,
            "title": title,
            "idea": idea,
            "version": 0,
            "created_at": utcnow(),
            "stage": nodes.NODES[0]["id"],
            "node": nodes.NODES[0]["code"],
            "status": "ready",
            "error": None,
            "input_mode": input_mode,
            "review_policy": review_policy,
            "waiting": None,
            "nodes": self._new_nodes(),
            "orchestration": self._new_orchestration(review_policy),
            "agent_runs": [],
            "artifacts": [],
            "checks": [],
            "defects": [],
            "attempts": [],
            "work_plan": [],
            "package": None,
        }
        if variant in GENERATED:
            state["iteration_schema"] = 1
            if variant == "custom":
                from .custom import configure
            else:
                from .split import configure
                state["storage_schema"] = 1
            configure(state)
            state["request_limit"] = stability.limit(request_limit)
            state["limits"] = stability.limits({} if resource_limits is None else resource_limits)
            if source_id or previous_id:
                # Replanning starts at intake and cannot carry forward a passing receipt.
                prior = self.ledger.summary(source["id"], source.get("request_limit", 50), source.get("limits"))
                state.update(budget_parent=source["id"], request_limit=prior["limit"], limits=prior["limits"])
                if previous_id:
                    try:
                        router.replan(self, source, state)
                        if variant in SPLIT:
                            from . import component_update
                            component_update.prepare(self, source, state)
                    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as error:
                        raise WhiteboxError("无法核对旧版源码与归档，请先恢复原文件。", code="invalid_source") from error
            if source_id:
                if not architecture:
                    state["architecture"] = source.get("architecture")
                if state["architecture"]:
                    try:
                        router.inherit(self, source, state)
                    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as error:
                        raise WhiteboxError("无法安全继承已封存版本，请先核对上版源码与交付包。", code="invalid_source") from error
            if state.get("architecture") or variant in SPLIT:
                state["experience"] = experience.select(self, state)
            router.configure(state)
            if state["architecture"] and variant == "custom":
                from .convergence import policy
                state["convergence"] = {"policy": policy(state["request_limit"])}
        self._workspace(state).mkdir(parents=True, exist_ok=True)
        if source_id:
            state.update(stage="planning", node="WB04")
            if source.get("research"):
                state["research"] = source["research"]
            for key in ("intake", "meeting", "spec"):
                state[key] = source[key]
            state["orchestration"]["blocks"][0].update(status="completed", inherited_from=source_id)
            for node, original in zip(state["nodes"][:3], source["nodes"]):
                node.update(status="completed", summary=original["summary"], checks=original["checks"],
                            inherited_from=source_id)
            state["checks"] = [check for node in state["nodes"][:3] for check in node["checks"]]
            for item, data in inherited:
                self._write_file(state, item["node"], item["kind"], item["path"], item["title"], data, item["summary"])
        self._append(state, "run.created", "新建白盒研发流水线", {
            "to_node": state["node"], "source_id": source_id, "previous_id": previous_id,
            "status": "ready",
            "flow": nodes.WORKFLOW_ID,
            "node_count": len(nodes.NODES),
            "block_count": len(nodes.BLOCKS),
            "review_policy": review_policy,
            "pipeline": [node["title"] for node in nodes.NODES],
            "blocks": [block["label"] for block in nodes.BLOCKS],
        })
        if variant in GENERATED:
            self.ledger.ensure_family(
                run_id,
                parent_id=state.get("budget_parent"),
                limit=state.get("request_limit", 50),
                limits=state.get("limits"),
            )
        if permission == "full":
            self.full_access.add(run_id)
        return self.get_run(run_id)

    @staticmethod
    def _new_orchestration(review_policy):
        return {
            "router": {
                "label": "总控 Router",
                "model": "whitebox/agent-runtime",
                "strategy": "多 Agent 设计 → 冻结规格 → 多席编排 → 分工编码与测试 → 独立审查与复验",
                "review_policy": review_policy,
                "created_at": utcnow(),
            },
            "blocks": [
                {
                    "id": block["id"],
                    "label": block["label"],
                    "lead": block["lead"],
                    "mission": block["mission"],
                    "handoff": block["handoff"],
                    "node_ids": list(block["nodes"]),
                    "status": "pending",
                    "lead_agent_id": None,
                    "started_at": None,
                    "finished_at": None,
                }
                for block in nodes.BLOCKS
            ],
        }

    @staticmethod
    def _new_nodes():
        return [
            {
                "id": node["id"],
                "code": node["code"],
                "title": node["title"],
                "role": node["role"],
                "role_label": node["role_label"],
                "depends_on": list(node["depends_on"]),
                "description": node["description"],
                "status": "pending",
                "attempt": 0,
                "started_at": None,
                "finished_at": None,
                "summary": "",
                "error": None,
                "agent_ids": [],
                "artifact_ids": [],
                "checks": [],
            }
            for node in nodes.NODES
        ]

    def list_runs(self):
        summaries = []
        lineage = versions.index(self.store)
        for state in self.store.list_runs():
            if state.get("flow") != nodes.WORKFLOW_ID:
                continue
            node_list = state.get("nodes") or []
            completed = sum(1 for node in node_list if node.get("status") == "completed")
            summaries.append({
                "id": state.get("id"),
                "lineage": lineage.get(state["id"]),
                "flow": nodes.WORKFLOW_ID,
                "title": state.get("title"),
                "status": state.get("status"),
                "version": state.get("version"),
                "created_at": state.get("created_at"),
                "updated_at": state.get("updated_at"),
                "stage": state.get("stage"),
                "node": state.get("node"),
                "error": state.get("error"),
                "review_policy": state.get("review_policy", "auto"),
                "progress": {"completed": completed, "total": len(node_list)},
            })
        summaries.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        return summaries

    def delete_run(self, run_id):
        if not isinstance(run_id, str) or not run_id:
            raise WhiteboxError("没有找到该白盒运行。", 404, "not_found")
        with self._lock(run_id):
            state = self._load(run_id)
            if state.get("status") == "running":
                raise WhiteboxError("节点正在执行，完成后再删除。", 409, "run_running")
            removed = self.store.delete_run(run_id)
            self.full_access.discard(run_id)
        if not removed:
            raise WhiteboxError("没有找到该白盒运行。", 404, "not_found")
        shutil.rmtree(self._run_root(run_id), ignore_errors=True)
        with self._guard:
            self._run_locks.pop(run_id, None)
        return {"deleted": run_id}

    # ------------------------------------------------------------------ 查询

    def get_run(self, run_id, at=None):
        state = self.store.get(run_id, at=at)
        if state is None or state.get("flow") != nodes.WORKFLOW_ID:
            raise WhiteboxError("没有找到该白盒运行或历史版本。", 404, "not_found")
        node_list = state.get("nodes") or []
        state["phases"] = [
            {
                "id": node["id"],
                "code": node["code"],
                "label": node["title"],
                "title": node["title"],
                "role": node.get("role"),
                "block": node.get("block"),
                "block_label": (nodes.block_of(node["id"]) or {}).get("label"),
                "status": node.get("status"),
                "summary": node.get("summary"),
                "depends_on": node.get("depends_on") or [],
                "agent_count": len({a.get("actor_id", a["id"]) for a in state["agent_runs"] if a["node"] == node["id"]}),
                "attempt": node.get("attempt", 0),
            }
            for node in node_list
        ]
        state["flow_label"] = nodes.WORKFLOW_LABEL
        state["flow_summary"] = nodes.WORKFLOW_SUMMARY
        current = next((node for node in node_list if node.get("status") in ("running", "failed")), None)
        if current is None:
            current = next((node for node in node_list if node.get("status") != "completed"), None)
        if state.get("status") == "waiting_human" and state.get("waiting"):
            state["node_label"] = state["waiting"].get("title") or "等待人工确认"
        elif current is not None:
            state["node_label"] = current["title"]
        else:
            state["node_label"] = node_list[-1]["title"] if node_list else "已完成"
        completed = sum(1 for node in node_list if node.get("status") == "completed")
        state["progress"] = {"completed": completed, "total": len(node_list)}
        receipts = []
        if at is None and state.get("variant") in GENERATED:
            state["lineage"] = versions.index(self.store, run_id).get(run_id)
            state["version_protection"] = versions.protection(self.store, run_id)
            state["permission_expired"] = state.get("permission") == "full" and run_id not in self.full_access
            stability.refresh(self, state, receipts=receipts)
        if at is None and state.get("variant") in GENERATED and state.get("status") == "completed":
            try:
                self.package_bytes(run_id)
            except WhiteboxError as error:
                state.update(delivery_status="invalid", invalid_reason=str(error))
            if state.get("delivery_status") == "verified":
                state["verified_memory"] = router.project_memory(state)
                if state["variant"] == "finance" or (state.get("architecture") or {}).get("domain") == "exchange":
                    from . import node_outputs
                    state["node_handoffs"] = node_outputs.read(self, state)
        state["resolution"] = stability.resolution(state)
        trace_view = traceability_view.build_requirement_trace(state)
        state["requirement_trace"] = trace_view
        state["coverage_audit"] = trace_view["coverage_audit"]
        state["digest"] = self._digest(state)
        state["events"] = self.store.events(run_id, through=state["version"])
        state["replay"] = at is not None
        if at is None:
            state["agent_receipts"] = receipts
        state["allowed_actions"] = [] if at is not None else self._allowed_actions(state)
        return {key: value for key, value in state.items() if not key.startswith("_")}

    @staticmethod
    def _allowed_actions(state):
        status = state.get("status")
        if state.get("variant") in GENERATED:
            if status == "completed":
                actions = ["check_browser"] if state["variant"] == "custom" and state.get("delivery_status") != "invalid" else []
                if state.get("architecture"):
                    actions.append("set_budget")
                return actions
            if status not in ("running", "cancelled"):
                special = ["set_budget"]
                if (state.get("budget") or {}).get("pending"):
                    return special + ["acknowledge_pending", "cancel"]
                if state.get("pause"):
                    return special + (["retry"] if state["pause"]["reason"] == "stalled" else []) + ["cancel"]
            else:
                special = []
        else:
            special = []
        if status in ("completed", "cancelled", "running"):
            return []
        if status == "waiting_human":
            return ["approve", "auto_continue", "cancel"] + special
        if status == "failed":
            return ["retry", "run_all", "cancel"] + special
        return ["run_all", "step", "cancel"] + special

    @staticmethod
    def _digest(state):
        """决策优先的执行摘要，避免查看者淹没在逐节点报告里。"""
        defects = state.get("defects") or []
        closed = sum(1 for item in defects if item.get("status") == "closed")
        tests = state.get("test_summary") or {}
        review = state.get("review") or {}
        package = state.get("package") or {}
        blocks = (state.get("orchestration") or {}).get("blocks") or []
        return {
            "defects": {
                "total": len(defects),
                "closed": closed,
                "open": len(defects) - closed,
                "blocking": sum(
                    1 for item in defects
                    if item.get("blocking") and item.get("status") != "closed"
                ),
            },
            "tests": {
                "unit": (tests.get("coding") or {}).get("tests", 0),
                "api": (tests.get("api") or {}).get("tests", 0),
                "e2e": (tests.get("e2e") or {}).get("tests", 0),
                "full": (tests.get("full") or {}).get("tests", 0),
            },
            "review": {
                "verdict": review.get("verdict"),
                "summary": review.get("summary"),
            },
            "package": {
                "filename": package.get("filename"),
                "size": package.get("size"),
                "sha256": package.get("sha256"),
                "cold_start": (package.get("cold_start") or {}).get("passed"),
                "tests": (package.get("cold_start") or {}).get("tests", 0),
            },
            "blocks": [
                {"id": block.get("id"), "label": block.get("label"), "status": block.get("status")}
                for block in blocks
            ],
        }

    # ------------------------------------------------------------------ 推进

    def step(self, run_id, expected_version=None):
        with self._lock(run_id):
            state = self._load(run_id)
            if expected_version is not None and state["version"] != expected_version:
                raise WhiteboxError("运行已更新，请刷新后再操作。", 409, "version_conflict")
            if state.get("status") == "cancelled":
                raise WhiteboxError("这次运行已取消。", 409, "run_cancelled")
            if state.get("status") == "completed":
                return self.get_run(run_id)
            if state.get("status") == "waiting_human":
                # 只有用户主动放行或切换全自动才能离开确认点。
                return self.get_run(run_id)

            if state.get("variant") in GENERATED:
                stability.refresh(self, state)
                if state.get("permission") == "full" and run_id not in self.full_access:
                    raise WhiteboxError("请在桌面端重新确认本项目的权限。", 403, "permission_required")
                if state.get("pause"):
                    raise WhiteboxError(state["pause"]["message"], 409, "run_paused")
            node = self._next_node(state)
            if node is None:
                return self.get_run(run_id)
            if state["variant"] in SPLIT and node["status"] == "failed" and node["id"] == "api_test":
                # Use the same trusted component revision path for retry and run_all.
                return self.command(run_id, "retry", state["version"])
            node.pop("reused_agent_ids", None)
            node.pop("redispatch", None)
            node.update(
                status="running",
                attempt=int(node.get("attempt") or 0) + 1,
                attempt_start=len(state["agent_runs"]),
                started_at=node.get("started_at") or utcnow(),
                finished_at=None,
                error=None,
                summary="",
                checks=[],
            )
            state.update(status="running", error=None, stage=node["id"], node=node["code"])
            self._append(state, "node.started", f"{node['code']} {node['title']}开始", {
                "node_id": node["id"],
                "code": node["code"],
                "title": node["title"],
                "role": node.get("role_label"),
                "depends_on": node.get("depends_on") or [],
                "attempt": node["attempt"],
            })
            start = len(state["artifacts"])
            node["proof"] = {"attempt": node["attempt"], "passed": False}
            try:
                workspace = self._workspace(state)
                if node["id"] not in nodes.NODE_IDS[:3]:
                    state.setdefault("executor_id", f"{run_id}/builder")
                    frozen = next((a for a in reversed(state["artifacts"]) if a["filename"] == "spec.json"), None)
                    path = self._workspace(state) / "artifacts/spec.json"
                    data = path.read_text(encoding="utf8") if path.is_file() else ""
                    if not frozen or sha256(data.encode()).hexdigest() != frozen["sha256"] or json.loads(data) != state.get("spec"):
                        raise WhiteboxError("冻结规格缺失或已变更，停止执行。", 409, "invalid_spec")
                    state["spec_hash"] = frozen["sha256"]
                node["proof"]["inputs"] = quality.handoff(state, node, workspace)
                if node["id"] == "intake" and state.get("architecture"):
                    self._artifact(state, "intake", "doc", "architecture.json", "需求与工程决策",
                                   content.dump(state["architecture"]), state["architecture"]["reason"])
                if state.get("variant") == "custom" and node["id"] == "review":
                    from .custom import check_dom, check_logic
                    for result in (check_dom(state["spec"], state["sources"]), check_logic(state["sources"])):
                        if result.get("issue"):
                            raise WhiteboxError(result["issue"], 409, "review_preflight")
                if node["id"] == "release":
                    if state.get("experience"):
                        self._artifact(state, "release", "doc", "engineering-patterns.json",
                                       "工程经验与适用条件", content.dump(experience.summary(state)),
                                       "本项目采用的工程参考，交付结论以本轮证据为准")
                    ledger = quality.dossier(state, self.store.events(run_id))
                    self._artifact(state, "release", "review", "quality.json", "交付前验收记录",
                                   content.dump(ledger), "各节点文件摘要、检查编号、返修分工与人工决策")
                if state.get("variant") in SPLIT:
                    from .split import run_node
                    run_node(self, state, node["id"])
                elif state.get("variant") == "custom":
                    from .custom import run_node
                    run_node(self, state, node["id"])
                else:
                    handlers.run_node(self, state, node["id"])
                failed = [check for check in node["checks"] if not check.get("passed")]
                if failed:
                    labels = "、".join(check.get("label") or check.get("id") for check in failed)
                    raise WhiteboxError(f"节点检查未通过：{labels}", 409, "gate_blocked")
                if node["id"] == "spec" and state.get("replan"):
                    state["impact"] = router.impact(state)
                    self._artifact(state, "spec", "doc", "impact.json", "版本变更与复验范围",
                                   content.dump(state["impact"]), "按条款与入口比对，旧版通过结论不沿用")
                if state["variant"] in GENERATED and node["id"] == "planning":
                    router.record_plan(state)
                quality.seal(state, node, workspace, start)
                state.pop("budget_blocked", None)
                state.pop("failure_signature", None)
                state.pop("_failure_groups", None)
                state.pop("retry_progress", None)
                node.update(status="completed", finished_at=utcnow())
                if not node.get("summary"):
                    node["summary"] = f"{node['title']}已完成。"
                # 门禁事件仍归属当前节点；随后的 node.completed 按旧引擎惯例
                # 先把状态推进到下一节点再落库，确保“待推进”状态不会丢。
                self._append(state, "gate.checked", f"{node['code']} 节点门禁通过", {
                    "gate": f"G-{node['code']}",
                    "node": node["code"],
                    "node_id": node["id"],
                    "passed": True,
                    "checks": [
                        {"id": check["id"], "label": check["label"], "passed": check["passed"]}
                        for check in node.get("checks") or []
                    ],
                    "computed_at": utcnow(),
                })
                following = nodes.next_node(node["id"])
                human_gate = bool(
                    following
                    and state.get("review_policy") == "strict"
                    and node["id"] in ("design_review", "review")
                )
                if following is None:
                    state.update(status="completed", stage=node["id"], node=node["code"], waiting=None)
                elif human_gate:
                    state.update(
                        status="waiting_human",
                        stage=node["id"],
                        node=node["code"],
                        waiting={
                            "node": node["id"],
                            "next": following["id"],
                            "next_code": following["code"],
                            "title": f"{node['title']}已通过，等待人工放行",
                            "description": (
                                f"下一节点是 {following['code']} {following['title']}。"
                                "可只放行本次，或跳过本次及后续人工确认。自动检查和缺陷复验始终执行。"
                            ),
                        },
                    )
                else:
                    state.update(status="ready", stage=following["id"], node=following["code"], waiting=None)
                self._append(state, "node.completed", f"{node['code']} {node['title']}完成", {
                    "before": "running",
                    "after": "completed",
                    "node_id": node["id"],
                    "code": node["code"],
                    "summary": node["summary"],
                    "artifact_ids": list(node.get("artifact_ids") or []),
                    "agent_ids": list(node.get("agent_ids") or []),
                    "checks": node.get("checks") or [],
                    "attempt": node["attempt"],
                    "next": following["code"] if following else None,
                    "human_gate": human_gate,
                })
                self._finish_block(state, node["id"])
                if human_gate:
                    self._append(state, "human.requested", f"请求人工放行 {following['code']} {following['title']}", {
                        "request_id": f"HR-{node['code']}",
                        "node_id": node["id"],
                        "block": nodes.block_id_of(node["id"]),
                        "next": following["code"],
                        "title": state["waiting"]["title"],
                        "description": state["waiting"]["description"],
                    })
                if following is None:
                    package = state.get("package") or {}
                    self._append(state, "run.completed", "已封存预览，待浏览器验收" if state["variant"] == "custom" else "白盒研发流水线交付完成", {
                        "decision": "preview" if state.get("variant") == "custom" else "released",
                        "request_id": package.get("id"),
                        "package": package.get("filename"),
                        "sha256": package.get("sha256"),
                        "cold_start": (package.get("cold_start") or {}).get("passed"),
                    })
            except Exception as error:  # noqa: BLE001 - 节点失败要落事件，不能把整个 HTTP 请求打成 500
                if node["id"] == "release":
                    state.pop("package", None)
                if not isinstance(error, (WhiteboxError, quality.EvidenceError)):
                    LOGGER.exception("Whitebox node %s failed", node["id"])
                reason = str(error)[:800] or type(error).__name__
                node["proof"].update(passed=False, reason=reason)
                node.update(status="failed", finished_at=utcnow(), error=reason)
                state.update(status="failed", error=reason)
                if state.get("variant") in GENERATED:
                    stability.failed(self, state, node, error)
                    router.diagnose(state, node, error)
                self._append(state, "node.failed", f"{node['code']} {node['title']}失败", {
                    "node_id": node["id"],
                    "code": node["code"],
                    "reason": reason,
                    "attempt": node["attempt"],
                })
            if state["status"] == "completed" and state["variant"] == "custom" and state.get("architecture"):
                return stability.handle(self, state, "check_browser", "", None)
            return self.get_run(run_id)

    def _next_node(self, state):
        node_list = state.get("nodes") or []
        for node in node_list:
            if node.get("status") == "failed":
                return node
        for node in node_list:
            if node.get("status") != "completed":
                return node
        return None

    def run_all(self, run_id, expected_version=None):
        snapshot = self.step(run_id, expected_version)
        steps = 1
        while snapshot.get("status") not in ("completed", "failed", "cancelled", "waiting_human") \
                and steps < len(nodes.NODES) + 2:
            snapshot = self.step(run_id)
            steps += 1
        return snapshot

    def _release_human_gate(self, state, action, note, command_id):
        """只解除人工等待。下一节点仍走正常的 step 和自动检查。"""
        waiting = state.get("waiting") or {}
        gate_id = waiting.get("node")
        gate = next((n for n in state["nodes"] if n["id"] == gate_id), None)
        target = self._next_node(state)
        following = nodes.next_node(gate_id)
        if (state.get("status") != "waiting_human" or gate_id not in ("design_review", "review")
                or not gate or gate["status"] != "completed" or not following or not target
                or target["status"] != "pending" or waiting.get("next") != target["id"]
                or target["id"] != following["id"]):
            raise WhiteboxError("当前没有可放行的关键节点。", 409, "nothing_to_approve")
        if not gate.get("checks") or not all(item.get("passed") for item in gate["checks"]):
            raise WhiteboxError("当前节点的自动检查未通过，无法继续。", 409, "gate_blocked")
        if gate_id == "review" and (
            (state.get("review") or {}).get("verdict") != "pass"
            or any(d.get("blocking") and d.get("status") != "closed" for d in state.get("defects", []))
        ):
            raise WhiteboxError("审查或阻塞缺陷复验尚未通过，无法继续。", 409, "gate_blocked")

        state.update(status="ready", waiting=None, error=None, stage=target["id"], node=target["code"])
        details = {
            "request_id": f"HR-{gate['code']}", "node_id": gate_id,
            "block": nodes.block_id_of(gate_id), "next": target["code"],
        }
        if action == "auto_continue":
            details.update(decision=action, skipped_human=True, previous_policy=state.get("review_policy"),
                           review_policy="auto", note=note or "用户选择跳过本次及后续人工确认，保留自动检查和缺陷复验")
            state.update(review_policy="auto", participation="auto")
            state.setdefault("orchestration", {}).setdefault("router", {})["review_policy"] = "auto"
            event, title = "decision.automatic", "按用户选择跳过人工确认，自动推进至交付"
        else:
            details.update(decision="approved", note=note or "确认评审证据与缺陷核销结果，放行下一节点")
            event, title = "human.approved", f"人工放行 {target['code']} {target['title']}"
        self._append(state, event, title, details, command_id=command_id, action=action)

    def command(self, run_id, action, expected_version=None, note="", command_id=None, **extra):
        canonical = {
            "run_all": "run_all", "run_auto": "run_all", "run_guided": "run_all",
            "step": "step", "advance": "step", "retry": "retry", "cancel": "cancel",
            "approve": "approve", "auto_continue": "auto_continue",
            **{key: key for key in stability.COMMANDS},
        }.get(action)
        if canonical is None:
            raise WhiteboxError("白盒流水线不支持这个操作。", 400, "unsupported_action")
        with self._lock(run_id):
            state = self._load(run_id)
            # 放行与受理回执原子写入。网络重试可读取现状，不会再次调用模型。
            if command_id:
                receipt = self.store.receipt(run_id, command_id)
                if receipt is not None:
                    if receipt != canonical:
                        raise WhiteboxError("命令标识已被使用。", 409, "duplicate_command")
                    return self.get_run(run_id)
            if expected_version is not None and state["version"] != expected_version:
                raise WhiteboxError("运行已更新，请刷新后再操作。", 409, "version_conflict")
            if state.get("variant") in GENERATED:
                stability.refresh(self, state)

            if canonical not in self._allowed_actions(state):
                raise WhiteboxError("当前状态不支持这个操作。", 409, "action_not_allowed")
            if state.get("permission") == "full" and canonical in ("run_all","step","retry","approve","auto_continue"):
                if extra.get("confirm_full") is True:
                    self.full_access.add(run_id)
                if run_id not in self.full_access:
                    raise WhiteboxError("请重新确认完全访问权限。", 403, "permission_required")
            if canonical in stability.COMMANDS:
                return stability.handle(self, state, canonical, note, command_id, extra.get("limits"))
            if canonical == "cancel":
                state.pop("pause", None)
                if state.get("status") == "cancelled":
                    return self.get_run(run_id)
                state.update(status="cancelled", error=None)
                self._append(state, "run.cancelled", "白盒运行已取消", {"note": note or "操作者取消"})
                return self.get_run(run_id)
            if canonical in ("approve", "auto_continue"):
                self._release_human_gate(state, canonical, note, command_id)
                if canonical == "auto_continue":
                    return self.run_all(run_id, state["version"])
                return self.get_run(run_id)
            if canonical == "retry":
                failed = next((node for node in state.get("nodes") or [] if node.get("status") == "failed"), None)
                if failed is None:
                    raise WhiteboxError("当前没有失败节点可重试。", 409, "nothing_to_retry")
                if (state.get("pause") or {}).get("reason") == "stalled":
                    stability.allow_retry(state, note)
                if state.get("variant") == "custom" and failed["id"] == "review" and note.strip():
                    from .custom import record_observation
                    record_observation(self, state, note.strip())
                if state.get("variant") in SPLIT and failed["id"] == "review" and note.strip():
                    from .split import frontend_revision
                    revision = frontend_revision(self, state, failed)
                    if revision:
                        label = "预约时限组件" if revision.get("policy")=="slot_start" else "前端组件"
                        self._append(state, "node.started", label + "已修订，保留原审查并重跑接口与浏览器验证", {
                            "node_id":"coding", "retry":True, "files":list(revision["after"]),
                        }, command_id=command_id, action=canonical)
                        return self.step(run_id)
                if state.get("variant") in SPLIT and failed["id"] == "api_test":
                    from .split import backend_revision
                    revision = backend_revision(self, state, failed)
                    if revision:
                        state["backend_revision"] = revision
                        failed.update(status="pending", error=None, summary="", checks=[], proof={})
                        failed = self._node(state, "coding")
                        state.update(status="ready", error=None, stage="coding", node=failed["code"])
                        failed.update(status="pending", error=None, summary="", checks=[], artifact_ids=[])
                        self._append(state, "node.started", "本地服务组件已修订，保留测试并重新装配", {
                            "node_id": "coding", "retry": True, "revision": revision,
                        }, command_id=command_id, action=canonical)
                        return self.step(run_id)
                failed.update(status="pending", error=None, summary="", checks=[], artifact_ids=[])
                state.update(status="ready", error=None, stage=failed["id"], node=failed["code"])
                self._append(state, "node.started", f"重试 {failed['code']} {failed['title']}", {
                    "node_id": failed["id"], "code": failed["code"], "retry": True,
                }, command_id=command_id, action=canonical)
                return self.step(run_id)
            if canonical == "step":
                return self.step(run_id)
            return self.run_all(run_id)

    # ------------------------------------------------------------------ 节点详情

    def node_detail(self, run_id, node_id):
        state = self.get_run(run_id)
        node = next((item for item in state.get("nodes") or [] if item["id"] == node_id), None)
        if node is None:
            raise WhiteboxError("没有找到该节点。", 404, "node_not_found")
        agent_ids = set(node.get("agent_ids") or [])
        agents = [item for item in state.get("agent_runs") or [] if item.get("id") in agent_ids]
        artifact_ids = set(node.get("artifact_ids") or [])
        artifacts = [
            self._artifact_payload(state, item)
            for item in state.get("artifacts") or []
            if item.get("id") in artifact_ids
        ]
        def belongs(event):
            # 有 node_id 的事件按 node_id 归属；node.completed 会先把快照推进到
            # 下一节点，不能再按事件顶层的 node 字段把它算到下一节点头上。
            details = event.get("details") or {}
            if "node_id" in details:
                return details.get("node_id") == node_id
            return event.get("node") == node["code"]

        events = [event for event in state.get("events") or [] if belongs(event)]
        reports = [
            item for item in artifacts
            if item.get("kind") in ("test", "review", "release")
            or "report" in item.get("filename", "").lower()
            or "复验" in item.get("title", "")
        ]
        gate = None
        for event in reversed(events):
            if event.get("type") == "gate.checked":
                gate = event.get("details")
                break
        return {
            "run_id": run_id,
            "node": node,
            "agents": agents,
            "artifacts": artifacts,
            "checks": node.get("checks") or [],
            "defects": [
                item for item in state.get("defects") or []
                if item.get("node_id") == node_id
            ],
            "events": events,
            "prompts": [
                {
                    "agent_id": item["id"],
                    "role": item.get("role"),
                    "label": item.get("label"),
                    "layer": item.get("layer"),
                    "block": item.get("block"),
                    "status": item.get("status"),
                    "prompt": item.get("prompt"),
                    "instruction": item.get("instruction"),
                    "context": item.get("context"),
                    "context_meta": item.get("context_meta"),
                    "output": item.get("output"),
                }
                for item in agents
            ],
            "reports": reports,
            "gate": gate,
        }

    def artifact_detail(self, run_id, artifact_id):
        state = self._load(run_id)
        record = next((item for item in state.get("artifacts") or [] if item["id"] == artifact_id), None)
        if record is None:
            raise WhiteboxError("没有找到该产物。", 404, "artifact_not_found")
        return self._artifact_payload(state, record)

    def _artifact_payload(self, state, record):
        payload = dict(record)
        if record.get("path"):
            root = self._workspace(state)
            path = root / record["path"]
            payload["content"] = None
            if path.suffix.lower() in IMAGE_SUFFIXES:
                for candidate in (path, root / ".versions" / record["sha256"]):
                    try:
                        if not candidate.is_file() or not candidate.resolve().is_relative_to(root.resolve()):
                            continue
                        data = candidate.read_bytes()
                    except OSError:
                        continue
                    if not record.get("byte_exact"):
                        data = data.replace(b"\r\n", b"\n")
                    if sha256(data).hexdigest() != record["sha256"]:
                        continue
                    text = data.decode("utf-8", errors="replace")
                    payload["content"] = text[:120_000] + ("\n\n…（内容过长，已截断）" if len(text) > 120_000 else "")
                    break
                if payload["content"] is None:
                    payload.update(unavailable=True, content="该版本文件已被替换或缺失，无法预览原始内容。")
        return payload

    def preview_bytes(self, run_id):
        from .preview import export
        with self._lock(run_id):
            state = self._load(run_id)
            if state["variant"] == "custom":
                stability.refresh(self, state)
            if (state["status"] not in ("failed","cancelled","waiting_human","ready","completed")
                    or state["variant"] not in GENERATED):
                raise WhiteboxError("当前状态不支持导出阶段性成果。", 409, "no_preview")
            try:
                return export(state, self._workspace(state))
            except (ValueError, OSError):
                raise WhiteboxError("没有完整且与登记摘要一致的预览成果。", 409, "no_preview") from None

    def package_bytes(self, run_id):
        state = self._load(run_id)
        package = state.get("package") or {}
        relative = package.get("path")
        if not relative or state.get("status") != "completed" or not package.get("verified"):
            raise WhiteboxError("交付包尚未生成。", 409, "package_not_ready")
        path = self._workspace(state) / relative
        if not path.is_file():
            raise WhiteboxError("交付包文件不存在。", 404, "package_missing")
        data = path.read_bytes()
        if sha256(data).hexdigest() != package.get("sha256"):
            raise WhiteboxError("交付包内容与封存记录不一致，请先恢复原始文件。", 409, "package_changed")
        return data, package.get("filename") or path.name

    # ------------------------------------------------------------------ 报告

    def report_markdown(self, run_id):
        state = self.get_run(run_id)
        spec = state.get("spec") or {}
        plan = state.get("plan") or {}
        review = state.get("review") or {}
        package = state.get("package") or {}
        defects = state.get("defects") or []
        blocks = (state.get("orchestration") or {}).get("blocks") or []
        closed_defects = sum(1 for item in defects if item.get("status") == "closed")
        requirements = spec.get("requirements") or (state.get("intake") or {}).get("requirements") or []
        req_table = "\n".join(
            f"| {item.get('id')} | {item.get('title')} | {item.get('priority', '')} | {item.get('acceptance', '')} |"
            for item in requirements
        ) or "| — | 尚未生成需求规格 | — | — |"
        nodes_table = "\n".join(
            f"| {node['code']} | {node['title']} | {node.get('status')} | {node.get('summary') or '—'} |"
            for node in state.get("nodes") or []
        )
        critical = " → ".join(plan.get("critical_path") or []) or "—"
        checks = [item for node in state["nodes"] for item in node.get("checks", [])]
        passed = sum(1 for item in checks if item.get("passed"))
        handovers = [e["title"] for e in state["events"] if e["type"] == "human.approved"
                     or (e.get("details") or {}).get("skipped_human")]
        policy = "关键节点人工确认" if state["review_policy"] == "strict" else "自动检查，无需人工确认"
        audit = " / ".join(handovers) or "暂无人工操作"
        evidence = "交付前验收记录见 artifacts/quality.json。" if any(
            a["path"] == "artifacts/quality.json" for a in state["artifacts"]) else ""
        tests = state.get("test_summary") or {}
        defect_rows = "\n".join(
            f"| {item.get('id')} | {item.get('severity')} | {item.get('type')} | {item.get('title')} | "
            f"{'已核销' if item.get('status') == 'closed' else '待处理'} |"
            for item in defects
        ) or "| — | — | — | 暂无登记缺陷 | — |"
        block_line = "；".join(
            f"{item.get('label')}（{item.get('status')}）" for item in blocks
        ) or "—"
        trace = state.get("traceability") or {}
        trace_summary = trace.get("summary") or {}
        trace_rows = "\n".join(
            f"| {item.get('id')} | {'、'.join(item.get('tasks') or [])} | "
            f"{len(item.get('checks') or [])} | {len(item.get('artifacts') or [])} | "
            f"{len(item.get('events') or [])} | {'闭合' if item.get('verified') else '未闭合'} |"
            for item in trace.get("requirements") or []
        ) or "| — | — | — | — | — | 尚未生成 |"
        if state.get("variant") in GENERATED:
            label = {"finance": "校园财务", "resource": "操作页面、后端和数据库", "rest": "仅后端接口和数据库，无操作页面"}.get(state["variant"], "独立网页")
            scope = (state["orchestration"]["router"]["strategy"] if state["variant"] in SPLIT
                     else (state.get("browser_evidence") or {}).get("summary", "浏览器行为尚未实测，当前仅可作预览。"))
            line = state.get("lineage") or {}
            origin = f"V{line['parent_number']}" if line.get("parent_number") else line.get("parent") or "初始版本"
            mode = "重新规划并验收" if state.get("replan") else "限定文件修改" if state.get("baseline") else "沿用规格" if state.get("source_id") else "首次设计"
            patterns = "、".join(row["title"] for row in experience.summary(state))
            update = state.get("component_update") or {}
            component_note = ""
            if update.get("status") in ("assembled", "planned"):
                action = "已装配" if update["status"] == "assembled" else "计划装配"
                component_note = (f"\n{action}　{'、'.join(update['changes'])}。"
                                  f"新增或修改 {len(update['changed'])} 个源码文件，"
                                  f"原样沿用 {len(update['retained'])} 个，移除 {len(update['removed'])} 个。"
                                  "各版本使用独立数据库，所有验收均须重新执行。\n")
            elif update:
                component_note = "\n" + update["reason"] + "\n"
            return f"""# {state["title"]} · {label}

项目版本 V{line.get('number', 1)} · {mode} · 来源 {origin}

## {"模型整理的方案摘要" if (state.get("architecture") or {}).get("boundary") else "需求与变更"}
{state["idea"]}

{state.get("revision") or "无补充变更"}
{component_note}

| 编号 | 需求 | 优先级 | 验收条件 |
| --- | --- | --- | --- |
{req_table}

## 多角色编排与检查
- 参考模式　{patterns or '本轮未记录'}。参考经验不代替当前交付包的独立验收。
- 运行方式：{policy}
- 决策记录：{audit}
- 关键路径：{critical}
- 预计工作量：{plan.get("total_hours", "—")} 人时
- 已通过检查：{passed} / {len(checks)}
- 源码复核：{review.get("summary", "待执行")}
- {scope}

| 编号 | 级别 | 类型 | 问题 | 状态 |
| --- | --- | --- | --- | --- |
{defect_rows}

## 项目交付
{evidence}

- 文件：{package.get("filename", "尚未生成")}
- SHA-256：{package.get("sha256", "—")}

| 节点 | 名称 | 状态 | 摘要 |
| --- | --- | --- | --- |
{nodes_table}
"""
        return f"""# {state.get('title')} · 白盒交付报告

> 流程：{nodes.WORKFLOW_LABEL} · 状态：{state.get('status')} · 版本：v{state.get('version')}

## 一、要做什么
- 原始需求：{state.get('idea')}
- 目标：{(state.get('intake') or {}).get('goal') or spec.get('summary') or '—'}

## 二、需求规格
| 编号 | 需求 | 优先级 | 验收条件 |
| --- | --- | --- | --- |
{req_table}

## 三、任务编排
- 运行方式：{policy}
- 决策记录：{audit}
- 分层编排：{block_line}
- 关键路径：{critical}
- 任务数：{len(plan.get('tasks') or state.get('work_plan') or [])}
- 总估算：{plan.get('total_hours', '—')} 人时

## 四、测试与审查
- 节点检查：{passed} / {len(checks)} 项通过
- 单元测试：{tests.get('coding', {}).get('tests', '—')} 个用例
- 接口测试：{tests.get('api', {}).get('tests', '—')} 个用例
- 端到端：{tests.get('e2e', {}).get('tests', '—')} 个场景
- 完整回归：{tests.get('full', {}).get('tests', '—')} 个用例
- 缺陷核销：{closed_defects} / {len(defects)} 条
- 审查结论：{review.get('verdict') or '待生成'} · {review.get('summary') or '—'}

### 缺陷台账
| 编号 | 级别 | 类型 | 缺陷 | 状态 |
| --- | --- | --- | --- | --- |
{defect_rows}

## 五、交付包
- 文件：{package.get('filename') or '尚未生成'}
- 大小：{package.get('size', '—')} 字节
- SHA-256：{package.get('sha256') or '—'}
- 冷启动复验：{'通过' if (package.get('cold_start') or {}).get('passed') else '未通过或未执行'}
- 跨进程持久化：{'通过' if ((package.get('cold_start') or {}).get('persistence') or {}).get('passed') else '未通过或未执行'}
- 包内文件：{package.get('file_count', '—')} 个

## 六、需求到证据的追溯
| 需求 | 任务 | 检查 | 产物 | 事件 | 状态 |
| --- | --- | --- | --- | --- | --- |
{trace_rows}

闭合 {trace_summary.get('verified', '—')} / {trace_summary.get('requirements', '—')} 条需求；
{evidence}结构化矩阵见交付包内 `artifacts/traceability.json`，交付回执见 `/api/runs/{state.get('id')}/receipt`。

## 七、节点进度
| 节点 | 名称 | 状态 | 摘要 |
| --- | --- | --- | --- |
{nodes_table}
"""

    # ------------------------------------------------------------------ 给节点处理器用的工具

    def _run_root(self, run_id):
        return self.root / run_id

    def _workspace(self, state):
        path = self._run_root(state["id"])
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _node(self, state, node_id):
        node = next((item for item in state.get("nodes") or [] if item["id"] == node_id), None)
        if node is None:
            raise WhiteboxError("节点不存在。", 404, "node_not_found")
        return node

    @staticmethod
    def _compact_context(value, depth=0):
        """把上游上下文压成“结论 + 证据索引”，而不是整段复制。"""
        if depth > 5:
            return "…"
        if isinstance(value, dict):
            return {key: WhiteboxEngine._compact_context(item, depth + 1) for key, item in value.items()}
        if isinstance(value, list):
            head = [WhiteboxEngine._compact_context(item, depth + 1) for item in value[:5]]
            if len(value) > 5:
                head.append(f"…共 {len(value)} 项，完整清单见上游产物")
            return head
        if isinstance(value, str):
            if len(value) > 240:
                return value[:240] + f"…（共 {len(value)} 字符，已压缩，完整内容见产物）"
            return value
        return value

    def _context_text(self, context):
        compact = self._compact_context(context or {})
        text = content.dump(compact)
        truncated = len(text) > PROMPT_CONTEXT_BUDGET
        if truncated:
            text = text[:PROMPT_CONTEXT_BUDGET] + "\n…（上下文超出预算，已裁剪；完整证据按产物编号检索）"
        return text, {
            "budget": PROMPT_CONTEXT_BUDGET,
            "chars": len(text),
            "truncated": truncated,
        }

    def _prompt_text(self, state, role, instruction, context):
        idea = str(state.get("idea") or "")
        idea_text = idea if len(idea) <= IDEA_PROMPT_LIMIT else (
            idea[:IDEA_PROMPT_LIMIT] + f"…（需求原文共 {len(idea)} 字符，已截断）"
        )
        context_text, meta = self._context_text(context)
        prompt = (
            f"你是白盒研发流水线中的「{role}」Agent。\n"
            "角色准则：只基于给定输入工作；结论必须可核验；不编造未提供的文件、测试或评审结果。\n"
            f"项目：{state.get('title')}\n"
            f"需求摘要：{idea_text}\n"
            f"上游上下文（预算 {meta['budget']} 字符，当前 {meta['chars']} 字符"
            f"{'，已压缩' if meta['truncated'] else ''}）：\n{context_text}\n"
            f"本次任务：{instruction}\n"
            "输出要求：返回结构化 JSON，包含 summary、关键结论和可执行建议。"
        )
        return prompt, meta

    def _lead(self, state, node_id, block_id, instruction, context, work):
        """区块主控 Agent：挂在区块首节点，向 Router 负责。"""
        block = nodes.BLOCK_BY_ID.get(block_id)
        if block is None:
            raise WhiteboxError("区块不存在。", 404, "block_not_found")
        record = self._agents(state, node_id, [{
            "role": f"lead_{block_id}",
            "label": block["lead"],
            "instruction": instruction,
            "context": context,
            "work": work,
            "layer": "lead",
            "block": block_id,
            "kind": f"block.{block_id}",
        }])[0]
        for item in (state.get("orchestration") or {}).get("blocks") or []:
            if item.get("id") == block_id:
                item.update(
                    status="active",
                    lead_agent_id=record["actor_id"],
                    started_at=item.get("started_at") or utcnow(),
                )
                break
        return record

    def _finish_block(self, state, node_id):
        block = nodes.block_of(node_id)
        if not block or block["nodes"][-1] != node_id:
            return
        for item in (state.get("orchestration") or {}).get("blocks") or []:
            if item.get("id") != block["id"]:
                continue
            item.update(status="completed", finished_at=utcnow())
            self._append(state, "decision.automatic", f"{block['label']}完成交接", {
                "node_id": node_id,
                "block": block["id"],
                "decision": "handoff",
                "handoff": item["handoff"],
            })
            return

    def _reviewers(self, state, node_id, specs):
        """评审席位独立于项目执行器，复验时复用相同席位身份。"""
        if node_id not in ("design_review", "review"):
            raise ValueError("只有评审节点可以派发审查任务")
        return self._agents(state, node_id, specs, review=True)

    def _agents(self, state, node_id, specs, review=False):
        """角色工作并行，区块协调及封存仍由执行器按顺序处理。"""
        # 网页按文件归属返修，模板按缺陷 ID 分配返修席。
        repair = (state.get("variant") == "custom" and node_id in ("review", "api_test")
                  and not review and all(step.get("role") in ("markup", "style", "logic") for step in specs))
        template_repair = (node_id == "review" and not review and
                           all(step["role"].startswith("fixer_") for step in specs))
        team = repair or template_repair or (node_id in ("planning", "coding", "api_test", "e2e_test") and all(
            step.get("layer") != "lead" for step in specs))
        single = not (team or review) and node_id not in nodes.NODE_IDS[:3]
        if single and len(specs) != 1:
            return [self._agents(state, node_id, [step])[0] for step in specs]
        node = self._node(state, node_id)
        records = []
        started_marks = []
        for spec in specs:
            agent_id = f"AG-{len(state['agent_runs']) + 1:02d}"
            actor = state["executor_id"] if single else agent_id
            if team:
                actor = f"{state['id']}/{node_id}/{spec['role']}"
                spec = dict(spec, layer="team", context={**spec.get("context", {}), "spec_hash": state["spec_hash"]})
            if review:
                actor = f"{state['id']}/{node_id}/{spec['role']}"
                spec = dict(spec, layer="review", context={**spec.get("context", {}), "spec_hash": state["spec_hash"]})
            if single:
                spec = dict(spec, role="builder", layer="execution",
                            label="项目执行 · " + spec["label"].replace(" Agent", "").replace("项目执行", "阶段计划"),
                            context={**spec.get("context", {}), "spec_hash": state["spec_hash"],
                                     "variant": state.get("variant", "cli")})
            prompt, context_meta = self._prompt_text(
                state, spec.get("label") or spec["role"], spec["instruction"], spec.get("context") or {})
            record = {
                "id": agent_id,
                "actor_id": actor,
                "node": node_id,
                "role": spec["role"],
                "label": spec.get("label") or spec["role"],
                "layer": spec.get("layer") or "worker",
                "block": spec.get("block") or nodes.block_id_of(node_id),
                "parent": spec.get("parent") or (f'{state["id"]}/{nodes.block_id_of(node_id)}/lead' if state.get("architecture") else None),
                "status": "running",
                "started_at": utcnow(),
                "finished_at": None,
                "duration_ms": None,
                "model": "whitebox/agent-runtime",
                "prompt": prompt,
                "instruction": spec["instruction"],
                "context": spec.get("context") or {},
                "context_meta": context_meta,
                "summary": "",
                "output": None,
            }
            if spec.get("route_signature"):
                record["route_signature"] = spec["route_signature"]
                record["model"] = spec["model"]
            state["agent_runs"].append(record)
            node.setdefault("agent_ids", []).append(agent_id)
            records.append(record)
            started_marks.append(time.perf_counter())
            self._append(state, "agent.started", f"派发给{record['label']}", {
                "agent_id": agent_id, "actor_id": record["actor_id"],
                "node_id": node_id,
                "role": record["role"],
                "label": record["label"],
                "layer": record["layer"],
                "block": record["block"],
                "kind": spec.get("kind") or node_id,
                "context_meta": context_meta,
                "prompt": prompt[:6000],
                "instruction": spec["instruction"][:2000],
            })

        def execute(index):
            step, actor = specs[index], records[index]
            try:
                if state.get("variant") in GENERATED:
                    with self.ledger.track(state["id"], node_id, actor["role"], actor["id"],
                                           state.get("request_limit", 50), state.get("limits")):
                        output = step["work"]()
                else:
                    output = step["work"]()
                if not isinstance(output, dict):
                    output = {"summary": str(output)}
            except ProviderError as error:
                output = {"summary": str(error), "error": str(error),
                          "_reason": error.reason, "_usage": error.usage or {}}
            except Exception as error:
                output = {"summary": f"{type(error).__name__}: {error}", "error": str(error)}
                if getattr(error, "audit", None):
                    output["_coverage_audit"] = error.audit
            return output, time.perf_counter(), utcnow()

        def completed():
            if single:
                yield 0, execute(0)
                return
            parallel = state.get("orchestration", {}).get("router", {}).get("parallelism", 8)
            with ThreadPoolExecutor(max_workers=min(parallel, max(1, len(specs)))) as pool:
                tasks = {pool.submit(execute, i): i for i in range(len(specs))}
                # Persist each finished seat immediately. Return records in dispatch order.
                for task in as_completed(tasks):
                    yield tasks[task], task.result()

        failures = []
        reasons = []
        for index, (output, ended, finished_at) in completed():
            record = records[index]
            failed = bool(output.get("error"))
            record.update(
                status="failed" if failed else "completed",
                finished_at=finished_at,
                duration_ms=max(1, int((ended - started_marks[index]) * 1000)),
                summary=output.get("summary") or ("执行失败" if failed else "已完成"),
                output=output,
                model=output.get("_model") or record["model"],
                usage=output.get("_usage") or {},
            )
            details = {
                "agent_id": record["id"], "actor_id": record["actor_id"],
                "node_id": node_id,
                "role": record["role"],
                "label": record["label"],
                "layer": record["layer"],
                "block": record["block"],
                "summary": record["summary"],
                "duration_ms": record["duration_ms"],
                "model": record["model"],
                "context_meta": record["context_meta"],
                "artifacts": output.get("files") or output.get("artifacts") or [],
            }
            if failed:
                if output.get("_coverage_audit"):
                    state["coverage_audit"] = output["_coverage_audit"]
                details["reason"] = output.get("error")
                if output.get("_reason"):
                    details["failure_kind"] = output["_reason"]
                if state.get("variant") in GENERATED and output.get("error") not in reasons:
                    reasons.append(output["error"])
                failures.append(record["label"])
                self._append(state, "agent.failed", f"{record['label']}失败", details)
            else:
                self._append(state, "agent.completed", f"{record['label']}已返回", details)
        if failures:
            detail = " ".join(str(reason)[:180] for reason in reasons)
            raise WhiteboxError(f"{'、'.join(failures)}未完成。{detail}", 500, "agent_failed")
        return records

    def _write_file(self, state, node_id, kind, relative, title, text, summary=""):
        node = self._node(state, node_id)
        workspace = self._workspace(state)
        # DiffGate：只允许写入本运行的三个授权目录，拒绝绝对路径与 ../ 越界。
        normalized = Path(relative).as_posix()
        parts = Path(normalized).parts
        if (
            Path(normalized).is_absolute()
            or ".." in parts
            or not normalized.startswith(("solution/", "artifacts/", "dist/"))
        ):
            raise WhiteboxError(
                f"产物越过授权写入范围：{relative}", 403, "write_scope"
            )
        target = workspace / normalized
        target.parent.mkdir(parents=True, exist_ok=True)
        encoded = text if isinstance(text, bytes) else text.encode("utf-8")
        if target.is_file():
            old = next((a for a in reversed(state["artifacts"]) if a["path"] == normalized), None)
            if old and old["sha256"] != sha256(encoded).hexdigest():
                # 独立于 solution 与 artifacts，回放可追溯原件，交付包不含旧代码。
                before = target.read_bytes()
                if not old.get("byte_exact"):
                    before = before.replace(b"\r\n", b"\n")
                if sha256(before).hexdigest() != old["sha256"]:
                    raise quality.EvidenceError(f"不能覆写发生变更的文件 · {normalized}")
                versions = workspace / ".versions"
                versions.mkdir(exist_ok=True)
                if not versions.resolve().is_relative_to(workspace.resolve()):
                    raise quality.EvidenceError("历史产物目录越界")
                archive = versions / old["sha256"]
                if not archive.exists():
                    with archive.open("xb") as saved:
                        saved.write(before)
        target.write_bytes(encoded)
        record = {
            "id": f"A-{len(state['artifacts']) + 1:02d}",
            "node": node_id,
            "kind": kind,
            "title": title,
            "filename": Path(relative).name,
            "path": relative.replace("\\", "/"),
            "size": len(encoded),
            "byte_exact": True,
            "sha256": sha256(encoded).hexdigest(),
            "summary": summary,
            "created_at": utcnow(),
        }
        state["artifacts"].append(record)
        node.setdefault("artifact_ids", []).append(record["id"])
        return record

    def _artifact(self, state, node_id, kind, filename, title, text, summary=""):
        safe = Path(filename).name
        return self._write_file(state, node_id, kind, f"artifacts/{safe}", title, text, summary)

    def _check(self, state, node_id, key, label, passed, detail=""):
        node = self._node(state, node_id)
        record = {
            "id": f"CHK-{len(state['checks']) + 1:02d}",
            "node": node_id,
            "key": key,
            "label": label,
            "passed": bool(passed),
            "detail": detail,
            "at": utcnow(),
        }
        state["checks"].append(record)
        node.setdefault("checks", []).append(record)
        return record

    def _run_tests(self, state, pattern, label, select=None):
        solution = self._workspace(state) / "solution"
        command = [
            sys.executable, "-m", "unittest", "discover",
            "-s", str(solution / "tests"), "-p", pattern, "-v",
        ]
        if select:
            command.extend(["-k", select])
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            completed = subprocess.run(
                command,
                cwd=str(solution),
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
                env=env,
            )
            output = (completed.stdout or "") + (completed.stderr or "")
            matched = re.search(r"Ran (\d+) tests?", output)
            return {
                "label": label,
                "pattern": pattern,
                "passed": completed.returncode == 0,
                "returncode": completed.returncode,
                "tests": int(matched.group(1)) if matched else 0,
                "output": output[-20000:],
            }
        except (OSError, subprocess.SubprocessError) as error:
            return {
                "label": label,
                "pattern": pattern,
                "passed": False,
                "returncode": None,
                "tests": 0,
                "output": f"{type(error).__name__}: {error}",
            }
