"""Durable accounting for provider dispatches, independent of workflow snapshots."""
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from functools import partial
from math import isfinite
import json
import sqlite3
from threading import Event, Lock, get_ident
from uuid import uuid4

from ..provider import ProviderError, _attempt_tracker
from ..store import utcnow


# Each invocation is live only while its worker owns the ID. A crash, restart
# or failed receipt write leaves a durable reservation and no live owner.
_active = {}
_lock = Lock()


def _limits(limits):
    if limits is None:
        return {}
    if not isinstance(limits, dict) or set(limits) - {"tokens", "usd", "seconds"}:
        raise ValueError("请检查请求预算的限制项。")
    result = dict(limits)
    for key, value in result.items():
        if (type(value) is not int and not (key == "usd" and type(value) is float and isfinite(value))) or value <= 0:
            raise ValueError("Token 与秒数上限须为正整数，美元上限须为有限正数。")
    return result


def _stop_reason(limit, used, limits, counts, tokens, costs, seconds):
    if type(limit) is not int or used >= limit:
        return f"本次运行的模型请求预算已用尽（已用 {used} 次），已停止派发。"
    # A live request has not yet supplied its receipt. New dispatches wait
    # outside the transaction and check its final amounts before they start.
    settled = used - counts["in_flight"]
    for key, label, values, expected in (
        ("tokens", "Token 用量", tokens, settled),
        ("usd", "预估费用（美元）", costs, settled),
        ("seconds", "累计请求时长（秒）", seconds, used),
    ):
        if key not in limits:
            continue
        missing = expected - len(values)
        if missing > 0:
            return f"有 {missing} 次请求缺少{label}记录，无法核对上限，已暂停派发。"
        if sum(values) >= Decimal(str(limits[key])):
            return f"{label}已达到上限 {limits[key]}，已停止派发。"
    return ""


def _pending(request_ids=None):
    ids = [str(rid) for rid in (request_ids or []) if rid]
    suffix = f" 待核对请求编号：{'、'.join(ids[:6])}。" if ids else ""
    return ProviderError(
        f"模型请求中断或超时，可能已计费。{suffix}请先核对回执并确认，再继续运行。",
        reason="receipt_pending",
    )


