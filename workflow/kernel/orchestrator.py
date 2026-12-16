"""B02 任务编排：依赖刷新、单步派发、验收应用、重试与恢复。

对应演示文稿第 11、13、14、15 页：

* 每一步先按拓扑序刷新依赖，再派发一个 READY 任务；
* 普通任务：上游失败 / 阻断 → BLOCKED；依赖全过 → READY；
* 控制节点：decision 选 pass/fail 路径，checkpoint 保存版本与快照，
  join 等全部依赖通过后汇合；
* 任务编号稳定，每次派发生成新的 attempt_id；
* 普通失败消耗 retry_budget，进程中断不消耗预算；
* 圆桌留言在派发边界进入任务上下文，回复绑定本次 attempt。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from threading import RLock
from typing import Any

from .contracts import TERMINAL_STATES, normalize_plan
from .errors import ExecutionError, KernelError, RoundtableClosed, UnknownRun
from .executor import TaskExecutor, make_request
from .planner import build_plan_from_spec
from .quality_gate import review_task


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class TaskOrchestrator:
    def __init__(self, store, executor: TaskExecutor | None = None):
        self.store = store
        self.executor = executor or TaskExecutor()
        self._lock = RLock()

    # ------------------------------------------------------------ create

    def create(self, title: str, spec: Any, mode: str = "enhanced",
               supplement: Any = None, run_id: str | None = None) -> dict:
        plan = build_plan_from_spec(spec, mode=mode, revision=1,
                                    supplement=supplement)
        return self.create_from_plan(title, plan, run_id=run_id)

    def create_from_plan(self, title: str, plan: dict,
                         run_id: str | None = None) -> dict:
        """从现成计划创建运行；验证脚本用它注入受控的失败模拟。"""

        plan = normalize_plan(plan)
        run_id = run_id or f"k-{uuid.uuid4().hex[:10]}"
        state = self._initial_state(run_id, title, plan)
        created = [{
            "type": "plan.created",
            "payload": {
                "plan_version": plan["plan_version"],
                "revision": plan["revision"],
                "mode": plan["mode"],
                "input_hash": plan["input_hash"],
                "tasks": len(plan["tasks"]),
                "order": plan["order"],
                "supplement_applied": plan["supplement_applied"],
            },
        }]
        self.store.create_run(run_id, title, plan, state, created)
        events: list[dict] = []
        self._refresh(state, plan, events)
        if events:
            self.store.save_state(run_id, state, events)
        return self.snapshot(run_id)

    def _initial_state(self, run_id: str, title: str, plan: dict) -> dict:
        tasks = {}
        for task in plan["tasks"]:
            tasks[task["task_id"]] = {
                "task_id": task["task_id"],
                "title": task["title"],
                "kind": task["kind"],
                "control": task["control"],
                "status": "WAITING_DEPENDENCY",
                "retry_count": 0,
                "attempts": [],
                "result": None,
                "review": None,
                "blocked_reason": None,
                "last_error": None,
            }
        return {
            "run_id": run_id,
            "title": title,
            "version": 0,
            "status": "running",
            "mode": plan["mode"],
            "plan_version": plan["plan_version"],
            "plan_revision": plan["revision"],
            "order": list(plan["order"]),
            "tasks": tasks,
            "selected_paths": {},
            "blocked_paths": {},
            "defects": [],
            "checkpoints": [],
            "steps": 0,
            "created_at": _now(),
            "updated_at": _now(),
        }

    # ------------------------------------------------------------ events / state

    @staticmethod
    def _event(event_type: str, task_id: str | None = None, **payload) -> dict:
        return {"type": event_type, "task_id": task_id, "payload": payload}

    def _set_status(self, state: dict, task_id: str, status: str,
                    events: list[dict], *, reason: str | None = None,
                    **payload) -> None:
        item = state["tasks"][task_id]
        previous = item["status"]
        if previous == status and reason == item.get("blocked_reason"):
            return
        item["status"] = status
        item["blocked_reason"] = reason if status == "BLOCKED" else None
        event_payload = {
            "from": previous,
            "to": status,
            "retry_count": item["retry_count"],
            "reason": reason,
        }
        event_payload.update(payload)
        events.append(self._event("task.state", task_id, **event_payload))
        if status == "BLOCKED":
            events.append(self._event(
                "task.blocked", task_id, reason=reason, from_status=previous))

    # ------------------------------------------------------------ dependencies

    def _refresh(self, state: dict, plan: dict, events: list[dict]) -> None:
        tasks = {task["task_id"]: task for task in plan["tasks"]}

        # decision 选中的另一条路径先整体阻断，避免后续被普通依赖规则误放行。
        for task_id, reason in list(state["blocked_paths"].items()):
            item = state["tasks"].get(task_id)
            if item and item["status"] not in TERMINAL_STATES:
                self._set_status(state, task_id, "BLOCKED", events, reason=reason)

        for task_id in plan["order"]:
            item = state["tasks"][task_id]
            if item["status"] != "WAITING_DEPENDENCY":
                continue
            task = tasks[task_id]
            dependency_states = [
                state["tasks"][dependency]["status"]
                for dependency in task["depends_on"]
            ]
            control = task["control"]

            if control == "decision":
                if not dependency_states:
                    passed = True
                elif all(value in TERMINAL_STATES for value in dependency_states):
                    passed = all(value == "SUCCEEDED" for value in dependency_states)
                else:
                    continue
                decision = task["decision"]
                selected = decision["pass_to"] if passed else decision["fail_to"]
                blocked = decision["fail_to"] if passed else decision["pass_to"]
                state["selected_paths"][task_id] = {
                    "path": "pass" if passed else "fail",
                    "tasks": list(selected),
                    "blocked_tasks": list(blocked),
                    "upstream": dependency_states,
                }
                for branch in blocked:
                    state["blocked_paths"].setdefault(
                        branch, f"decision {task_id} chose "
                                f"{'pass' if passed else 'fail'} path")
                    branch_item = state["tasks"].get(branch)
                    if branch_item and branch_item["status"] not in TERMINAL_STATES:
                        self._set_status(state, branch, "BLOCKED", events,
                                         reason=state["blocked_paths"][branch])
                self._set_status(state, task_id, "SUCCEEDED", events,
                                 decision="pass" if passed else "fail",
                                 selected_path=list(selected),
                                 blocked_path=list(blocked))
                events.append(self._event(
                    "decision.selected", task_id,
                    decision="pass" if passed else "fail",
                    selected_path=list(selected),
                    blocked_path=list(blocked),
                    upstream=dependency_states,
                ))
                continue

            if any(value in ("FAILED", "BLOCKED") for value in dependency_states):
                blocked = [
                    dependency for dependency, value in zip(task["depends_on"],
                                                           dependency_states)
                    if value in ("FAILED", "BLOCKED")
                ]
                self._set_status(
                    state, task_id, "BLOCKED", events,
                    reason=f"上游未通过：{', '.join(blocked)}",
                )
                continue

            if not all(value == "SUCCEEDED" for value in dependency_states):
                continue

            if control == "checkpoint":
                checkpoint_id = f"CK-{len(state['checkpoints']) + 1:03d}-{task_id}"
                record = self.store.save_checkpoint(
                    state["run_id"], checkpoint_id,
                    f"{plan['plan_version']} / {task_id}", state)
                state["checkpoints"].append(record)
                events.append(self._event(
                    "checkpoint.saved", task_id,
                    checkpoint_id=checkpoint_id,
                    label=f"{plan['plan_version']} / {task_id}",
                    plan_revision=plan["revision"],
                    input_hash=plan["input_hash"],
                ))
                self._set_status(state, task_id, "SUCCEEDED", events)
            elif control == "join":
                self._set_status(state, task_id, "SUCCEEDED", events,
                                 joined=list(task["depends_on"]))
                events.append(self._event(
                    "join.completed", task_id, dependencies=list(task["depends_on"])))
            else:
                self._set_status(state, task_id, "READY", events)

    # ------------------------------------------------------------ step

    def step(self, run_id: str) -> dict:
        with self._lock:
            run = self.store.get_run(run_id)
            state = run["state"]
            plan = self.store.latest_plan(run_id)
            if state.get("status") != "running":
                return self.snapshot(run_id)
            events: list[dict] = []
            self._refresh(state, plan, events)

            ready = next(
                (state["tasks"][task_id] for task_id in plan["order"]
                 if state["tasks"][task_id]["status"] == "READY"),
                None,
            )
            if ready is None:
                self._finalize(state, plan, events)
                state["updated_at"] = _now()
                self.store.save_state(run_id, state, events)
                return self.snapshot(run_id)

            task = next(item for item in plan["tasks"]
                        if item["task_id"] == ready["task_id"])
            self._dispatch(state, plan, task, events)
            state["steps"] += 1
            state["updated_at"] = _now()
            committed = self.store.save_state(run_id, state, events)
            result = self.snapshot(run_id)
            result["step_events"] = committed.get("events", [])
            return result

    def run(self, run_id: str, max_steps: int = 50) -> dict:
        if type(max_steps) is not int or not 1 <= max_steps <= 500:
            max_steps = 50
        executed = 0
        while executed < max_steps:
            before = self.store.get_run(run_id)["state"]
            if before.get("status") != "running":
                break
            result = self.step(run_id)
            executed += 1
            if not result.get("step_events"):
                break
        snapshot = self.snapshot(run_id)
        snapshot["executed_steps"] = executed
        return snapshot

    def _dispatch(self, state: dict, plan: dict, task: dict,
                  events: list[dict]) -> None:
        task_id = task["task_id"]
        item = state["tasks"][task_id]
        attempt_number = len(item["attempts"]) + 1
        attempt_id = f"{task_id}-a{attempt_number}"
        attempt = {
            "attempt_id": attempt_id,
            "status": "RUNNING",
            "started_at": _now(),
            "finished_at": None,
            "plan_version": plan["plan_version"],
            "retry_count": item["retry_count"],
            "message_ids": [],
            "result": None,
            "review": None,
            "error": None,
        }
        item["attempts"].append(attempt)
        self._set_status(state, task_id, "RUNNING", events,
                         attempt_id=attempt_id)

        messages = self.store.pending_messages(state["run_id"], task_id)
        for message in messages:
            self.store.mark_message_applied(message["message_id"], attempt_id)
            attempt["message_ids"].append(message["message_id"])
            events.append(self._event(
                "message.applied", task_id,
                message_id=message["message_id"],
                attempt_id=attempt_id,
            ))
        request = make_request(plan, task, attempt_id, messages)
        events.append(self._event(
            "task.dispatched", task_id,
            attempt_id=attempt_id,
            plan_version=plan["plan_version"],
            input_hash=plan["input_hash"],
            write_scope=task.get("write_scope") or [],
            required_test_ids=task.get("required_test_ids") or [],
        ))

        try:
            result = self.executor.execute(request, task)
        except KernelError as error:
            error.details = error.details or {}
            attempt["status"] = "FAILED"
            attempt["finished_at"] = _now()
            attempt["error"] = {"code": error.code, "message": str(error)}
            item["last_error"] = attempt["error"]
            self._retry_or_fail(state, plan, task, item, events,
                                reason=f"{error.code}: {error}")
            events.append(self._event(
                "task.execution_failed", task_id,
                attempt_id=attempt_id, code=error.code,
                message=str(error), details=error.details,
            ))
            return
        except Exception as error:  # 非契约异常同样按技术失败处理，不让进程状态悬挂
            attempt["status"] = "FAILED"
            attempt["finished_at"] = _now()
            attempt["error"] = {
                "code": "executor_exception",
                "message": f"{type(error).__name__}: {error}",
            }
            item["last_error"] = attempt["error"]
            self._retry_or_fail(state, plan, task, item, events,
                                reason=f"executor_exception: {error}")
            events.append(self._event(
                "task.execution_failed", task_id,
                attempt_id=attempt_id, code="executor_exception",
                message=str(error), details={},
            ))
            return

        call = result.pop("_call", None)
        if call:
            call["attempt_id"] = attempt_id
            self.store.add_call(state["run_id"], task_id, call)
            attempt["call_id"] = call["call_id"]
            events.append(self._event(
                "model.call", task_id,
                call_id=call["call_id"], model=call["model"],
                input_hash=call["input_hash"], output_hash=call["output_hash"],
                duration_ms=call["duration_ms"],
            ))

        attempt["result"] = result
        attempt["status"] = "REVIEWING"
        item["result"] = result
        self._set_status(state, task_id, "REVIEWING", events,
                         attempt_id=attempt_id,
                         candidate_commit=result.get("candidate_commit"))

        allowed_messages = set(attempt["message_ids"])
        for reply in result.get("replies") or []:
            if reply.get("message_id") not in allowed_messages:
                events.append(self._event(
                    "message.reply_rejected", task_id,
                    message_id=reply.get("message_id"),
                    attempt_id=attempt_id,
                    reason="回复没有对应的本次请求留言",
                ))
                continue
            saved = self.store.add_reply(
                state["run_id"], reply["message_id"], task_id, attempt_id,
                reply["content"])
            events.append(self._event(
                "message.replied", task_id,
                message_id=reply["message_id"], reply_id=saved["reply_id"],
                attempt_id=attempt_id,
            ))

        review = review_task(plan, task, state, result, state.get("defects") or [])
        attempt["review"] = review
        item["review"] = review
        state["defects"] = review["defects"]
        events.append(self._event(
            "gate.checked", task_id,
            attempt_id=attempt_id,
            decision=review["decision"],
            blocking=review["blocking"],
            findings=review["findings"],
            reviewed_sha256=review["reviewed_sha256"],
        ))

        if review["decision"] == "ACCEPT":
            attempt["status"] = "SUCCEEDED"
            attempt["finished_at"] = _now()
            self._set_status(state, task_id, "SUCCEEDED", events,
                             attempt_id=attempt_id, decision="ACCEPT")
            events.append(self._event(
                "task.accepted", task_id,
                attempt_id=attempt_id,
                candidate_commit=result.get("candidate_commit"),
                reviewed_sha256=review["reviewed_sha256"],
            ))
        else:
            attempt["status"] = "FAILED"
            attempt["finished_at"] = _now()
            self._retry_or_fail(
                state, plan, task, item, events,
                reason=f"{review['decision']}: {', '.join(review['blocking']) or '证据过期'}",
                review=review,
            )

    def _retry_or_fail(self, state: dict, plan: dict, task: dict, item: dict,
                       events: list[dict], *, reason: str,
                       review: dict | None = None) -> None:
        if item["retry_count"] < task["retry_budget"]:
            item["retry_count"] += 1
            item["last_error"] = reason
            previous = item["status"]
            self._set_status(state, task["task_id"], "RETRYING", events,
                             reason=reason, retry_count=item["retry_count"],
                             retry_budget=task["retry_budget"])
            self._set_status(state, task["task_id"], "READY", events,
                             retry_count=item["retry_count"],
                             retry_budget=task["retry_budget"])
            events.append(self._event(
                "task.retry", task["task_id"],
                retry_count=item["retry_count"],
                retry_budget=task["retry_budget"],
                reason=reason,
                decision=(review or {}).get("decision"),
                from_status=previous,
            ))
        else:
            self._set_status(state, task["task_id"], "FAILED", events,
                             reason=reason,
                             retry_count=item["retry_count"])
            events.append(self._event(
                "task.failed", task["task_id"],
                reason=reason,
                retry_count=item["retry_count"],
                retry_budget=task["retry_budget"],
                decision=(review or {}).get("decision"),
            ))

    def _finalize(self, state: dict, plan: dict, events: list[dict]) -> None:
        statuses = {state["tasks"][task["task_id"]]["status"]
                    for task in plan["tasks"]}
        if statuses & {"RUNNING", "REVIEWING", "READY", "RETRYING",
                       "WAITING_DEPENDENCY"}:
            return
        delivery = state["tasks"].get("T-L001")
        if delivery and delivery["status"] == "SUCCEEDED":
            state["status"] = "completed"
        elif "FAILED" in statuses:
            state["status"] = "failed"
        else:
            state["status"] = "completed"
        events.append(self._event(
            "run.finished", None, status=state["status"],
            steps=state.get("steps", 0),
        ))

    # ------------------------------------------------------------ messages

    def queue_message(self, run_id: str, task_id: str, content: str,
                      role: str = "host") -> dict:
        content = (content or "").strip()
        if not content:
            raise RoundtableClosed("留言内容不能为空。")
        with self._lock:
            run = self.store.get_run(run_id)
            state = run["state"]
            item = state["tasks"].get(task_id)
            if item is None:
                raise UnknownRun(f"任务 {task_id} 不在运行 {run_id} 中。")
            if item["status"] not in ("READY", "WAITING_DEPENDENCY", "RETRYING"):
                raise RoundtableClosed(
                    f"任务 {task_id} 已过派发边界（{item['status']}），留言不能再进入。")
            message = self.store.add_message(run_id, task_id, content, role)
            event = self._event(
                "message.queued", task_id,
                message_id=message["message_id"], role=role,
                content=content[:200],
            )
            self.store.save_state(run_id, state, [event])
            message["event"] = event
            return message

    # ------------------------------------------------------------ recovery

    def recover(self, run_id: str) -> dict:
        with self._lock:
            run = self.store.get_run(run_id)
            state = run["state"]
            plan = self.store.latest_plan(run_id)
            events: list[dict] = []
            recovered = []
            for task in plan["tasks"]:
                item = state["tasks"][task["task_id"]]
                if item["status"] not in ("RUNNING", "REVIEWING"):
                    continue
                if item["attempts"]:
                    attempt = item["attempts"][-1]
                    attempt["status"] = "INTERRUPTED"
                    attempt["finished_at"] = _now()
                    recovered.append(attempt["attempt_id"])
                self._set_status(state, task["task_id"], "READY", events,
                                 interrupted=True)
                events.append(self._event(
                    "task.interrupted", task["task_id"],
                    attempt_id=(item["attempts"][-1]["attempt_id"]
                                if item["attempts"] else None),
                    retry_count=item["retry_count"],
                    budget_consumed=False,
                ))
            if recovered:
                state["status"] = "running"
                state["updated_at"] = _now()
                events.append(self._event(
                    "run.recovered", None, attempts=recovered,
                    budget_consumed=False,
                ))
                self.store.save_state(run_id, state, events)
            return self.snapshot(run_id)

    def recover_technical_failure(self, run_id: str, task_id: str) -> dict:
        with self._lock:
            run = self.store.get_run(run_id)
            state = run["state"]
            item = state["tasks"].get(task_id)
            if item is None:
                raise UnknownRun(f"任务 {task_id} 不在运行 {run_id} 中。")
            events = []
            if item["status"] in ("FAILED", "BLOCKED"):
                if item["attempts"]:
                    item["attempts"][-1]["status"] = "INTERRUPTED"
                self._set_status(state, task_id, "READY", events,
                                 technical_failure=True)
                events.append(self._event(
                    "task.technical_recovered", task_id,
                    retry_count=item["retry_count"], budget_consumed=False))
                state["status"] = "running"
                self.store.save_state(run_id, state, events)
            return self.snapshot(run_id)

    # ------------------------------------------------------------ snapshot

    def snapshot(self, run_id: str, include_events: bool = True) -> dict:
        run = self.store.get_run(run_id)
        state = run["state"]
        plan = self.store.latest_plan(run_id)
        result = {
            "run_id": run_id,
            "title": run["title"],
            "version": run["version"],
            "status": state.get("status"),
            "mode": state.get("mode"),
            "plan_version": state.get("plan_version"),
            "plan_revision": state.get("plan_revision"),
            "steps": state.get("steps", 0),
            "state": state,
            "plan": plan,
            "messages": self.store.messages(run_id),
            "replies": self.store.replies(run_id),
            "checkpoints": self.store.checkpoints(run_id),
        }
        if include_events:
            result["events"] = self.store.events(run_id)
        return result

    def list_runs(self) -> list[dict]:
        return self.store.list_runs()

    def calls(self, run_id: str) -> dict:
        return {
            "run_id": run_id,
            "calls": self.store.calls(run_id),
        }
