"""B03 共享黑板：计划修订、任务快照、事件、调用、留言与检查点。

与工作台原有 ``workflow.store.RunStore`` 并存，使用同一个 SQLite 文件里的
``kernel_*`` 表。这样内核演示和历史运行可以共享一个数据文件，又不会改动
作业三已经冻结的 ``runs / events / commands`` 表结构。

关键约束（演示文稿第 10、14、15、16 页）：

* 计划修订号只能递增，写入时比较 ``expected_revision``（CAS）；
* 事件序号 ``seq`` 与运行版本一一对应，不允许跳号；
* 每次只派发一个新的 ``attempt_id``，历史尝试保留；
* 模型调用单独登记输入 / 输出哈希，可反查输入快照。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Iterable

from .errors import RevisionConflict, UnknownRun


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False)


def _load(text: str | None) -> Any:
    if not text:
        return None
    return json.loads(text)


class KernelStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        with self._connection() as conn:
            conn.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS kernel_runs (
                    run_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS kernel_plans (
                    run_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    plan_version TEXT NOT NULL,
                    input_hash TEXT NOT NULL,
                    plan TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, revision)
                );
                CREATE TABLE IF NOT EXISTS kernel_events (
                    run_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    type TEXT NOT NULL,
                    task_id TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, seq)
                );
                CREATE TABLE IF NOT EXISTS kernel_calls (
                    call_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    task_id TEXT,
                    role TEXT,
                    model TEXT,
                    status TEXT,
                    input_hash TEXT,
                    output_hash TEXT,
                    input_snapshot TEXT,
                    usage TEXT,
                    duration_ms INTEGER,
                    error TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS kernel_messages (
                    message_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    role TEXT,
                    content TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempt_id TEXT,
                    created_at TEXT NOT NULL,
                    applied_at TEXT
                );
                CREATE TABLE IF NOT EXISTS kernel_replies (
                    reply_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    message_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    attempt_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS kernel_checkpoints (
                    run_id TEXT NOT NULL,
                    checkpoint_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    state TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, checkpoint_id)
                );
                CREATE INDEX IF NOT EXISTS kernel_events_run
                    ON kernel_events(run_id, seq);
                CREATE INDEX IF NOT EXISTS kernel_calls_run
                    ON kernel_calls(run_id, created_at);
                CREATE INDEX IF NOT EXISTS kernel_messages_task
                    ON kernel_messages(run_id, task_id, status);
            """)

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(str(self.path), timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    # ------------------------------------------------------------ runs

    def create_run(self, run_id: str, title: str, plan: dict, state: dict,
                   events: Iterable[dict] = ()) -> dict:
        created = _now()
        with self._lock, self._connection() as conn:
            existing = conn.execute(
                "SELECT 1 FROM kernel_runs WHERE run_id = ?", (run_id,)).fetchone()
            if existing:
                raise RevisionConflict(f"运行 {run_id} 已存在。")
            conn.execute(
                "INSERT INTO kernel_runs(run_id, title, version, state, created_at, updated_at)"
                " VALUES (?, ?, 0, ?, ?, ?)",
                (run_id, title, _dump(state), created, created),
            )
            self._insert_plan(conn, run_id, plan)
            committed = self._append_events(conn, run_id, list(events), created)
            state = dict(state)
            state["version"] = committed[-1]["seq"] if committed else 0
            conn.execute(
                "UPDATE kernel_runs SET version = ?, state = ?, updated_at = ?"
                " WHERE run_id = ?",
                (state["version"], _dump(state), _now(), run_id),
            )
            result = dict(state)
            result["events"] = committed
            return result

    def save_state(self, run_id: str, state: dict,
                   events: Iterable[dict] = ()) -> dict:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT version FROM kernel_runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise UnknownRun(f"找不到内核运行 {run_id}。")
            committed = self._append_events(conn, run_id, list(events), _now())
            if committed:
                state = dict(state)
                state["version"] = committed[-1]["seq"]
            conn.execute(
                "UPDATE kernel_runs SET version = ?, state = ?, updated_at = ?"
                " WHERE run_id = ?",
                (state.get("version", row["version"]), _dump(state), _now(), run_id),
            )
            result = dict(state)
            result["events"] = committed
            return result

    def get_run(self, run_id: str) -> dict:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM kernel_runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise UnknownRun(f"找不到内核运行 {run_id}。")
            state = _load(row["state"])
            return {
                "run_id": row["run_id"],
                "title": row["title"],
                "version": row["version"],
                "state": state,
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }

    def list_runs(self) -> list[dict]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT run_id, title, version, state, created_at, updated_at"
                " FROM kernel_runs ORDER BY updated_at DESC").fetchall()
            result = []
            for row in rows:
                state = _load(row["state"]) or {}
                tasks = state.get("tasks") or {}
                result.append({
                    "run_id": row["run_id"],
                    "title": row["title"],
                    "version": row["version"],
                    "status": state.get("status", "unknown"),
                    "mode": state.get("mode"),
                    "plan_version": state.get("plan_version"),
                    "steps": state.get("steps", 0),
                    "task_count": len(tasks),
                    "succeeded": sum(1 for item in tasks.values()
                                     if item.get("status") == "SUCCEEDED"),
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                })
            return result

    def delete_run(self, run_id: str) -> None:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM kernel_runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise UnknownRun(f"找不到内核运行 {run_id}。")
            for table in ("kernel_events", "kernel_plans", "kernel_calls",
                          "kernel_messages", "kernel_replies", "kernel_checkpoints"):
                conn.execute(f"DELETE FROM {table} WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM kernel_runs WHERE run_id = ?", (run_id,))

    # ------------------------------------------------------------ plans

    def _insert_plan(self, conn: sqlite3.Connection, run_id: str, plan: dict) -> None:
        conn.execute(
            "INSERT INTO kernel_plans(run_id, revision, plan_version, input_hash,"
            " plan, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, plan["revision"], plan["plan_version"], plan["input_hash"],
             _dump(plan), plan.get("created_at") or _now()),
        )

    def save_plan(self, run_id: str, plan: dict, expected_revision: int | None) -> dict:
        """CAS 写入计划修订；冲突时返回最新修订号。"""

        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT MAX(revision) AS revision FROM kernel_plans WHERE run_id = ?",
                (run_id,)).fetchone()
            latest = row["revision"] or 0 if row else 0
            if expected_revision is not None and expected_revision != latest:
                raise RevisionConflict(
                    f"计划修订已变化：期望基于 r{expected_revision}，最新是 r{latest}。",
                    latest_revision=latest,
                )
            if plan["revision"] != latest + 1:
                raise RevisionConflict(
                    f"计划修订号必须从 r{latest} 递增到 r{latest + 1}，"
                    f"收到 r{plan['revision']}。",
                    latest_revision=latest,
                )
            self._insert_plan(conn, run_id, plan)
            return plan

    def latest_plan(self, run_id: str) -> dict:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT plan, revision FROM kernel_plans WHERE run_id = ?"
                " ORDER BY revision DESC LIMIT 1", (run_id,)).fetchone()
            if row is None:
                raise UnknownRun(f"运行 {run_id} 还没有计划。")
            return _load(row["plan"])

    def get_plan(self, run_id: str, revision: int | None = None) -> dict:
        if revision is None:
            return self.latest_plan(run_id)
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT plan FROM kernel_plans WHERE run_id = ? AND revision = ?",
                (run_id, revision)).fetchone()
            if row is None:
                raise UnknownRun(f"运行 {run_id} 没有计划 r{revision}。")
            return _load(row["plan"])

    def plan_revisions(self, run_id: str) -> list[dict]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT revision, plan_version, input_hash, created_at"
                " FROM kernel_plans WHERE run_id = ? ORDER BY revision",
                (run_id,)).fetchall()
            return [dict(row) for row in rows]

    # ------------------------------------------------------------ events

    def _append_events(self, conn: sqlite3.Connection, run_id: str,
                       events: list[dict], created: str) -> list[dict]:
        row = conn.execute(
            "SELECT version FROM kernel_runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise UnknownRun(f"找不到内核运行 {run_id}。")
        seq = row["version"]
        committed = []
        for event in events:
            seq += 1
            item = {
                "run_id": run_id,
                "seq": seq,
                "type": event.get("type", "event"),
                "task_id": event.get("task_id"),
                "payload": event.get("payload") or {},
                "created_at": event.get("created_at") or created,
            }
            conn.execute(
                "INSERT INTO kernel_events(run_id, seq, type, task_id, payload,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, seq, item["type"], item["task_id"],
                 _dump(item["payload"]), item["created_at"]),
            )
            committed.append(item)
        return committed

    def events(self, run_id: str, after: int = 0, limit: int = 1000) -> list[dict]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT seq, type, task_id, payload, created_at FROM kernel_events"
                " WHERE run_id = ? AND seq > ? ORDER BY seq LIMIT ?",
                (run_id, after, limit)).fetchall()
            return [{
                "seq": row["seq"],
                "type": row["type"],
                "task_id": row["task_id"],
                "payload": _load(row["payload"]),
                "created_at": row["created_at"],
            } for row in rows]

    def gaps(self, run_id: str) -> list[int]:
        events = self.events(run_id, limit=100000)
        if not events:
            return []
        seen = {event["seq"] for event in events}
        return [value for value in range(1, max(seen) + 1) if value not in seen]

    # ------------------------------------------------------------ calls

    def add_call(self, run_id: str, task_id: str | None, call: dict) -> dict:
        call_id = call.get("call_id") or f"CALL-{_now()}-{id(call) % 100000:05d}"
        item = {
            "call_id": call_id,
            "run_id": run_id,
            "task_id": task_id,
            "role": call.get("role"),
            "model": call.get("model"),
            "status": call.get("status", "ok"),
            "input_hash": call.get("input_hash"),
            "output_hash": call.get("output_hash"),
            "input_snapshot": call.get("input_snapshot") or {},
            "usage": call.get("usage") or {},
            "duration_ms": int(call.get("duration_ms") or 0),
            "error": call.get("error"),
            "created_at": call.get("created_at") or _now(),
        }
        with self._lock, self._connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kernel_calls(call_id, run_id, task_id, role,"
                " model, status, input_hash, output_hash, input_snapshot, usage,"
                " duration_ms, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?,"
                " ?, ?, ?, ?)",
                (item["call_id"], item["run_id"], item["task_id"], item["role"],
                 item["model"], item["status"], item["input_hash"],
                 item["output_hash"], _dump(item["input_snapshot"]),
                 _dump(item["usage"]), item["duration_ms"], item["error"],
                 item["created_at"]),
            )
        return item

    def calls(self, run_id: str, limit: int = 200) -> list[dict]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM kernel_calls WHERE run_id = ?"
                " ORDER BY created_at DESC LIMIT ?", (run_id, limit)).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["input_snapshot"] = _load(item["input_snapshot"])
                item["usage"] = _load(item["usage"])
                result.append(item)
            return result

    # ------------------------------------------------------------ roundtable

    def add_message(self, run_id: str, task_id: str, content: str,
                    role: str = "host") -> dict:
        with self._lock, self._connection() as conn:
            count = conn.execute(
                "SELECT COUNT(*) AS count FROM kernel_messages WHERE run_id = ?",
                (run_id,)).fetchone()["count"]
            message_id = f"M{count + 1:03d}"
            created = _now()
            conn.execute(
                "INSERT INTO kernel_messages(message_id, run_id, task_id, role,"
                " content, status, created_at) VALUES (?, ?, ?, ?, ?, 'queued', ?)",
                (message_id, run_id, task_id, role, content, created))
            return {
                "message_id": message_id,
                "run_id": run_id,
                "task_id": task_id,
                "role": role,
                "content": content,
                "status": "queued",
                "attempt_id": None,
                "created_at": created,
                "applied_at": None,
            }

    def pending_messages(self, run_id: str, task_id: str) -> list[dict]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM kernel_messages WHERE run_id = ? AND task_id = ?"
                " AND status = 'queued' ORDER BY message_id", (run_id, task_id)
            ).fetchall()
            return [dict(row) for row in rows]

    def messages(self, run_id: str, task_id: str | None = None) -> list[dict]:
        with self._lock, self._connection() as conn:
            if task_id:
                rows = conn.execute(
                    "SELECT * FROM kernel_messages WHERE run_id = ? AND task_id = ?"
                    " ORDER BY message_id", (run_id, task_id)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM kernel_messages WHERE run_id = ?"
                    " ORDER BY message_id", (run_id,)).fetchall()
            return [dict(row) for row in rows]

    def mark_message_applied(self, message_id: str, attempt_id: str) -> None:
        with self._lock, self._connection() as conn:
            conn.execute(
                "UPDATE kernel_messages SET status = 'applied', attempt_id = ?,"
                " applied_at = ? WHERE message_id = ? AND status = 'queued'",
                (attempt_id, _now(), message_id),
            )

    def add_reply(self, run_id: str, message_id: str, task_id: str,
                  attempt_id: str, content: str) -> dict:
        with self._lock, self._connection() as conn:
            count = conn.execute(
                "SELECT COUNT(*) AS count FROM kernel_replies WHERE run_id = ?",
                (run_id,)).fetchone()["count"]
            reply_id = f"R{count + 1:03d}"
            created = _now()
            conn.execute(
                "INSERT INTO kernel_replies(reply_id, run_id, message_id, task_id,"
                " attempt_id, content, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (reply_id, run_id, message_id, task_id, attempt_id, content, created))
            return {
                "reply_id": reply_id,
                "run_id": run_id,
                "message_id": message_id,
                "task_id": task_id,
                "attempt_id": attempt_id,
                "content": content,
                "created_at": created,
            }

    def replies(self, run_id: str) -> list[dict]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM kernel_replies WHERE run_id = ? ORDER BY reply_id",
                (run_id,)).fetchall()
            return [dict(row) for row in rows]

    # ------------------------------------------------------------ checkpoints

    def save_checkpoint(self, run_id: str, checkpoint_id: str, label: str,
                        state: dict) -> dict:
        created = _now()
        with self._lock, self._connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kernel_checkpoints(run_id, checkpoint_id,"
                " label, state, created_at) VALUES (?, ?, ?, ?, ?)",
                (run_id, checkpoint_id, label, _dump(state), created))
        return {"checkpoint_id": checkpoint_id, "label": label, "created_at": created}

    def checkpoints(self, run_id: str) -> list[dict]:
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT checkpoint_id, label, created_at FROM kernel_checkpoints"
                " WHERE run_id = ? ORDER BY created_at, checkpoint_id", (run_id,)
            ).fetchall()
            return [dict(row) for row in rows]

    def checkpoint_state(self, run_id: str, checkpoint_id: str) -> dict:
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT state FROM kernel_checkpoints WHERE run_id = ?"
                " AND checkpoint_id = ?", (run_id, checkpoint_id)).fetchone()
            if row is None:
                raise UnknownRun(f"找不到检查点 {checkpoint_id}。")
            return _load(row["state"])
