"""Local marketplace with simulated users. Data and audit writes share one transaction."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit


CONFIG = {"domain": "exchange", "brand": "拾光", "api_only": False, "title": "校园闲置市集", "categories": ["数码", "图书"], "items": [["机械键盘", "数码", "白色青轴，附连接线。", 8500], ["中国建筑史", "图书", "有少量铅笔批注。", 1800]]}
FINGERPRINT = sha256(json.dumps(CONFIG, sort_keys=True).encode()).hexdigest()
PUBLIC = {key: CONFIG[key] for key in ("title", "brand", "categories")}
USERS = ("alice", "bob", "chen")
FRONT = Path(__file__).resolve().parents[1] / "frontend"
FILES = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
         "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}


class Invalid(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


@contextmanager
def transaction(path, write=False):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def listing_fields(data):
    if set(data) != {"title", "category", "description", "price_cents"}:
        raise Invalid(400, "商品字段不完整或包含未知字段。")
    for label, field, limit in (("标题", "title", 40), ("描述", "description", 140)):
        value = data[field]
        if (not isinstance(value, str) or not value.strip() or len(value) > limit
                or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", value)):
            raise Invalid(400, f"{label}须为 1 至 {limit} 个可见字符。")
    if data["category"] not in CONFIG["categories"]:
        raise Invalid(400, "请选择已有分类。")
    price = data["price_cents"]
    if type(price) is not int or not 1 <= price <= 100_000_000:
        raise Invalid(400, "价格须为 1 至 100000000 之间的整数，单位为分。")
    return data["title"].strip(), data["category"], data["description"].strip(), price


def publish(db, seller, data):
    return db.execute("""INSERT INTO listings(title,category,description,price_cents,seller)
                         VALUES(?,?,?,?,?)""", (*listing_fields(data), seller)).lastrowid


def initialize(path):
    if path is None:
        raise ValueError("请用 --db 指定此市集的独立数据库。")
    path.parent.mkdir(parents=True, exist_ok=True)
    with transaction(path, True) as db:
        existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if existing:
            if (not {"exchange_profile", "listings", "orders", "audit"} <= existing
                    or not db.execute("SELECT 1 FROM exchange_profile WHERE fingerprint=?", (FINGERPRINT,)).fetchone()):
                raise ValueError("数据库与当前市集配置不匹配，请另选文件。")
            return
        db.execute("CREATE TABLE exchange_profile (fingerprint TEXT PRIMARY KEY)")
        db.execute("INSERT INTO exchange_profile VALUES (?)", (FINGERPRINT,))
        db.execute("""CREATE TABLE listings (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, category TEXT NOT NULL, description TEXT NOT NULL,
            price_cents INTEGER NOT NULL CHECK(price_cents BETWEEN 1 AND 100000000),
            seller TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'available'
            CHECK(status IN ('available','reserved','sold')))""")
        db.execute("""CREATE TABLE orders (
            id INTEGER PRIMARY KEY, listing_id INTEGER NOT NULL REFERENCES listings(id),
            buyer TEXT NOT NULL, seller TEXT NOT NULL CHECK(buyer<>seller),
            price_cents INTEGER NOT NULL CHECK(price_cents BETWEEN 1 AND 100000000),
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','cancelled','handed_over','completed')))""")
        db.execute("CREATE UNIQUE INDEX one_sale ON orders(listing_id) WHERE status<>'cancelled'")
        db.execute("""CREATE TABLE audit (
            id INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL,
            listing_id INTEGER NOT NULL REFERENCES listings(id), order_id INTEGER REFERENCES orders(id),
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        for title, category, description, price in CONFIG["items"]:
            publish(db, "alice", dict(title=title, category=category, description=description, price_cents=price))


def dashboard(path, user):
    with transaction(path) as db:
        listings = [dict(row) for row in db.execute("SELECT * FROM listings ORDER BY id")]
        orders = [dict(row) for row in db.execute(
            "SELECT * FROM orders WHERE buyer=? OR seller=? ORDER BY id", (user, user))]
        return dict(config=PUBLIC, listings=listings, orders=orders,
                    audit_count=db.execute("SELECT COUNT(*) FROM audit").fetchone()[0])


# Required participant, current order state, new order state, new listing state.
TRANSITIONS = {
    "cancel": ("buyer", "pending", "cancelled", "available"),
    "handover": ("seller", "pending", "handed_over", "reserved"),
    "confirm": ("buyer", "handed_over", "completed", "sold"),
}


def change(path, user, data, action, key):
    if action != "publish" and data:
        raise Invalid(400, "交易操作只接受空对象。")
    # Acquire the SQLite write lock before reading either state. Never trust
    # a client-provided participant, price or status.
    with transaction(path, True) as db:
        if action == "publish":
            listing_id = publish(db, user, data)
            order_id = None
        elif action == "buy":
            listing_id = key
            item = db.execute("SELECT * FROM listings WHERE id=?", (key,)).fetchone()
            if not item:
                raise Invalid(404, "商品不存在。")
            if user == item["seller"]:
                raise Invalid(403, "不能购买自己发布的商品。")
            if item["status"] != "available":
                raise Invalid(409, "商品已被预订或售出。")
            db.execute("UPDATE listings SET status='reserved' WHERE id=?", (key,))
            order_id = db.execute("""INSERT INTO orders(listing_id,buyer,seller,price_cents)
                                     VALUES(?,?,?,?)""", (key, user, item["seller"], item["price_cents"])).lastrowid
        else:
            order_id = key
            order = db.execute("SELECT * FROM orders WHERE id=?", (key,)).fetchone()
            if not order:
                raise Invalid(404, "订单不存在。")
            role, required, target, item_status = TRANSITIONS[action]
            if user != order[role]:
                raise Invalid(403, "当前身份不能进行这项订单操作。")
            if order["status"] != required:
                raise Invalid(409, "订单状态已变化，请刷新后核对。")
            listing_id = order["listing_id"]
            changed = db.execute("UPDATE listings SET status=? WHERE id=? AND status='reserved'",
                                 (item_status, listing_id)).rowcount
            if changed != 1:
                raise Invalid(409, "商品与订单状态不一致，请核对。")
            db.execute("UPDATE orders SET status=? WHERE id=?", (target, order_id))
        db.execute("INSERT INTO audit(actor,action,listing_id,order_id) VALUES(?,?,?,?)",
                   (user, action, listing_id, order_id))
        if order_id is None:
            return dict(db.execute("SELECT * FROM listings WHERE id=?", (listing_id,)).fetchone())
        return dict(db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone())


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise Invalid(400, "不能重复提交同一字段。")
    return result


class Handler(BaseHTTPRequestHandler):
    timeout = 8

    def log_message(self, *args):
        pass

    def reply(self, code, data, mime="application/json"):
        payload = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; "
                         "object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def read_payload(self):
        # Read bounded requests before even a 403/404. Closing a socket with
        # unread POST bytes can reset the connection on Windows.
        sizes = self.headers.get_all("Content-Length", [])
        if len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,9}", sizes[0]) or "Transfer-Encoding" in self.headers:
            raise Invalid(400, "请求长度无效。")
        size = int(sizes[0])
        if size > 4096:
            raise Invalid(413, "数据过长。")
        payload = self.rfile.read(size)
        if len(payload) != size:
            raise Invalid(400, "请求内容不完整。")
        return payload

    def body(self, payload):
        if self.headers.get_content_type() != "application/json":
            raise Invalid(415, "请提交 JSON 数据。")
        try:
            value = json.loads(payload.decode("utf8"), object_pairs_hook=unique_fields)
        except (ValueError, RecursionError):
            raise Invalid(400, "数据格式有误。") from None
        if not isinstance(value, dict):
            raise Invalid(400, "需要 JSON 对象。")
        return value

    def dispatch(self):
        payload = self.read_payload() if self.command == "POST" else None
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        port = self.server.server_port
        if (len(hosts) != 1 or hosts[0] not in (f"127.0.0.1:{port}", f"localhost:{port}")
                or origins and origins != ["http://" + hosts[0]]
                or self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")):
            raise Invalid(403, "仅允许本机同源访问。")
        path = urlsplit(self.path).path
        if self.command == "GET" and not CONFIG["api_only"] and path in FILES:
            name, mime = FILES[path]
            file = FRONT / name
            if file.is_file() and not file.is_symlink() and not FRONT.is_symlink():
                return self.reply(200, file.read_bytes(), mime)
        buy = re.fullmatch(r"/api/listings/([1-9][0-9]{0,17})/buy", path)
        step = re.fullmatch(r"/api/orders/([1-9][0-9]{0,17})/(cancel|handover|confirm)", path)
        if not (self.command == "GET" and path == "/api/dashboard"
                or self.command == "POST" and (path == "/api/listings" or buy or step)):
            raise Invalid(404, "未找到对应接口。")
        users = self.headers.get_all("X-User", [])
        if len(users) != 1 or users[0] not in USERS:
            raise Invalid(403, "请选择有效的模拟身份。")
        if self.command == "GET":
            return self.reply(200, dashboard(self.server.db, users[0]))
        action = "buy" if buy else step[2] if step else "publish"
        key = int((buy or step)[1]) if buy or step else None
        return self.reply(200 if step else 201, change(self.server.db, users[0], self.body(payload), action, key))

    def do_GET(self):
        try:
            self.dispatch()
        except Invalid as exc:
            self.reply(exc.code, {"error": str(exc)})
        except sqlite3.Error:
            self.reply(503, {"error": "存储暂不可用，本次操作已回滚。"})
        except ValueError:
            self.reply(400, {"error": "无法读取该请求。"})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    do_POST = do_GET


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path)
    args = parser.parse_args()
    initialize(args.db)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.db = args.db
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
