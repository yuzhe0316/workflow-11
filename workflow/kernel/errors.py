"""内核错误码。

错误码与演示文稿中的判定保持一致，HTTP 层直接映射为状态码：

======================  ======  ==========================================
code                    status  含义
======================  ======  ==========================================
contract_invalid        400     返回体字段 / 值域 / 引用不合法
plan_invalid            400     任务图不完整、重复、自依赖或成环
execution_failed        422     执行器无法产出可复核候选
write_scope             403     候选文件越过授权写入范围
roundtable_closed       409     任务已过派发边界，留言不能再进入
REVISION_CONFLICT       409     计划或基线修订号不是最新
unknown_run             404     找不到运行
======================  ======  ==========================================
"""

from __future__ import annotations

from typing import Any


class KernelError(Exception):
    code = "kernel_error"
    status = 400

    def __init__(self, message: str, *, code: str | None = None,
                 status: int | None = None, details: Any = None):
        super().__init__(message)
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status
        self.details = details


class ContractError(KernelError):
    code = "contract_invalid"
    status = 400


class PlanError(KernelError):
    code = "plan_invalid"
    status = 400


class RevisionConflict(KernelError):
    code = "REVISION_CONFLICT"
    status = 409

    def __init__(self, message: str, latest_revision: int | None = None):
        super().__init__(message, details={"latest_revision": latest_revision})
        self.latest_revision = latest_revision


class ExecutionError(KernelError):
    code = "execution_failed"
    status = 422


class WriteScopeError(ExecutionError):
    code = "write_scope"
    status = 403


class RoundtableClosed(KernelError):
    code = "roundtable_closed"
    status = 409


class UnknownRun(KernelError):
    code = "unknown_run"
    status = 404
