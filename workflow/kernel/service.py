"""内核门面：供 HTTP 工作台、验证脚本和测试共用。

工作台原有 ``WorkflowEngine`` 负责六阶段作业；本类只暴露演示文稿里的
B01–B06 内核能力，两者共享同一个 SQLite 文件，但表前缀和运行编号互不干扰。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .contracts import (
    DESIGN_BLOCKS,
    DISCUSSION_STAGES,
    ROLE_LABELS,
    TASK_MODES,
    demo_spec,
)
from .discussion import run_discussion_demo
from .errors import PlanError
from .orchestrator import TaskOrchestrator
from .replay import causal_trace, report as replay_report
from .store import KernelStore

KERNEL_VERSION = "2026.12.10"


class KernelService:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.store = KernelStore(self.db_path)
        self.orchestrator = TaskOrchestrator(self.store)

    # ------------------------------------------------------------ 元信息

    def info(self) -> dict:
        return {
            "name": "通用多智能体协作开发平台 · 内核",
            "version": KERNEL_VERSION,
            "modules": {
                "B01": "规格规划器：base / enhanced / hybrid，Kahn 拓扑与 input_hash",
                "B02": "任务编排器：依赖刷新、派发、decision / checkpoint / join、重试与恢复",
                "B03": "共享黑板：计划修订、任务事件、模型调用、圆桌留言与检查点",
                "B04": "执行网关：候选文件、写入范围、摘要、测试聚合与 candidate_commit",
                "B05": "工作台：同一批持久化记录投影为任务图、时间线与回放报告",
                "B06": "质量门：ACCEPT / REJECT / REVALIDATION_REQUIRED",
            },
            "capabilities": [
                "规范化 JSON + SHA-256 内容寻址",
                "计划修订 CAS 与 input_hash 校验",
                "三种规划模式与模型补充回退",
                "READY / BLOCKED / WAITING_DEPENDENCY 调度",
                "decision / checkpoint / join 控制节点",
                "普通重试、预算耗尽与技术中断恢复",
                "圆桌留言派发边界与回复登记",
                "事件回放、因果回溯与观测汇总",
                "讨论八阶段、异议复核、有条件收敛",
                "R1 需求基线与设计基线冻结",
            ],
            "modes": list(TASK_MODES),
            "discussion_stages": list(DISCUSSION_STAGES),
            "roles": ROLE_LABELS,
            "design_blocks": list(DESIGN_BLOCKS),
            "verify_command": "python workflow_runtime/verify_contracts.py",
            "api_prefix": "/api/kernel",
        }

    # ------------------------------------------------------------ 运行

    def list_runs(self) -> dict:
        return {"runs": self.orchestrator.list_runs()}

    def create_run(self, title: str | None = None, mode: str = "enhanced",
                   spec: Any = None, supplement: Any = None,
                   run_id: str | None = None) -> dict:
        if mode not in TASK_MODES:
            raise PlanError("mode 必须是 base、enhanced 或 hybrid。")
        spec = spec if spec is not None else demo_spec()
        if not isinstance(spec, dict):
            raise PlanError("spec 必须是 JSON 对象。")
        return self.orchestrator.create(
            (title or "内核演示运行").strip()[:120] or "内核演示运行",
            spec, mode=mode, supplement=supplement, run_id=run_id,
        )

    def get_run(self, run_id: str, include_events: bool = True) -> dict:
        return self.orchestrator.snapshot(run_id, include_events=include_events)

    def step(self, run_id: str) -> dict:
        return self.orchestrator.step(run_id)

    def run_all(self, run_id: str, max_steps: int = 200) -> dict:
        return self.orchestrator.run(run_id, max_steps=max_steps)

    def recover(self, run_id: str, task_id: str | None = None) -> dict:
        if task_id:
            return self.orchestrator.recover_technical_failure(run_id, task_id)
        return self.orchestrator.recover(run_id)

    def queue_message(self, run_id: str, task_id: str, content: str,
                      role: str = "host") -> dict:
        return self.orchestrator.queue_message(run_id, task_id, content, role)

    def events(self, run_id: str, after: int = 0) -> dict:
        run = self.store.get_run(run_id)
        return {
            "run_id": run_id,
            "version": run["version"],
            "events": self.store.events(run_id, after=after),
        }

    def calls(self, run_id: str, output_hash: str | None = None) -> dict:
        if output_hash:
            return causal_trace(self.store, run_id, output_hash)
        return self.orchestrator.calls(run_id)

    def replay(self, run_id: str) -> dict:
        return replay_report(self.store, run_id)

    def delete_run(self, run_id: str) -> dict:
        self.store.delete_run(run_id)
        return {"deleted": run_id}

    def demo(self, mode: str = "enhanced", max_steps: int = 200) -> dict:
        run = self.create_run("校园二手交易 · 内核演示", mode=mode)
        finished = self.run_all(run["run_id"], max_steps=max_steps)
        finished["replay"] = self.replay(run["run_id"])
        return finished

    def discussion_demo(self, idea: str | None = None) -> dict:
        text = (idea or "为校园二手交易做一个可追溯的小程序闭环。").strip()
        return run_discussion_demo(text[:500] or "为校园二手交易做一个可追溯的小程序闭环。")

    def verify(self) -> dict:
        from .verification import run_verification

        return run_verification()