class Ledger:
    def __init__(self, store):
        self.store = store
        with store._write_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS model_requests (
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    node_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    channel TEXT NOT NULL CHECK (channel IN ('api', 'cli')),
                    state TEXT NOT NULL CHECK (state IN ('started', 'succeeded', 'failed',
                                                        'pending', 'acknowledged')),
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    acknowledged_at TEXT,
                    http_status INTEGER,
                    tokens INTEGER,
                    estimated_cost_usd REAL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_requests_run ON model_requests(run_id, state)")

            conn.execute("""CREATE TABLE IF NOT EXISTS request_families(
                    run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
                    family TEXT NOT NULL, cap INTEGER NOT NULL, limits TEXT NOT NULL)""")
            # Deleting a historical iteration drops its content but cannot refund
            # already metered calls to another active iteration of this project.
            conn.execute("""CREATE TRIGGER IF NOT EXISTS preserve_project_usage
                BEFORE DELETE ON runs WHEN EXISTS (
                    SELECT 1 FROM request_families a JOIN request_families b ON a.family=b.family
                    WHERE a.run_id=OLD.id AND b.run_id!=OLD.id)
                BEGIN UPDATE model_requests SET run_id=(
                    SELECT b.run_id FROM request_families a JOIN request_families b ON a.family=b.family
                    WHERE a.run_id=OLD.id AND b.run_id!=OLD.id ORDER BY b.run_id LIMIT 1)
                    WHERE run_id=OLD.id; END""")

            # Older databases already have preserve_project_usage. A transferred
            # charge must never become a receipt for the surviving version's AG-01.
            conn.execute("""CREATE TRIGGER IF NOT EXISTS detach_transferred_request
                AFTER UPDATE OF run_id ON model_requests WHEN OLD.run_id!=NEW.run_id
                BEGIN UPDATE model_requests SET node_id='',role='',agent_id='' WHERE id=NEW.id; END""")

            conn.execute("""CREATE TRIGGER IF NOT EXISTS join_project_usage
                AFTER INSERT ON runs WHEN json_extract(NEW.snapshot, '$.budget_parent') IS NOT NULL
                BEGIN
                  INSERT OR IGNORE INTO request_families VALUES(
                    json_extract(NEW.snapshot, '$.budget_parent'),json_extract(NEW.snapshot, '$.budget_parent'),
                    json_extract(NEW.snapshot, '$.request_limit'),json_extract(NEW.snapshot, '$.limits'));
                  INSERT INTO request_families SELECT NEW.id,family,cap,limits FROM request_families
                    WHERE run_id=json_extract(NEW.snapshot, '$.budget_parent');
                END""")

    def adjust(self, run_id, limit, limits):
        with self.store._write_connection() as conn:
            if self._summary(conn, run_id, limit, _limits(limits))["used"] > limit:
                raise ValueError("上限不能低于已用次数。")
            conn.execute("""UPDATE request_families SET cap=?,limits=? WHERE family=(
                SELECT family FROM request_families WHERE run_id=?)""",
                         (limit, json.dumps(_limits(limits)), run_id))

    def ensure_family(self, run_id, parent_id=None, limit=50, limits=None):
        """Ensure a run (and optional parent version) share one durable family budget record."""
        clean_limits = json.dumps(_limits(limits))
        with self.store._write_connection() as conn:
            if parent_id:
                parent_scope = self._scope(conn, parent_id)
                if parent_scope:
                    family, cap, lim_json = parent_scope
                else:
                    family, cap, lim_json = parent_id, limit, clean_limits
                    conn.execute(
                        "INSERT OR IGNORE INTO request_families(run_id,family,cap,limits) VALUES(?,?,?,?)",
                        (parent_id, family, cap, lim_json),
                    )
                conn.execute(
                    "INSERT OR IGNORE INTO request_families(run_id,family,cap,limits) VALUES(?,?,?,?)",
                    (run_id, family, cap, lim_json),
                )
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO request_families(run_id,family,cap,limits) VALUES(?,?,?,?)",
                    (run_id, run_id, limit, clean_limits),
                )

    def pending_details(self, run_id):
        """Return durable list of unsettled/pending request records with exact request IDs (B05)."""
        with self.store._connection() as conn:
            return self._pending_rows(conn, run_id)

    @staticmethod
    def _pending_rows(conn, run_id):
        rows = conn.execute(
            """SELECT id,run_id,node_id,role,agent_id,channel,state,started_at
               FROM model_requests
               WHERE (run_id=? OR run_id IN (
                   SELECT run_id FROM request_families
                   WHERE family=(SELECT family FROM request_families WHERE run_id=?)
               )) AND state IN ('started','pending')
               ORDER BY started_at, rowid""",
            (run_id, run_id),
        ).fetchall()
        with _lock:
            active = set(_active)
        out = []
        for rid, owner, node, role, agent, channel, state, started in rows:
            if state == "started" and rid in active:
                continue
            out.append({
                "id": rid,
                "run_id": owner,
                "node_id": node,
                "role": role,
                "agent_id": agent,
                "channel": channel,
                "state": "pending",
                "started_at": started,
            })
        return out

    @staticmethod
    def _scope(conn, run_id):
        return conn.execute("SELECT family,cap,limits FROM request_families WHERE run_id=?", (run_id,)).fetchone()

    @contextmanager
    def track(self, run_id, node_id, role, agent_id, limit, limits=None):
        """Bind in the actual worker thread. Each provider attempt consumes one slot."""
        tracker = partial(self._attempt, run_id, node_id, role, agent_id, limit, _limits(limits))
        token = _attempt_tracker.set(tracker)
        try:
            yield
        finally:
            _attempt_tracker.reset(token)

    @staticmethod
    def _unsettled(conn, run_id):
        rows = conn.execute(
            """SELECT id,state,node_id,role FROM model_requests WHERE (run_id=? OR run_id IN
                (SELECT run_id FROM request_families WHERE family=(SELECT family FROM request_families WHERE run_id=?)))
                AND state IN ('started','pending')""", (run_id, run_id),
        ).fetchall()
        with _lock:
            return [(rid, node, role, _active.get(rid) if state == "started" else None)
                    for rid, state, node, role in rows]

    def _reserve(self, rid, run_id, node_id, role, agent_id, limit, limits, channel):
        # RunStore starts BEGIN IMMEDIATE. Check and INSERT commit together
        # before any side effect. No database lock spans the network call.
        with self.store._write_connection() as conn:
            scope = self._scope(conn, run_id)
            if scope:
                limit, limits = scope[1], json.loads(scope[2])
            wait_for = None
            unsettled = self._unsettled(conn, run_id)
            dead_ids = [item_id for item_id, _, _, live in unsettled if not live]
            if dead_ids:
                raise _pending(dead_ids)
            for _, node, seat, live in unsettled:
                if (node, seat) == (node_id, role):
                    raise ProviderError("该角色的模型请求尚在执行，请等待返回后再试。", reason="receipt_pending")
                if limits:
                    wait_for, owner = live
                    if owner == get_ident():
                        raise ProviderError("当前请求尚未结算，无法嵌套派发。", reason="receipt_pending")
            reason = self._summary(conn, run_id, limit, limits)["stop_reason"]
            if reason:
                raise ProviderError(reason, reason="budget_exhausted")
            if wait_for is not None:
                return wait_for
            conn.execute(
                "INSERT INTO model_requests(id,run_id,node_id,role,agent_id,channel,state,started_at) "
                "VALUES(?,?,?,?,?,?,'started',?)", (rid, run_id, node_id, role, agent_id, channel, utcnow()),
            )

    def _finish(self, rid, state, usage=None, status=None):
        usage = usage or {}
        tokens = usage.get("total_tokens")
        if type(tokens) is not int or not 0 <= tokens < 2**63:
            tokens = None
        estimate = usage.get("estimated_cost_usd")
        if type(estimate) not in (int, float) or not 0 <= estimate < float("inf"):
            estimate = None
        with self.store._write_connection() as conn:
            conn.execute(
                "UPDATE model_requests SET state=?,finished_at=?,http_status=?,tokens=?,estimated_cost_usd=? "
                "WHERE id=? AND state='started'", (state, utcnow(), status, tokens, estimate, rid),
            )

    def _attempt(self, run_id, node_id, role, agent_id, limit, limits, channel, send):
        rid = uuid4().hex
        finished = Event()
        with _lock:
            _active[rid] = finished, get_ident()
        try:
            # Only a request-count budget permits parallel dispatch. Usage,
            # elapsed time and cost cannot be known before the response.
            while (prior := self._reserve(rid, run_id, node_id, role, agent_id, limit, limits, channel)):
                prior.wait()
            try:
                result = send()
            except ProviderError as error:
                if error.reason == "transport_unknown":
                    self._finish(rid, "pending")
                    raise _pending([rid]) from None
                self._finish(rid, "failed", error.usage, error.status)
                raise
            except Exception:
                # No definitive provider response. Never replay automatically.
                self._finish(rid, "pending")
                raise _pending([rid]) from None
            self._finish(rid, "succeeded", result.get("usage"))
            return result
        except sqlite3.Error:
            # A reservation failure must not dispatch. A settlement failure
            # leaves 'started' in the database for explicit reconciliation.
            raise ProviderError("无法写入模型请求账本，已暂停。请检查本地数据库后核对请求记录。",
                                reason="receipt_pending") from None
        finally:
            with _lock:
                _active.pop(rid)
            finished.set()

    def acknowledge(self, run_id):
        """Confirm possible consumption, without refunding or replaying a request."""
        with self.store._write_connection() as conn:
            pending = [rid for rid, _, _, live in self._unsettled(conn, run_id) if not live]
            now = utcnow()
            conn.executemany("UPDATE model_requests SET state='acknowledged',acknowledged_at=? WHERE id=?",
                             [(now, rid) for rid in pending])
            return len(pending)

    def summary(self, run_id, limit, limits=None, *, receipts=None):
        with self.store._connection() as conn:
            return self._summary(conn, run_id, limit, _limits(limits), receipts=receipts)

    @staticmethod
    def _summary(conn, run_id, limit, limits, *, receipts=None):
        # Use the timestamps already persisted by earlier databases. Sum
        # individual request durations, never time spent awaiting human input.
        scope = Ledger._scope(conn, run_id)
        if scope:
            limit, limits = scope[1], json.loads(scope[2])
        with _lock:
            rows = conn.execute(
                "SELECT id,channel,state,tokens,estimated_cost_usd,started_at,finished_at,run_id,agent_id,node_id "
                "FROM model_requests WHERE run_id=? OR run_id IN (SELECT run_id FROM request_families WHERE family=?)"
                + (" ORDER BY started_at,rowid" if receipts is not None else ""),
                (run_id, scope[0] if scope else None)
            ).fetchall()
            active = set(_active)
        used = len(rows)
        counts = dict(api=0, cli=0, succeeded=0, failed=0, pending=0, acknowledged=0, in_flight=0)
        tokens, estimates, seconds = [], [], []
        now = utcnow()
        # The family shares its budget. Agent IDs, however, restart at AG-01 in each version.
        active_requests = []
        pending_requests = []
        for rid, channel, state, total, cost, started, finished, owner, agent, node in rows:
            if state == "started":
                state = "in_flight" if rid in active else "pending"
            if state == "pending":
                pending_requests.append(dict(
                    id=rid, run_id=owner, node_id=node, role="",
                    agent_id=agent, channel=channel, started_at=started, state="pending",
                ))
            if owner == run_id and agent and node:
                if state == "in_flight":
                    active_requests.append(dict(id=rid, agent_id=agent, channel=channel, started_at=started))
                if receipts is not None:
                    receipts.append(dict(agent_id=agent, node_id=node, channel=channel, state=state,
                                         started_at=started, finished_at=finished, tokens=total))
            counts[channel] += 1
            counts[state] += 1
            if total is not None:
                tokens.append(total)
            if cost is not None:
                estimates.append(Decimal(str(cost)))
            try:
                end = now if state == "in_flight" else finished
                elapsed = datetime.fromisoformat(end) - datetime.fromisoformat(started)
                if elapsed.days >= 0:
                    seconds.append(Decimal(str(elapsed.total_seconds())))
            except (TypeError, ValueError):
                # An interrupted attempt has no reliable end timestamp.
                pass
        if pending_requests:
            # Attach exact role info from DB for B05 reconciliation display
            role_rows = {
                r[0]: r[1]
                for r in conn.execute(
                    "SELECT id, role FROM model_requests WHERE id IN (%s)"
                    % ",".join("?" * len(pending_requests)),
                    [p["id"] for p in pending_requests],
                ).fetchall()
            }
            for item in pending_requests:
                item["role"] = role_rows.get(item["id"], "")
        reason = _stop_reason(limit, used, limits, counts, tokens, estimates, seconds)
        return dict(limit=limit, shared=bool(scope), used=used, remaining=max(0, limit - used), **counts, limits=limits,
                    active_requests=active_requests, pending_requests=pending_requests,
                    pending_request_ids=[p["id"] for p in pending_requests],
                    stop_reason=reason, elapsed_seconds=float(sum(seconds)), seconds_unknown=used - len(seconds),
                    known_tokens=sum(tokens) if tokens else None, tokens_unknown=used - len(tokens),
                    estimated_cost_usd=float(sum(estimates)) if estimates else None,
                    cost_unknown=used - len(estimates))
