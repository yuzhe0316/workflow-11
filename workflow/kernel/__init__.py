"""通用多智能体协作开发平台的内核实现。

本包按项目演示文稿（2026-12-10）拆成六个工作块的运行时：

* ``canonical``      规范化 JSON 与 SHA-256（内容寻址）
* ``contracts``      讨论 / 任务 / 计划 / 执行 / 设计契约校验
* ``planner``        B01 规划器：base / enhanced / hybrid 三种任务图
* ``store``          B03 共享黑板：计划修订、任务快照、事件、调用与留言
* ``executor``       B04 执行器：候选文件、写入范围与测试聚合
* ``quality_gate``   B06 质量门：ACCEPT / REJECT / REVALIDATION_REQUIRED
* ``orchestrator``   B02 任务编排：依赖刷新、派发、重试、恢复、圆桌
* ``discussion``     需求讨论八阶段状态机与 R1 / 设计基线
* ``service``        供 HTTP 工作台调用的门面
* ``verification``   11 项本地契约闭环检查
"""

from .canonical import canonical_json, sha256_text, sha256_value
from .errors import (
    ContractError,
    ExecutionError,
    KernelError,
    PlanError,
    RevisionConflict,
    RoundtableClosed,
)

__all__ = [
    "ContractError",
    "ExecutionError",
    "KernelError",
    "PlanError",
    "RevisionConflict",
    "RoundtableClosed",
    "canonical_json",
    "sha256_text",
    "sha256_value",
]
