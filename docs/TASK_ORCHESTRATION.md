# 任务编排内核（B01–B06）

本文件说明 `workflow/kernel/` 的实现口径。目标是让演示文稿（2026-12-10）
里的每一项内核能力都能在本地运行、回放和验证，同时不改变作业三已经冻结的
`workflow/engine.py`、`workflow/store.py` 与前端五视图。

## 1. 模块与职责

| 工作块 | 文件 | 职责 |
| --- | --- | --- |
| B01 规划器 | `planner.py` | 从规格生成 base / enhanced / hybrid 任务图，Kahn 拓扑排序，计划摘要 |
| B02 编排器 | `orchestrator.py` | 依赖刷新、单步派发、retry、中断恢复、decision / checkpoint / join、圆桌留言 |
| B03 共享黑板 | `store.py` | SQLite `kernel_*` 表：计划修订、任务事件、模型调用、留言、回复、检查点 |
| B04 执行网关 | `executor.py` | 候选文件、write_scope 校验、SHA-256、测试聚合、candidate_commit |
| B05 工作台 | `service.py` + `frontend/kernel.*` | 把同一批记录投影成任务图、时间线与回放报告 |
| B06 质量门 | `quality_gate.py` | ACCEPT / REJECT / REVALIDATION_REQUIRED，findings / defects |
| 公共 | `canonical.py` | 键排序、紧凑 UTF-8 JSON、SHA-256 内容寻址 |
| 公共 | `contracts.py` | 任务 / 计划 / 执行 / 讨论 / 设计契约校验与 `demo_spec()` |
| 公共 | `discussion.py` | 讨论八阶段、异议复核、有条件收敛、R1 与设计基线 |
| 公共 | `replay.py` | 事件重算、逐任务比对、按 output_hash 因果回溯与观测汇总 |
| 公共 | `verification.py` | 11 项本地契约闭环检查 |

内核使用同一个 SQLite 文件里的 `kernel_runs`、`kernel_plans`、`kernel_events`、
`kernel_calls`、`kernel_messages`、`kernel_replies`、`kernel_checkpoints` 表，
与原有 `runs / events / commands` 表并存。

## 2. 任务与计划契约

任务对象（`docs/contracts/task.schema.json`）：

- `task_id`：稳定编号，`^[A-Za-z][A-Za-z0-9_.-]{0,63}$`；
- `title` / `kind`：展示名与类型（design / operation / test / acceptance / integration / delivery / escalation / manual / control）；
- `depends_on`：只能引用计划内任务，不能自依赖；
- `req_refs` / `design_refs`：需求与设计条目来源；
- `required_test_ids`：质量门要求全部 PASS 的测试编号；
- `write_scope`：授权写入的相对路径前缀，越界返回 403；
- `retry_budget` / `timeout_seconds`：重试预算与单次执行超时；
- `control`：`none` / `decision` / `checkpoint` / `join`；
- `decision.pass_to` / `decision.fail_to`：decision 节点的两条分支；
- `estimate_minutes` / `simulate`：仅用于演示与验证的可选字段。

计划对象（`docs/contracts/task-plan.schema.json`）：

- `plan_version`、`revision`、`parent_plan_id`；
- `mode`：base / enhanced / hybrid；
- `spec_version`、`contract_version`；
- `tasks`、`order`、`input_hash`、`supplement_applied`。

`input_hash` 只覆盖 `tasks`、`spec_version`、`contract_version` 的规范化 JSON：

```python
sha256(canonical_json({
    "tasks": tasks,
    "spec_version": spec_version,
    "contract_version": contract_version,
}))
```

写入计划修订时比较 `expected_revision` 与最新修订号；不匹配返回
`409 REVISION_CONFLICT`，并携带 `latest_revision`。

## 3. 三种规划模式

| 模式 | 任务来源 |
| --- | --- |
| base | 数据模型、每个契约操作一条设计任务与一条实现任务、需求验收、集成/交付 |
| enhanced | 在 base 上拆分单元测试任务、推定写入范围（实现文件 + 测试文件） |
| hybrid | 在 enhanced 上只接受模型补充的估时和附加依赖；未知节点或成环时保留 enhanced 结果并令 `supplement_applied=false` |

