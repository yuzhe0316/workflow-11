"""技术回放与因果回溯。

演示文稿第 16 页：

* 事件可重算状态：按 ``seq`` 顺序应用 ``task.state``，与当前任务快照逐节点比较；
* 调用可反查输入：按 ``output_hash`` 找到模型调用，再定位 ``input_snapshot``；
* 工作台把同一批持久化记录投影成任务图、时间轴和回放报告。
"""

from __future__ import annotations

from .contracts import TERMINAL_STATES


def rebuild(store, run_id: str) -> dict:
    run = store.get_run(run_id)
    snapshot = run["state"]
    events = store.events(run_id, limit=100000)
    gaps = store.gaps(run_id)

    rebuilt = {
        task_id: "WAITING_DEPENDENCY" for task_id in snapshot.get("tasks", {})
    }
    selected_paths = {}
    applied = 0
    for event in events:
        if event["type"] == "task.state" and event["task_id"] in rebuilt:
            rebuilt[event["task_id"]] = event["payload"].get("to")
            applied += 1
        elif event["type"] == "decision.selected" and event["task_id"]:
            selected_paths[event["task_id"]] = event["payload"]

    mismatches = []
    for task_id, item in snapshot.get("tasks", {}).items():
        if rebuilt.get(task_id) != item.get("status"):
            mismatches.append({
                "task_id": task_id,
                "snapshot": item.get("status"),
                "rebuilt": rebuilt.get(task_id),
            })
    return {
        "run_id": run_id,
        "complete": not gaps,
        "gaps": gaps,
        "events": len(events),
        "applied_state_events": applied,
        "matches": not mismatches and not gaps,
        "mismatches": mismatches,
        "rebuilt": rebuilt,
        "selected_paths": selected_paths,
        "snapshot_status": snapshot.get("status"),
    }


def causal_trace(store, run_id: str, output_hash: str) -> dict:
    for call in store.calls(run_id, limit=10000):
        if call.get("output_hash") == output_hash:
            return {
                "found": True,
                "call": call,
                "input_snapshot": call.get("input_snapshot"),
                "next": "input_hash 可在调用记录中继续定位输入快照",
            }
    return {
        "found": False,
        "output_hash": output_hash,
        "message": "没有找到具有该输出摘要的模型调用。",
    }


def observation(store, run_id: str) -> dict:
    run = store.get_run(run_id)
    state = run["state"]
    calls = store.calls(run_id, limit=10000)
    by_task: dict[str, dict] = {}
    for call in reversed(calls):
        task_id = call.get("task_id") or "(plan)"
        bucket = by_task.setdefault(task_id, {
            "task_id": task_id,
            "calls": 0,
            "duration_ms": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "errors": 0,
        })
        bucket["calls"] += 1
        bucket["duration_ms"] += int(call.get("duration_ms") or 0)
        usage = call.get("usage") or {}
        bucket["input_tokens"] += int(usage.get("input_tokens") or 0)
        bucket["output_tokens"] += int(usage.get("output_tokens") or 0)
        if call.get("status") not in ("ok", "success", None):
            bucket["errors"] += 1

    retries = {}
    failures = {}
    for task_id, item in state.get("tasks", {}).items():
        if item.get("retry_count"):
            retries[task_id] = item["retry_count"]
        if item.get("status") in ("FAILED", "BLOCKED"):
            failures[task_id] = item["status"]

    return {
        "run_id": run_id,
        "calls": len(calls),
        "by_task": sorted(by_task.values(), key=lambda item: item["task_id"]),
        "retries": retries,
        "failures": failures,
        "total_duration_ms": sum(item["duration_ms"] for item in by_task.values()),
        "total_input_tokens": sum(item["input_tokens"] for item in by_task.values()),
        "total_output_tokens": sum(item["output_tokens"] for item in by_task.values()),
    }


def report(store, run_id: str) -> dict:
    rebuilt = rebuild(store, run_id)
    run = store.get_run(run_id)
    state = run["state"]
    calls = store.calls(run_id, limit=10000)
    trace = []
    for call in calls:
        trace.append({
            "call_id": call.get("call_id"),
            "task_id": call.get("task_id"),
            "model": call.get("model"),
            "input_hash": call.get("input_hash"),
            "output_hash": call.get("output_hash"),
            "duration_ms": call.get("duration_ms"),
            "status": call.get("status"),
        })
    return {
        "run_id": run_id,
        "run_status": state.get("status"),
        "plan_version": state.get("plan_version"),
        "replay": rebuilt,
        "calls": trace,
        "observation": observation(store, run_id),
        "terminal_tasks": [
            task_id for task_id, item in state.get("tasks", {}).items()
            if item.get("status") in TERMINAL_STATES
        ],
    }
