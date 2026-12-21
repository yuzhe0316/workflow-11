"""Loopback resource API for a local, simulated two-user workspace."""
import argparse
from contextlib import contextmanager
from datetime import date, timedelta
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

# Replaced as one data literal when an approved profile is assembled.
CONFIG = {"domain": "reservation", "brand": "时序", "api_only": False, "timed": True, "hours": [9, 10, 11, 13, 14, 15, 16, 17], "users": {"alice": "林墨", "bob": "周语"}, "resources": [["一号室", "一层", "六人"], ["二号室", "二层", "四人"]]}
FINGERPRINT = sha256(json.dumps(CONFIG, sort_keys=True).encode()).hexdigest()
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
FRONT = Path(__file__).resolve().parents[1] / "frontend"


class Invalid(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


@contextmanager
def transaction(path, write=False):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with transaction(path, True) as db:
        db.execute("CREATE TABLE IF NOT EXISTS profile (fingerprint TEXT PRIMARY KEY)")
        current = db.execute("SELECT fingerprint FROM profile").fetchone()
        if current and current[0] != FINGERPRINT:
            raise ValueError("已有数据库属于不同配置，请使用独立的 --db 文件。")
        db.execute("CREATE TABLE IF NOT EXISTS resources (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                   "category TEXT NOT NULL, detail TEXT NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY, resource_id INTEGER NOT NULL REFERENCES resources(id),
            slot TEXT NOT NULL, owner TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            status TEXT NOT NULL CHECK(status IN ('active', 'cancelled')))""")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS active_slot ON bookings(resource_id, slot) WHERE status='active'")
        db.execute("""CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY, booking_id INTEGER NOT NULL REFERENCES bookings(id),
            actor TEXT NOT NULL, action TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        if not current:
            db.execute("INSERT INTO profile VALUES (?)", (FINGERPRINT,))
            db.executemany("INSERT INTO resources(name,category,detail) VALUES(?,?,?)", CONFIG["resources"])


def slots():
    if not CONFIG["timed"]:
        return ["only"]
    today = date.today()
    return [f"{today + timedelta(days=d)}T{h:02}:00" for d in range(1, 8) for h in CONFIG["hours"]]


def dashboard(path, user):
    periods = slots()
    with transaction(path) as db:
        taken = {(row["resource_id"], row["slot"]) for row in db.execute(
            "SELECT resource_id,slot FROM bookings WHERE status='active'")}
        resources = [dict(r, slots=[dict(id=t, available=(r["id"], t) not in taken) for t in periods])
                     for r in db.execute("SELECT * FROM resources ORDER BY id")]
        own = [dict(row) for row in db.execute(
            "SELECT * FROM bookings WHERE owner=? ORDER BY id DESC", (user,))]
        return dict(domain=CONFIG["domain"], brand=CONFIG["brand"], user=user, users=CONFIG["users"],
                    timed=CONFIG["timed"], resources=resources, bookings=own)


def apply_change(path, user, body, cancel_id):
    with transaction(path, True) as db:
        if cancel_id is not None:
            if body:
                raise Invalid(400, "取消时不接受额外参数。")
            row = db.execute("SELECT * FROM bookings WHERE id=?", (cancel_id,)).fetchone()
            if not row:
                raise Invalid(404, "记录不存在。")
            if row["owner"] != user:
                raise Invalid(403, "只能取消本人的记录。")
            if row["status"] != "active":
                raise Invalid(409, "该记录已经取消。")
            if CONFIG["timed"] and row["slot"].split("T")[0] <= date.today().isoformat():
                raise Invalid(409, "已过取消期限。")
            db.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (cancel_id,))
            key, action = cancel_id, "cancel"
        else:
            if set(body) != {"resource_id", "slot"} or type(body["resource_id"]) is not int:
                raise Invalid(400, "请提供有效编号和可选项。")
            resource, slot = body["resource_id"], body["slot"]
            if not 0 < resource < 2**63 or slot not in slots():
                raise Invalid(400, "编号或可选项无效，请刷新后重试。")
            if not db.execute("SELECT id FROM resources WHERE id=?", (resource,)).fetchone():
                raise Invalid(404, "条目不存在。")
            if db.execute("SELECT 1 FROM bookings WHERE resource_id=? AND slot=? AND status='active'",
                          (resource, slot)).fetchone():
                raise Invalid(409, "已被预订，请选择其他可用项。")
            key = db.execute("INSERT INTO bookings(resource_id,slot,owner,status) VALUES(?,?,?,'active')",
                             (resource, slot, user)).lastrowid
            action = "book"
        db.execute("INSERT INTO audit(booking_id,actor,action) VALUES(?,?,?)", (key, user, action))
        return dict(db.execute("SELECT * FROM bookings WHERE id=?", (key,)).fetchone())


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
                         "frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise Invalid(415, "请提交 JSON 数据。")
        sizes = self.headers.get_all("Content-Length", [])
        if len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,9}", sizes[0]) or "Transfer-Encoding" in self.headers:
            raise Invalid(400, "请求长度无效。")
        size = int(sizes[0])
        if size > 2048:
            raise Invalid(413, "数据过长。")
        try:
            value = json.loads(self.rfile.read(size).decode("utf8"))
        except (ValueError, RecursionError):
            raise Invalid(400, "数据格式有误。") from None
        if not isinstance(value, dict):
            raise Invalid(400, "需要 JSON 对象。")
        return value

    def dispatch(self):
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        port = self.server.server_port
        if (len(hosts) != 1 or hosts[0] not in (f"127.0.0.1:{port}", f"localhost:{port}")
                or origins and origins != ["http://" + hosts[0]]
                or self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")):
            raise Invalid(403, "仅允许本机同源访问。")
        path = urlsplit(self.path).path
        if self.command == "GET" and not CONFIG["api_only"] and path in FILES:
            filename, mime = FILES[path]
            file = FRONT / filename
            if file.is_file() and not file.is_symlink() and not FRONT.is_symlink():
                return self.reply(200, file.read_bytes(), mime)
        cancel = re.fullmatch(r"/api/bookings/([1-9][0-9]{0,17})/cancel", path)
        if not (self.command == "GET" and path == "/api/dashboard"
                or self.command == "POST" and (cancel or path == "/api/bookings")):
            raise Invalid(404, "未找到对应接口。")
        users = self.headers.get_all("X-User", [])
        if len(users) != 1 or users[0] not in CONFIG["users"]:
            raise Invalid(403, "请选择有效的模拟身份。")
        if self.command == "GET":
            return self.reply(200, dashboard(self.server.db, users[0]))
        result = apply_change(self.server.db, users[0], self.body(), int(cancel[1]) if cancel else None)
        return self.reply(200 if cancel else 201, result)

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
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--db", type=Path, default=Path.home() / ".heliu" / f"local-{FINGERPRINT[:12]}.sqlite3")
    args = parser.parse_args()
    initialize(args.db)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.db = args.db
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()

