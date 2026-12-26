"""校园经费教学样板。公开的教学账号仅用于本机虚构数据，切勿用于实际财务。"""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Lock
from time import monotonic


TODAY = "2026-12-18"
TEACHER = "沈予安"
TEACHERS = {"teacher": TEACHER, "teacher2": "唐文嘉"}
DEMO_PASSWORDS = {"teacher": "teach-01", "teacher2": "teach-02", "finance": "audit-01"}
SESSION_COOKIE = "heliu_finance"
SESSION_TTL = 3600
SESSION_LOCK = Lock()
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
ASSETS = {"index.html": "text/html", "style.css": "text/css", "app.js": "text/javascript"}
# 年度预算（分）、样本已批占比（%）、虚构申请人。
COLLEGES = (
    ("engineering", "工学院", 124_000_000, 76, ("唐文嘉", TEACHER, "林知秋")),
    ("science", "理学院", 98_000_000, 69, ("江月白", "杨文竹", "赵青禾")),
    ("business", "经管学院", 84_000_000, 63, ("叶安琪", "许一帆", "谢怀远")),
    ("arts", "人文学院", 71_000_000, 58, ("方雨桐", "白若兰", "俞明泽")),
    ("design", "设计学院", 86_000_000, 81, ("顾清妍", "任亦航", "俞思齐")),
    ("education", "教育学院", 65_000_000, 67, ("吴芷晴", "陆嘉言", "陶新宇")),
)
TITLES = {
    "教学材料": ("课程资源与实验材料采购", "专业课程配套教具更新"),
    "科研设备": ("研究中心设备维保", "研究平台采集设备采购"),
    "差旅交通": ("校外联合调研差旅", "实训基地往返交通"),
    "学术交流": ("青年教师学术论坛", "跨校研究工作坊会务"),
    "办公耗材": ("教学中心打印耗材", "院系档案归集用品"),
    "学生实践": ("学生创新项目材料", "校企联合实践周"),
}


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


