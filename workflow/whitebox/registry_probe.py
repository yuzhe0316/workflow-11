"""Verify the registry's HTTP contract and committed SQLite data across two processes."""
from contextlib import closing
from http.client import HTTPConnection
import json
import sqlite3
from urllib.parse import urlsplit


CHECKS = ("清单与字段", "增改删与版本冲突", "权限与非法输入", "分类对账与重启")
FIELDS = ("name", "category", "status", "value")
COLUMNS = ("id", *FIELDS, "version")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _storage(database, expected, events):
    """Verify totals against the actual rows, including writes rejected by the service."""
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        rows = db.execute("SELECT id,name,category,status,value,version FROM records ORDER BY id").fetchall()
        audit = db.execute("SELECT actor,action,record_id,version FROM audit ORDER BY id").fetchall()
    _require(rows == [tuple(row[key] for key in COLUMNS) for row in expected],
             "HTTP 清单与已提交的数据库记录不符")
    _require(audit == [("admin", *event) for event in events], "审计流水与操作、操作者或版本不符")


def exercise(url, domain, database, prior=None, *, catalog=None, utilization=False):
    """Create and update only a new record. Leave it present for the restart check."""
    parsed = urlsplit(url)
    _require(parsed.scheme == "http" and parsed.hostname == "127.0.0.1" and parsed.port
             and url == f"http://127.0.0.1:{parsed.port}", "只验证本机临时服务")
    _require(domain == "registry" and catalog and catalog.get("items"), "缺少冻结的台账配置")
    config = {key: catalog[key] for key in ("title", "unit", "brand", "name_label", "value_label",
                                           "value_unit", "categories", "statuses")}
    results = []

    def call(path, expected, user="admin", data=None):
        with closing(HTTPConnection("127.0.0.1", parsed.port, timeout=5)) as conn:
            conn.request("GET" if data is None else "POST", path,
                         body=None if data is None else json.dumps(data),
                         headers={"Content-Type": "application/json", "X-User": user})
            reply = conn.getresponse()
            raw = reply.read(1_048_577)
            _require(reply.status == expected and len(raw) <= 1_048_576,
                     f"台账接口 {path} 期望 {expected}，实际 {reply.status}，或响应过大")
            results.append(dict(path=path, user=user, status=reply.status))
            if expected in (200, 201):
                _require(reply.headers.get_content_type() == "application/json", "台账响应未标明 JSON 格式")
                return json.loads(raw)

    def verify(expected, events):
        summary = []
        for category in config["categories"]:
            numbers = [r["value"] for r in expected if r["category"] == category]
            summary.append(dict(category=category, count=len(numbers), total=sum(numbers)))
        for user in ("admin", "viewer"):
            current = call("/api/dashboard", 200, user)
            _require(current["config"] == config, "服务字段、单位或可选项与冻结清单不符")
            _require(current["records"] == expected and all(
                type(row[key]) is int for row in current["records"] for key in ("id", "value", "version")),
                "台账记录与预期的版本、字段或顺序不一致")
            _require(current["summary"] == summary and all(
                type(row[key]) is int for row in current["summary"] for key in ("count", "total")),
                "分类统计与明细逐项计算结果不符")
            _require(type(current["audit_count"]) is int and current["audit_count"] == len(events),
                     "台账审计计数不符")
        _storage(database, expected, events)

    call("/", 404)
    call("/api/dashboard", 403, "unknown")
    if prior is not None:
        baseline, edited = prior["baseline"], prior["edited"]
        key = edited["id"]
        events = [("create", key, 1), ("update", key, 2)]
        verify([*baseline, edited], events)
        delete = f"/api/records/{key}/delete"
        call(delete, 403, "viewer", {"version": 2})
        call(delete, 409, data={"version": 1})
        verify([*baseline, edited], events)
        result = call(delete, 200, data={"version": 2})
        _require(result == {"id": key, "deleted": True}, "删除回执与当前记录不符")
        call(delete, 404, data={"version": 2})
        events.append(("delete", key, 2))
        verify(baseline, events)
        return dict(passed=True, tests=len(CHECKS), checks=list(CHECKS), restart=True,
                    audit_entries=len(events), transactions=prior["transactions"] + results,
                    summary="已核对配置、读写权限、增改删、过期写入、重启后的明细、分类汇总和三笔审计。")

    baseline = call("/api/dashboard", 200)["records"]
    ids = [row["id"] for row in baseline]
    _require(all(type(key) is int and key > 0 for key in ids) and ids == sorted(set(ids))
             and all(row["version"] == 1 for row in baseline)
             and [[r[k] for k in FIELDS] for r in baseline] == catalog["items"],
             "台账初始记录与冻结样例不符，请使用新的临时数据库")
    verify(baseline, [])
    name = "接口核对记录"
    while any(r["name"] == name for r in baseline):
        name += "甲"
    payload = dict(name=name, category=config["categories"][0], status=config["statuses"][0], value=0)
    create = "/api/records"
    call(create, 403, "viewer", payload)
    for invalid in (-1, 1_000_001, True, "1"):
        call(create, 400, data=dict(payload, value=invalid))
    verify(baseline, [])
    created = call(create, 201, data=payload)
    key = created["id"]
    _require(type(key) is int and key > max(ids) and created == dict(payload, id=key, version=1),
             "新增记录的编号、字段或初始版本不符")
    events = [("create", key, 1)]
    call(create, 409, data=payload)
    update = f"/api/records/{key}/update"
    change = dict(payload, category=config["categories"][1], status=config["statuses"][1], value=1_000_000)
    call(update, 403, "viewer", dict(change, version=1))
    verify([*baseline, created], events)
    edited = call(update, 200, data=dict(change, version=1))
    _require(edited == dict(change, id=key, version=2), "修改回执与目标字段或版本不符")
    call(update, 409, data=dict(payload, version=1))
    verify([*baseline, edited], [*events, ("update", key, 2)])
    return dict(baseline=baseline, edited=edited, transactions=results)
