"""Check the marketplace over HTTP and reconcile committed SQLite rows across a restart."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import sqlite3
from threading import Barrier
from urllib.parse import urlsplit


CHECKS = ("发布与校验", "下单冲突与取消", "交付收货与隐私", "审计对账与重启")
ITEM = ("title", "category", "description", "price_cents")
LISTING = ("id", *ITEM, "seller", "status")
ORDER = ("id", "listing_id", "buyer", "seller", "price_cents", "status")
USERS = ("alice", "bob", "chen")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _storage(database, listings, orders, events):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        for table, columns, expected in (("listings", LISTING, listings), ("orders", ORDER, orders)):
            rows = db.execute(f"SELECT {','.join(columns)} FROM {table} ORDER BY id").fetchall()
            _require(rows == [tuple(row[key] for key in columns) for row in expected],
                     f"数据库 {table} 与预期明细不符")
        log = db.execute("SELECT actor,action,listing_id,order_id FROM audit ORDER BY id").fetchall()
        _require(log == events, "审计流水中的身份、操作、商品或订单不符")


def exercise(url, domain, database, prior=None, *, catalog=None):
    """Only trade a newly published item. Confirm it in the second process."""
    parsed = urlsplit(url)
    _require(parsed.port and parsed.port >= 1024 and url == f"http://127.0.0.1:{parsed.port}",
             "只验证本机临时服务")
    _require(domain == "exchange" and catalog and 2 <= len(catalog["items"]) <= 12,
             "缺少冻结的市集配置")
    config = {key: catalog[key] for key in ("title", "brand", "categories")}
    results = []

    def call(path, expected, user="alice", data=None):
        with closing(HTTPConnection("127.0.0.1", parsed.port, timeout=8)) as conn:
            conn.request("GET" if data is None else "POST", path,
                         body=None if data is None else json.dumps(data),
                         headers={"Content-Type": "application/json", "X-User": user})
            reply = conn.getresponse()
            raw = reply.read(1_048_577)
            _require(reply.status in (expected if isinstance(expected, tuple) else (expected,))
                     and len(raw) <= 1_048_576,
                     f"市集接口 {path} 期望 {expected}，实际 {reply.status}，或响应过大")
            results.append(dict(path=path, user=user, status=reply.status))
            if reply.status in (200, 201):
                _require(reply.headers.get_content_type() == "application/json", "市集响应未标明 JSON 格式")
                result = json.loads(raw)
                _require(isinstance(result, dict), "市集响应应为 JSON 对象")
                return result

    def verify():
        for user in USERS:
            current = call("/api/dashboard", 200, user)
            personal = [order for order in orders if user in (order["seller"], order["buyer"])]
            _require(current["config"] == config and current["listings"] == listings,
                     "市集配置、商品明细、价格或库存状态不符")
            _require(current["orders"] == personal, "订单状态不符或存在跨用户订单泄露")
            _require(all(type(row[key]) is int for row in current["listings"] + current["orders"]
                         for key in ("id", "price_cents", "listing_id") if key in row),
                     "商品、订单编号和分值须为整数")
            _require(type(current["audit_count"]) is int and current["audit_count"] == len(events),
                     "市集有效交易数与审计计数不符")
        _storage(database, listings, orders, events)

    call("/api/dashboard", 403, "unknown")
    if prior is not None:
        listings, orders = prior["listings"], prior["orders"]
        events = [tuple(event) for event in prior["events"]]
        verify()
        order = orders[-1]
        prefix = f"/api/orders/{order['id']}/"
        call(prefix + "confirm", 403, "alice", {})
        call(prefix + "cancel", 409, order["buyer"], {})
        call(prefix + "handover", 409, "alice", {})
        verify()
        received = call(prefix + "confirm", 200, order["buyer"], {})
        order["status"] = "completed"
        listings[-1]["status"] = "sold"
        _require(received == order, "收货回执不符")
        events.append((order["buyer"], "confirm", order["listing_id"], order["id"]))
        call(prefix + "confirm", 409, order["buyer"], {})
        call(f"/api/listings/{order['listing_id']}/buy", 409, orders[0]["buyer"], {})
        verify()
        return dict(passed=True, tests=len(CHECKS), checks=list(CHECKS), domain=domain, restart=True,
                    audit_entries=len(events), transactions=prior["transactions"] + results,
                    summary="已核对发布、并发抢购、取消重购、交付、重启后收货、订单隔离与六笔审计流水。")

    listings = call("/api/dashboard", 200)["listings"]
    ids = [row["id"] for row in listings]
    _require(all(type(key) is int and key > 0 for key in ids) and ids == sorted(set(ids))
             and all(row["seller"] == "alice" and row["status"] == "available" for row in listings)
             and [[row[k] for k in ITEM] for row in listings] == catalog["items"],
             "市集初始商品与冻结样例不符，请使用新的临时数据库")
    orders, events = [], []
    verify()
    create = "/api/listings"
    payload = dict(title="验收用折叠灯", category=config["categories"][0],
                   description="可调亮度，含充电线。", price_cents=12345)
    for price in (0, -1, 100_000_001, True, 1.5, "10"):
        call(create, 400, data=dict(payload, price_cents=price))
    for invalid in (dict(title=" "), dict(title="甲" * 41), dict(description=""),
                    dict(description="乙" * 141), dict(category=""), dict(seller="bob")):
        call(create, 400, data={**payload, **invalid})
    verify()
    published = call(create, 201, data=payload)
    key = published["id"]
    listing = dict(payload, id=key, seller="alice", status="available")
    _require(type(key) is int and key > ids[-1] and published == listing, "发布回执不符")
    listings.append(listing)
    events.append(("alice", "publish", key, None))
    buy = f"{create}/{key}/buy"
    call(buy, 403, "alice", {})
    call(buy, 400, "bob", {"price_cents": 1})
    verify()

    def reserve(buyer, response):
        oid = response["id"]
        expected = dict(id=oid, listing_id=key, buyer=buyer, seller="alice",
                        price_cents=payload["price_cents"], status="pending")
        _require(type(oid) is int and oid > (orders[-1]["id"] if orders else 0)
                 and response == expected, "订单回执的编号、买卖方、价格或状态不符")
        orders.append(expected)
        events.append((buyer, "buy", key, oid))
        listing["status"] = "reserved"
        verify()
        return f"/api/orders/{oid}/"

    start = Barrier(2, timeout=5)

    def compete(user):
        start.wait()
        return call(buy, (201, 409), user, {})

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = dict(zip(USERS[1:], pool.map(compete, USERS[1:])))
    winners = [user for user, receipt in attempts.items() if receipt is not None]
    _require(len(winners) == 1, "并发抢购必须仅成功一次")
    winner = winners[0]
    other = next(user for user in attempts if user != winner)
    first = reserve(winner, attempts[winner])
    call(first + "cancel", 403, other, {})
    call(first + "handover", 403, winner, {})
    call(first + "confirm", 409, winner, {})
    verify()
    cancelled = call(first + "cancel", 200, winner, {})
    orders[0]["status"] = "cancelled"
    listing["status"] = "available"
    _require(cancelled == orders[0], "取消回执不符")
    events.append((winner, "cancel", key, orders[0]["id"]))
    verify()
    second = reserve(other, call(buy, 201, other, {}))
    call(first + "cancel", 409, winner, {})
    call(first + "handover", 409, "alice", {})
    verify()
    handed = call(second + "handover", 200, "alice", {})
    orders[-1]["status"] = "handed_over"
    _require(handed == orders[-1], "交付回执不符")
    events.append(("alice", "handover", key, orders[-1]["id"]))
    verify()
    return dict(listings=listings, orders=orders, events=events, transactions=results)
