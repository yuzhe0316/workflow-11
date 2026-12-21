"""Black-box acceptance of an API-only package, independent of the packaged tests."""
from contextlib import closing
from http.client import HTTPConnection
import json
import sqlite3
from urllib.parse import urlsplit


CHECKS = ("可用资源与选项", "成功写入与重复拒绝", "账户隔离、取消权限与释放", "审计对账与重启持久化")


def exercise(url, domain, database, prior=None, *, catalog=None, utilization=False):
    parsed = urlsplit(url)
    if parsed.hostname != "127.0.0.1" or not parsed.port or parsed.scheme != "http":
        raise ValueError("只验证本机临时服务")
    results = []

    def call(path, expected, user="alice", data=None):
        conn = HTTPConnection("127.0.0.1", parsed.port, timeout=5)
        try:
            conn.request("GET" if data is None else "POST", path, body=None if data is None else json.dumps(data),
                         headers={"Content-Type": "application/json", "X-User": user})
            reply = conn.getresponse()
            raw = reply.read(1024 * 1024)
            if reply.status != expected:
                raise ValueError(f"独立接口复验失败 · {path} 期望 {expected}，实际 {reply.status}")
            results.append(dict(path=path, status=reply.status, user=user))
            return json.loads(raw) if expected in (200, 201) else None
        finally:
            conn.close()

    def snapshot(user="alice"):
        dashboard = call("/api/dashboard", 200, user)
        resources = dashboard["resources"]
        if catalog and (dashboard.get("title") != catalog["title"] or dashboard.get("unit") != catalog["unit"]
                        or [[r["name"],r["category"],r["detail"]] for r in resources] != catalog["items"]):
            raise ValueError("HTTP 返回的清单与冻结资料不一致")
        if utilization:
            groups = dict.fromkeys(r["category"] for r in resources)
            for name in groups:
                entries = [s for r in resources if r["category"]==name for s in r["slots"]]
                groups[name] = dict(category=name, total=len(entries), used=sum(s["available"] is False for s in entries))
            if list(groups.values()) != dashboard.get("utilization"):
                raise ValueError("分类占用汇总与逐项明细不符")
        return dashboard

    initial = snapshot()
    if prior:
        resource, slot, first_id, next_id = prior["booking"]
        records = initial["bookings"]
        other = snapshot("bob")["bookings"]
        if (initial["domain"] != domain or len(records) != 1 or len(other) != 1
                or (records[0]["id"],records[0]["status"]) != (first_id,"cancelled")
                or (other[0]["id"],other[0]["status"]) != (next_id,"active")
                or other[0]["resource_id"] != resource or other[0]["slot"] != slot
                or not any(r["id"] == resource and any(s["id"] == slot and not s["available"] for s in r["slots"])
                           for r in initial["resources"])):
            raise ValueError("重启后账户数据、取消记录或占用状态与提交结果不一致")
        with closing(sqlite3.connect(database.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            log = db.execute("SELECT booking_id,actor,action FROM audit ORDER BY id").fetchall()
        if log != [(first_id,"alice","book"),(first_id,"alice","cancel"),(next_id,"bob","book")]:
            raise ValueError("审计记录与已提交的操作不一致")
        checks = list(CHECKS)
        if utilization:
            from .utilization import ASSERTION
            checks.append(ASSERTION)
        return dict(passed=True, tests=len(checks), checks=checks,
                    transactions=prior["transactions"] + results, restart=True, audit_entries=len(log),
                    summary="独立 HTTP 操作后重启服务，复核了双账户记录、占用状态与审计流水。")
    first = initial["resources"][0]
    slot = first["slots"][0]
    if initial["domain"] != domain or not slot["available"] or initial["bookings"]:
        raise ValueError("服务返回的业务规则或初始状态不符")
    request = dict(resource_id=first["id"], slot=slot["id"])
    created = call("/api/bookings", 201, data=request)
    call("/api/bookings", 409, "bob", request)
    cancel = f"/api/bookings/{created['id']}/cancel"
    call(cancel, 403, "bob", {})
    if (snapshot("bob")["bookings"] or snapshot()["resources"][0]["slots"][0]["available"]
            or not any(b["id"] == created["id"] and b["status"] == "active" for b in snapshot()["bookings"])):
        raise ValueError("越权请求改变了业务数据或泄露他人记录")
    call(cancel, 200, data={})
    call(cancel, 409, data={})
    if not snapshot()["resources"][0]["slots"][0]["available"]:
        raise ValueError("取消后名额未恢复")
    next_booking = call("/api/bookings", 201, "bob", request)
    return dict(booking=(first["id"], slot["id"], created["id"], next_booking["id"]), transactions=results)