演示规格 `contracts.demo_spec()` 生成 19 个 base 任务、23 个 enhanced 任务。

## 4. 调度状态机

普通任务：

```text
WAITING_DEPENDENCY --依赖全通过--> READY --派发--> RUNNING
RUNNING --候选返回--> REVIEWING --ACCEPT--> SUCCEEDED
REVIEWING --REJECT/REVALIDATION--> RETRYING --预算未耗尽--> READY
REVIEWING --预算耗尽--> FAILED
上游 FAILED/BLOCKED --> BLOCKED
```

控制节点：

- `decision`：等待依赖进入终态；全部 `SUCCEEDED` 走 pass 分支，否则走 fail 分支；
  未选中的分支写入 `blocked_paths`，保证后续不会被普通依赖规则误放行。
- `checkpoint`：依赖通过后保存计划版本、输入哈希和当前状态快照。
- `join`：全部依赖成功后自行汇合完成。

`step()` 每次只刷新依赖并派发一个 READY 任务；`run()` 循环执行，直到终态、
`max_steps` 或没有新事件。

## 5. 重试、中断与恢复

- 普通失败（执行异常或质量门 REJECT）消耗 `retry_budget`，经 `RETRYING` 回到
  `READY`，并生成新的 `attempt_id`；
- 预算耗尽写 `FAILED`，下游任务按依赖规则进入 `BLOCKED`；
- `recover()` 回收遗留的 `RUNNING` / `REVIEWING`：把原尝试标记 `INTERRUPTED`，
  任务回到 `READY`，**不消耗重试预算**；
- `recover_technical_failure(run_id, task_id)` 只针对 FAILED / BLOCKED 的任务做
  显式技术恢复，恢复后仍重新经过正常派发、执行和验收。

## 6. 执行网关（B04）

执行请求携带 `task_id` / `attempt_id`、`plan_version` / `input_hash`、
`input_snapshot`、`write_scope`、`required_test_ids` 和 `roundtable_messages`。

`TaskExecutor.execute()` 负责：

1. 调用 runner 得到 `files` / `checks`（默认 `MockFileRunner`，离线确定性）；
2. 校验每个候选文件的路径在 `write_scope` 内，否则抛 `WriteScopeError`；
3. 计算文件 SHA-256、字节数和 `candidate_commit`（按 path 排序后的内容摘要）；
4. 校验同一 `test_id` 的多个检查全部 PASS 才记 PASS；
5. 登记模型调用（输入 / 输出哈希、输入快照、用量、耗时）。

## 7. 质量门（B06）

判定顺序：

1. 存在阻断项 → `REJECT`；
2. 无阻断项，但计划版本 / 输入哈希 / 运行修订过期 → `REVALIDATION_REQUIRED`；
3. 其余 → `ACCEPT`，保留非阻断发现。

阻断项包括：任务所有者不一致、计划拓扑序不完整、规定测试缺失或未通过、
没有可复核产物、candidate_commit 不匹配、产物越过写范围、执行器登记的违规、
历史未关闭的阻断缺陷。

质量门只返回 `findings` / `defects` / `events`，由 B02 根据 `decision` 推进状态。

## 8. 圆桌留言

- `POST /api/kernel/runs/{id}/messages` 只接受 `READY` / `WAITING_DEPENDENCY` /
  `RETRYING` 的任务，返回 202；已过派发边界返回 409 `roundtable_closed`；
- 派发时把 queued 留言写入执行请求的 `input_snapshot.messages` 和
  `roundtable_messages`，并把消息标记为 applied，绑定本次 `attempt_id`；
- runner 返回的 `replies` 必须对应本次请求中的 `message_id`，否则登记
  `message.reply_rejected` 事件而不写入回复；
- 已应用留言在任务重试时不会重复应用。

## 9. 回放与观测