@contextmanager
def transaction(path, *, write=False):
    with closing(sqlite3.connect(path, timeout=10)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        # 先取得写锁再读取余额，避免两个审批同时使用同一笔可用额度。
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn


def audit(conn, claim_id, action, actor, timestamp):
    conn.execute("INSERT INTO audit(claim_id,action,actor,time) VALUES(?,?,?,?)",
                 (claim_id, action, actor, timestamp))


def seed(conn):
    """按月分配各院全年已批额，末笔使用差额，避免浮点和舍入误差。"""
    rows = []
    categories = list(TITLES)
    for i, (department, name, budget, percent, staff) in enumerate(COLLEGES):
        conn.execute("INSERT INTO departments VALUES(?,?,?)", (department, name, budget))
        for month, weight in enumerate((5, 3, 11, 8, 9, 13, 5, 3, 10, 11, 16, 6), 1):
            total = budget * percent * weight // 10000
            first = total * (56 + (month * 7 + i) % 16) // 100
            for part, amount in enumerate((first, total - first)):
                category = categories[(i + month + part * 2) % len(categories)]
                day = 1 + (i + month) % 6 + part * 8
                rows.append((f"2026-{month:02d}-{day:02d}", department, staff[(month + part) % 3],
                             category, TITLES[category][part], amount, "approved", ""))
        category = categories[i]
        rows.append((f"2026-{6 + i:02d}-22", department, staff[2], category, TITLES[category][1],
                     325_000 + 19_000 * i, "rejected", "请在报销事由中补充项目名称和对应课程。"))
        rows.append((f"2026-12-{12 + i}", department, staff[1], category, TITLES[category][0],
                     (2_865_000, 1_230_000, 386_050, 629_000, 182_600, 879_000)[i], "pending", ""))
    for row in sorted(rows):
        date, _, applicant, _, _, _, status, _ = row
        claim_id = conn.execute(
            "INSERT INTO claims(date,department,applicant,category,title,amount,status,reason) VALUES(?,?,?,?,?,?,?,?)",
            row,
        ).lastrowid
        audit(conn, claim_id, "提交申请", applicant, date + " 09:20:00")
        if status != "pending":
            action = "审核通过" if status == "approved" else "驳回申请"
            audit(conn, claim_id, action, "财务审核员", date + " 15:40:00")


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with transaction(path, write=True) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS departments (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, budget INTEGER NOT NULL CHECK(budget > 0))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS claims (
            id INTEGER PRIMARY KEY, department TEXT NOT NULL REFERENCES departments(id),
            applicant TEXT NOT NULL, category TEXT NOT NULL, title TEXT NOT NULL,
            amount INTEGER NOT NULL CHECK(typeof(amount)='integer' AND amount > 0),
            date TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected')),
            reason TEXT NOT NULL DEFAULT '')""")
        conn.execute("CREATE INDEX IF NOT EXISTS budget_usage ON claims(department,status)")
        conn.execute("""CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY, claim_id INTEGER NOT NULL REFERENCES claims(id),
            action TEXT NOT NULL, actor TEXT NOT NULL, time TEXT NOT NULL)""")
        if not conn.execute("SELECT 1 FROM departments LIMIT 1").fetchone():
            seed(conn)


def dashboard(path, role):
    if role not in TEACHERS and role != "finance":
        raise RequestError(403, "请选择有效的模拟身份。")
    with transaction(path) as conn:
        result = {
            "departments": [dict(row) for row in conn.execute("SELECT * FROM departments ORDER BY rowid")],
            "categories": list(TITLES),
        }
        if role in TEACHERS:
            identity = (TEACHERS[role],)
            result["claims"] = [dict(row) for row in conn.execute(
                "SELECT * FROM claims WHERE applicant=? ORDER BY date DESC, id DESC", identity)]
            result["audit"] = [dict(row) for row in conn.execute(
                """SELECT a.* FROM audit a JOIN claims c ON c.id=a.claim_id
                   WHERE c.applicant=? ORDER BY a.time DESC, a.id DESC""", identity)]
            # 全校预算与本人台账取自同一快照，图表仅接收分组后的金额和笔数。
            result["totals"] = [dict(row) for row in conn.execute(
                """SELECT department, category, substr(date,1,7)||'-01' AS date, status,
                          SUM(amount) AS amount, COUNT(*) AS count
                   FROM claims GROUP BY department, category, substr(date,1,7), status
                   ORDER BY department, category, date, status""")]
        else:
            result["claims"] = [dict(row) for row in conn.execute("SELECT * FROM claims ORDER BY date DESC, id DESC")]
            result["audit"] = [dict(row) for row in conn.execute("SELECT * FROM audit ORDER BY time DESC, id DESC")]
        return result


def text(value, label, limit, *, optional=False, multiline=False):
    if not isinstance(value, str):
        raise RequestError(400, f"{label}须为文字。")
    value = value.strip()
    if not value and not optional:
        raise RequestError(400, f"请填写{label}。")
    if multiline:
        value = value.replace("\r\n", "\n")
    if len(value) > limit or any(not ch.isprintable() and not (multiline and ch == "\n") for ch in value):
        raise RequestError(400, f"请检查{label}是否超过 {limit} 字或含有无效字符。")
    return value


def ensure_balance(conn, department, amount):
    row = conn.execute("SELECT budget FROM departments WHERE id=?", (department,)).fetchone()
    if not row:
        raise RequestError(400, "请选择有效学院。")
    spent = conn.execute(
        "SELECT COALESCE(SUM(amount),0) FROM claims WHERE department=? AND status='approved'", (department,)
    ).fetchone()[0]
    if amount > row["budget"] - spent:
        raise RequestError(409, "该申请超过学院年度可用预算。")


def change(path, role, data, claim_id=None):
    if claim_id is None and role not in TEACHERS:
        raise RequestError(403, "请切换到教师角色申报。")
    if claim_id is not None and role != "finance":
        raise RequestError(403, "请切换到财务角色审批。")
    with transaction(path, write=True) as conn:
        now = TODAY + datetime.now().strftime(" %H:%M:%S")
        if claim_id is None:
            if set(data) != {"department", "applicant", "category", "title", "amount"}:
                raise RequestError(400, "请仅提交学院、申请人、分类、事项和金额。")
            department = text(data["department"], "学院", 40)
            applicant = text(data["applicant"], "申请人", 30)
            if applicant != TEACHERS[role]:
                raise RequestError(403, "教师只能以当前模拟身份提交本人报销。")
            category = text(data["category"], "分类", 30)
            title = text(data["title"], "事项", 100)
            amount = data["amount"]
            if category not in TITLES:
                raise RequestError(400, "请选择有效经费分类。")
            if type(amount) is not int or amount <= 0:
                raise RequestError(400, "金额必须为正整数，单位为分。")
            ensure_balance(conn, department, amount)
            claim_id = conn.execute(
                "INSERT INTO claims(department,applicant,category,title,amount,date,status) "
                "VALUES(?,?,?,?,?,?,'pending')", (department, applicant, category, title, amount, TODAY)
            ).lastrowid
            audit(conn, claim_id, "提交申请", applicant, now)
        else:
            decision = data.get("decision")
            if set(data) - {"decision", "reason"} or decision not in ("approved", "rejected"):
                raise RequestError(400, "请选择通过或驳回。")
            reason = text(data.get("reason", ""), "审核原因", 200, optional=decision == "approved", multiline=True)
            claim = conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
            if not claim:
                raise RequestError(404, "申请不存在。")
            if claim["status"] != "pending":
                raise RequestError(409, "这笔申请已处理，请刷新后查看。")
            if decision == "approved":
                ensure_balance(conn, claim["department"], claim["amount"])
            conn.execute("UPDATE claims SET status=?,reason=? WHERE id=?", (decision, reason, claim_id))
            action = "审核通过" if decision == "approved" else "驳回申请"
            audit(conn, claim_id, action, "财务审核员", now)
        return dict(conn.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone())


class Handler(BaseHTTPRequestHandler):
    response_cookie = None

    def log_message(self, *args):
        pass

    def _reply(self, status, value, mime="application/json"):
        body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.response_cookie:
            self.send_header("Set-Cookie", self.response_cookie)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _check_origin(self):
        port = self.server.server_port
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        if (len(hosts) != 1 or hosts[0] not in (f"127.0.0.1:{port}", f"localhost:{port}")
                or origins and origins != ["http://" + hosts[0]]
                or self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")):
            raise RequestError(403, "仅允许本机同源访问。")

    def _token(self):
        tokens = []
        for header in self.headers.get_all("Cookie", []):
            for part in header.split(";"):
                key, _, value = part.strip().partition("=")
                if key == SESSION_COOKIE:
                    tokens.append(value)
        if len(tokens) == 1 and re.fullmatch(r"[0-9a-f]{64}", tokens[0]):
            return tokens[0]
        return None

    def _role(self, required=True):
        token = self._token()
        with SESSION_LOCK:
            sessions = getattr(self.server, "finance_sessions", {})
            role, expiry = sessions.get(token, (None, 0))
            if expiry <= monotonic():
                sessions.pop(token, None)
                role = None
        if required and not role:
            raise RequestError(401, "请先登录教学账号。")
        return role

    def _replace_session(self, role):
        # 会话仅存于当前服务实例，重启、退出、重新登录后旧令牌失效。
        previous = self._token()
        token = secrets.token_hex(32) if role else ""
        with SESSION_LOCK:
            if not hasattr(self.server, "finance_sessions"):
                self.server.finance_sessions = {}
            sessions = self.server.finance_sessions
            sessions.pop(previous, None)
            now = monotonic()
            for key, (_, expiry) in list(sessions.items()):
                if expiry <= now:
                    del sessions[key]
            if role:
                if len(sessions) >= 256:
                    del sessions[next(iter(sessions))]
                sessions[token] = (role, now + SESSION_TTL)
        self.response_cookie = (f"{SESSION_COOKIE}={token}; Path=/api/; HttpOnly; SameSite=Strict; "
                                f"Max-Age={SESSION_TTL if role else 0}")
        return self._reply(200, {"role": role})

    def _body(self):
        if self.headers.get_content_type() != "application/json":
            raise RequestError(415, "请提交 JSON 数据。")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch("[0-9]{1,9}", lengths[0]) or "Transfer-Encoding" in self.headers:
            raise RequestError(400, "请求长度无效。")
        size = int(lengths[0])
        if size > 8192:
            raise RequestError(413, "申请内容过长。")
        try:
            data = json.loads(self.rfile.read(size).decode("utf-8"))
        except (ValueError, RecursionError):
            raise RequestError(400, "JSON 格式无效。") from None
        if not isinstance(data, dict):
            raise RequestError(400, "请提交 JSON 对象。")
        return data

    def _route(self):
        self.response_cookie = None
        self._check_origin()
        route = self.path.partition("?")[0]
        if self.headers.get_all("X-Finance-Role", []):
            raise RequestError(403, "教学身份仅由登录会话确定。")
        if self.command in ("GET", "HEAD"):
            if route == "/api/session":
                return self._reply(200, {"role": self._role(required=False)})
            if route == "/api/dashboard":
                return self._reply(200, dashboard(self.server.database, self._role()))
            name = "index.html" if route == "/" else route.removeprefix("/")
            if name in ASSETS:
                asset = FRONTEND / name
                if asset.is_file() and not asset.is_symlink():
                    return self._reply(200, asset.read_bytes(), ASSETS[name])
        elif self.command == "POST":
            if route == "/api/login":
                data = self._body()
                username, password = data.get("username"), data.get("password")
                if (set(data) != {"username", "password"} or not isinstance(username, str)
                        or not isinstance(password, str) or username not in DEMO_PASSWORDS
                        or password != DEMO_PASSWORDS[username]):
                    raise RequestError(401, "教学账号或密码不正确。")
                return self._replace_session(username)
            if route == "/api/logout":
                if self._body():
                    raise RequestError(400, "退出登录不接受其他字段。")
                return self._replace_session(None)
            match = re.fullmatch(r"/api/claims/([1-9][0-9]{0,17})/decision", route)
            if route == "/api/claims" or match:
                result = change(self.server.database, self._role(), self._body(), int(match[1]) if match else None)
                return self._reply(200 if match else 201, result)
        else:
            raise RequestError(405, "不支持该请求方法。")
        raise RequestError(404, "找不到该资源。")

    def do_GET(self):
        try:
            self._route()
        except RequestError as exc:
            self._reply(exc.status, {"error": str(exc)})
        except sqlite3.Error:
            self._reply(503, {"error": "本机数据库暂时不可用，请刷新后核对结果。"})

    do_POST = do_HEAD = do_OPTIONS = do_PATCH = do_DELETE = do_PUT = do_GET


def main():
    parser = argparse.ArgumentParser(description="校园经费教学样板（虚构数据）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, help="默认保存在 ~/.heliu/campus-finance.sqlite3")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.database = (args.db or Path.home() / ".heliu" / "campus-finance.sqlite3").expanduser().resolve()
        initialize(server.database)
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
