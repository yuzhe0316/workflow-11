"""Local registry with simulated users. Data and audit writes share one transaction."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit


CONFIG = {"domain": "registry", "brand": "物录", "api_only": False, "title": "设备台账", "unit": "设备", "name_label": "设备名称", "value_label": "库存", "value_unit": "台", "categories": ["办公", "教学"], "statuses": ["在用", "备用"], "items": [["投影仪", "教学", "在用", 5], ["扫描仪", "办公", "备用", 2]]}
FINGERPRINT = sha256(json.dumps(CONFIG, sort_keys=True).encode()).hexdigest()
PUBLIC = {key: CONFIG[key] for key in ("title", "unit", "brand", "name_label", "value_label",
                                      "value_unit", "categories", "statuses")}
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
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def validate(data):
    name, category, status, value = (data[key] for key in ("name", "category", "status", "value"))
    if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 32
            or re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", name)):
        raise Invalid(400, CONFIG["name_label"] + "须为 1 至 32 个可见字符。")
    if category not in CONFIG["categories"] or status not in CONFIG["statuses"]:
        raise Invalid(400, "请选择清单中已有的分类与状态。")
    if type(value) is not int or not 0 <= value <= 1_000_000:
        raise Invalid(400, CONFIG["value_label"] + "须为 0 至 1000000 之间的整数。")
    return name.strip(), category, status, value


def initialize(path):
    if path is None:
        raise ValueError("请用 --db 指定此台账的独立数据库。")
    path.parent.mkdir(parents=True, exist_ok=True)
    with transaction(path, True) as db:
        # A marker distinguishes a new database from a deliberately emptied one.
        existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if existing:
            if (not {"registry_profile", "records", "audit"} <= existing
                    or not db.execute("SELECT 1 FROM registry_profile WHERE fingerprint=?", (FINGERPRINT,)).fetchone()):
                raise ValueError("数据库与当前台账配置不匹配，请另选文件。")
            return
        db.execute("CREATE TABLE registry_profile (fingerprint TEXT PRIMARY KEY)")
        db.execute("INSERT INTO registry_profile VALUES (?)", (FINGERPRINT,))
        db.execute("""CREATE TABLE records (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            category TEXT NOT NULL, status TEXT NOT NULL,
            value INTEGER NOT NULL CHECK(value BETWEEN 0 AND 1000000),
            version INTEGER NOT NULL DEFAULT 1 CHECK(version > 0))""")
        # Keep the history when an item is removed and never reuse a deleted ID.
        db.execute("""CREATE TABLE audit (
            id INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL,
            record_id INTEGER NOT NULL, version INTEGER NOT NULL,
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        for name, category, status, value in CONFIG["items"]:
            entry = validate(dict(name=name, category=category, status=status, value=value))
            db.execute("INSERT INTO records(name,category,status,value) VALUES(?,?,?,?)", entry)


def dashboard(path):
    with transaction(path) as db:
        records = [dict(row) for row in db.execute("SELECT * FROM records ORDER BY id")]
        totals = {row["category"]: dict(row) for row in db.execute(
            "SELECT category, COUNT(*) AS count, SUM(value) AS total FROM records GROUP BY category")}
        summary = [totals.get(c, dict(category=c, count=0, total=0)) for c in CONFIG["categories"]]
        return dict(config=PUBLIC, records=records, summary=summary,
                    audit_count=db.execute("SELECT COUNT(*) FROM audit").fetchone()[0])


def change(path, data, action, key):
    fields = {"name", "category", "status", "value"}
    expected = {"version"} if action == "delete" else fields | {"version"} if action == "update" else fields
    if set(data) != expected:
        raise Invalid(400, "提交字段不完整或包含未知字段。")
    if action != "create" and (type(data["version"]) is not int or not 1 <= data["version"] < 2**63):
        raise Invalid(400, "请提供有效的版本号。")
    if action != "delete":
        entry = validate(data)
    with transaction(path, True) as db:
        if action != "create":
            current = db.execute("SELECT version FROM records WHERE id=?", (key,)).fetchone()
            if not current:
                raise Invalid(404, "记录不存在。")
            if current["version"] != data["version"]:
                raise Invalid(409, "记录已由其他操作更新，请刷新后重新核对。")
        if action == "delete":
            db.execute("DELETE FROM records WHERE id=?", (key,))
            result, version = dict(id=key, deleted=True), data["version"]
        else:
            if db.execute("SELECT id FROM records WHERE name=? AND id<>?", (entry[0], key or 0)).fetchone():
                raise Invalid(409, CONFIG["name_label"] + "已存在。")
            if action == "create":
                key = db.execute("INSERT INTO records(name,category,status,value) VALUES(?,?,?,?)", entry).lastrowid
            else:
                db.execute("UPDATE records SET name=?,category=?,status=?,value=?,version=version+1 WHERE id=?",
                           (*entry, key))
            result = dict(db.execute("SELECT * FROM records WHERE id=?", (key,)).fetchone())
            version = result["version"]
        db.execute("INSERT INTO audit(actor,action,record_id,version) VALUES('admin',?,?,?)", (action, key, version))
        return result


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

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise Invalid(415, "请提交 JSON 数据。")
        sizes = self.headers.get_all("Content-Length", [])
        if len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,9}", sizes[0]) or "Transfer-Encoding" in self.headers:
            raise Invalid(400, "请求长度无效。")
        size = int(sizes[0])
        if size > 4096:
            raise Invalid(413, "数据过长。")
        try:
            value = json.loads(self.rfile.read(size).decode("utf8"), object_pairs_hook=unique_fields)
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
            name, mime = FILES[path]
            file = FRONT / name
            if file.is_file() and not file.is_symlink() and not FRONT.is_symlink():
                return self.reply(200, file.read_bytes(), mime)
        match = re.fullmatch(r"/api/records/([1-9][0-9]{0,17})/(update|delete)", path)
        if not (self.command == "GET" and path == "/api/dashboard"
                or self.command == "POST" and (path == "/api/records" or match)):
            raise Invalid(404, "未找到对应接口。")
        users = self.headers.get_all("X-User", [])
        if users == ["admin"]:
            if self.command == "POST":
                action, key = (match[2], int(match[1])) if match else ("create", None)
                return self.reply(200 if match else 201, change(self.server.db, self.body(), action, key))
        elif users != ["viewer"] or self.command != "GET":
            raise Invalid(403, "当前身份无权进行此操作。")
        return self.reply(200, dashboard(self.server.db))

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