- `kernel_events` 按 `(run_id, seq)` 唯一、连续；`replay.rebuild()` 从
  `WAITING_DEPENDENCY` 开始按事件顺序重算每个任务状态，并与当前快照逐节点比对；
- `replay.causal_trace(store, run_id, output_hash)` 按输出摘要定位模型调用，
  再返回其 `input_snapshot`；
- `replay.observation()` 按任务聚合调用次数、耗时、token、重试和失败；
- 回放只读，不产生新事件、不重新请求模型、不重做人工决定。

## 10. 讨论八阶段

`INTAKE → DIVERGE → CLUSTER → CRITIQUE → EVALUATE → PROPOSAL_REVIEW →
HUMAN_CONFIRMATION → COMPLETED`

- 四角色（product / user / architect / challenger）在 DIVERGE 独立生成观点，
  服务端绑定 `claim_id`；CRITIQUE 才共享结构化黑板；
- 新异议由服务端绑定 `objection_id`，只能由原提出者复核；
- 复核立场必须是 `Agree` 或 `Conditional`，并为每条 `resolved_id` 给出理由；
- EVALUATE 先看开放异议是否清零，再看有条件收敛：
  `开放异议 ≤ max(上一轮开放数 × 0.5, 2)`、本轮有复核关闭、无 high 开放异议、
  四角色均为 Agree / Conditional；
- HUMAN_CONFIRMATION 由四角色签核发布 R1 需求基线；
- COMPLETED 冻结设计基线，绑定 R1 摘要；结构审查 + 四角色语义复审均绑定
  被审内容的 SHA-256。

## 11. HTTP 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/kernel/info` | 内核能力与模块清单 |
| GET / POST | `/api/kernel/runs` | 列表 / 创建运行（可带 `spec`、`mode`、`supplement`） |
| GET / DELETE | `/api/kernel/runs/{id}` | 快照 / 删除 |
| POST | `/api/kernel/runs/{id}/step` | 单步推进 |
| POST | `/api/kernel/runs/{id}/run` | 一键运行（`max_steps` 1..500） |
| POST | `/api/kernel/runs/{id}/recover` | 中断恢复；可带 `task_id` 做技术恢复 |
| GET | `/api/kernel/runs/{id}/events?after=N` | 增量事件 |
| GET | `/api/kernel/runs/{id}/replay` | 回放、观测与调用摘要 |
| GET | `/api/kernel/runs/{id}/calls?output_hash=...` | 调用列表 / 因果回溯 |
| POST | `/api/kernel/runs/{id}/messages` | 圆桌留言（202） |
| POST | `/api/kernel/demo` | 创建并跑完一条演示运行 |
| POST | `/api/kernel/discussion/demo` | 跑完讨论八阶段并发布基线 |
| GET / POST | `/api/kernel/verify` | 执行 11 项契约检查 |

内核页面：`http://127.0.0.1:8765/kernel`。

## 12. 11 项验证

```powershell
python workflow_runtime/verify_contracts.py
```

| 编号 | 检查 |
| --- | --- |
| V01 | 规范化 JSON 与内容摘要 |
| V02 | Kahn 拓扑排序与环检测 |
| V03 | 计划修订 CAS 冲突 |
| V04 | 三种规划模式与 hybrid 回退 |
| V05 | 质量门三态判定 |
| V06 | 重试预算耗尽与失败传播 |
| V07 | 进程中断恢复不消耗预算 |
| V08 | 圆桌留言派发边界与回复登记 |
| V09 | decision / checkpoint / join |
| V10 | 事件回放一致与因果回溯 |
| V11 | 讨论八阶段、R1 与设计基线 |

全部通过时输出 `11/11` 且退出码为 0；任一项失败退出码为 1，并打印该项原因。

## 13. 测试

```powershell
python -m unittest discover -s tests -v
```

新增用例位于 `tests/kernel/`，覆盖计划契约、编排状态机、质量门、回放、
讨论基线、HTTP 接口与 CLI 验证入口；不依赖任何网络或 API 密钥。
