"""教务管理教学样板。全部数据虚构，角色请求头仅用于本机演示。"""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs, urlsplit


FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
ASSETS = {"index.html": "text/html", "style.css": "text/css", "app.js": "text/javascript"}
STUDENT = {"id": "S001", "name": "林知夏", "major": "计算机科学与技术", "class_name": "计科 2401"}
TEACHER = {"id": "T001", "name": "沈清禾"}
TIMES = {1: ("08:00", "09:40"), 3: ("10:00", "11:40"), 5: ("14:00", "15:40"),
         7: ("16:00", "17:40"), 9: ("19:00", "20:40")}
# 课程编号、名称、工号、教师、开课学院、类别、学分、星期、起始节、教室、容量。
COURSES = (
    ("CS101", "数据结构", "T001", "沈清禾", "计算机学院", "专业必修", 4, 1, 1, "明理楼 A301", 30),
    ("MA102", "线性代数", "T002", "周行远", "理学院", "公共必修", 3, 2, 3, "求真楼 202", 40),
    ("EN103", "学术英语", "T003", "唐诗雨", "外国语学院", "公共必修", 2, 3, 5, "博雅楼 301", 24),
    ("CS201", "数据库原理", "T001", "沈清禾", "计算机学院", "专业必修", 3, 4, 3, "明理楼 B202", 30),
    ("CS301", "人工智能导论", "T001", "沈清禾", "计算机学院", "专业选修", 3, 5, 1, "创新楼 401", 12),
    ("AR202", "艺术鉴赏", "T004", "孟向晚", "艺术学院", "通识选修", 2, 5, 3, "致美楼 108", 12),
    ("PH201", "大学物理", "T005", "江星河", "理学院", "公共必修", 3, 1, 1, "求真楼 105", 45),
    ("EC206", "经济学原理", "T006", "韩如一", "经管学院", "通识选修", 2, 2, 7, "经世楼 211", 36),
    ("PE108", "羽毛球基础", "T007", "梁雨辰", "体育学院", "公共必修", 1, 3, 7, "体育馆 2 号场", 16),
    ("DS210", "交互设计", "T008", "何念初", "设计学院", "通识选修", 2, 2, 7, "致美楼 205", 24),
    ("HI103", "城市与文明", "T009", "陆景川", "人文学院", "通识选修", 2, 4, 9, "博雅楼 110", 32),
    ("EE205", "数字电路", "T010", "叶青松", "电子学院", "专业选修", 3, 1, 5, "工学楼 101", 30),
)


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


@contextmanager
def transaction(path, *, write=False):
    with closing(sqlite3.connect(path, timeout=10)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        # 先取得写锁再读余量、课表及成绩，避免竞态下多占名额或覆盖已发布成绩。
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn


def record(conn, course, student, action, actor, stamp=None):
    conn.execute("INSERT INTO audit(course_id,student_id,action,actor,time) VALUES(?,?,?,?,?)",
                 (course, student, action, actor, stamp or datetime.now().isoformat(" ", timespec="seconds")))


def seed(conn):
    conn.executemany("INSERT INTO courses VALUES(?,?,?,?,?,?,?,?,?,?,?)", COURSES)
    names = (STUDENT["name"], "顾云舒", "程安然", "王一帆", "黎思齐", "吴舟", "杨书宁", "汤子谦",
             "陈言", "徐可心", "方允", "张心悦", "何明月", "鲁以安", "蒋清欢", "郑松", "冯晓南")
    conn.executemany("INSERT INTO students VALUES(?,?)", [(f"S{i:03}", name) for i, name in enumerate(names, 1)])
    # 同时段课程使用互斥名单，满课由真实的 12 条选课记录产生。
    rosters = (range(1, 9), range(1, 16), range(1, 12), range(1, 8), range(2, 8), range(2, 14),
               range(9, 18), range(2, 10), range(2, 16), range(10, 18), range(2, 9), range(2, 13))
    for course, pupils in zip(COURSES, rosters, strict=True):
        code, _, _, teacher = course[:4]
        for n in pupils:
            student = f"S{n:03}"
            score = {"MA102": 92, "CS201": 87}.get(code) if n == 1 else (80 + n if n % 3 == 0 else None)
            published = score is not None and (code == "MA102" or n % 2 == 0)
            conn.execute("INSERT INTO enrollments(course_id,student_id,score,published) VALUES(?,?,?,?)",
                         (code, student, score, int(published)))
            record(conn, code, student, "选课", names[n - 1], "2026-09-01 08:30:00")
            if score is not None:
                record(conn, code, student, "录入成绩", teacher, "2026-12-01 14:00:00")
            if published:
                record(conn, code, student, "发布成绩", teacher, "2026-12-02 09:15:00")


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with transaction(path, write=True) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS students (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
        conn.execute("""CREATE TABLE IF NOT EXISTS courses (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, teacher_id TEXT NOT NULL, teacher TEXT NOT NULL,
            department TEXT NOT NULL, category TEXT NOT NULL, credits INTEGER NOT NULL,
            day INTEGER NOT NULL CHECK(day BETWEEN 1 AND 7), period INTEGER NOT NULL,
            room TEXT NOT NULL, capacity INTEGER NOT NULL CHECK(capacity>0))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS enrollments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, course_id TEXT NOT NULL REFERENCES courses(id),
            student_id TEXT NOT NULL REFERENCES students(id), score INTEGER,
            published INTEGER NOT NULL DEFAULT 0 CHECK(published IN (0,1)),
            CHECK(score IS NULL OR (typeof(score)='integer' AND score BETWEEN 0 AND 100)),
            CHECK(published=0 OR score IS NOT NULL), UNIQUE(course_id,student_id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY, course_id TEXT NOT NULL REFERENCES courses(id),
            student_id TEXT NOT NULL REFERENCES students(id), action TEXT NOT NULL,
            actor TEXT NOT NULL, time TEXT NOT NULL)""")
        if not conn.execute("SELECT 1 FROM courses LIMIT 1").fetchone():
            seed(conn)


def roster(conn, role):
    # 仅由服务端选择身份与课程范围。学生收到的草稿分数始终为 null。
    scope = "e.student_id=?" if role == "student" else "c.teacher_id=?"
    identity = STUDENT if role == "student" else TEACHER
    rows = conn.execute(f"""SELECT e.*,s.name student_name FROM enrollments e
                            JOIN students s ON e.student_id=s.id JOIN courses c ON e.course_id=c.id
                            WHERE {scope} ORDER BY e.student_id,e.id""", (identity["id"],))
    return [dict(r, published=bool(r["published"]),
                 score=r["score"] if role == "teacher" or r["published"] else None) for r in rows]


def catalog(conn, role):
    rows = conn.execute("""SELECT c.*, COUNT(e.id) AS enrolled FROM courses c
                           LEFT JOIN enrollments e ON e.course_id=c.id GROUP BY c.id ORDER BY c.rowid""")
    courses = [dict(r) for r in rows]
    mine = {}
    if role == "student":
        mine = {r["course_id"]: r for r in conn.execute("SELECT * FROM enrollments WHERE student_id=?",
                                                       (STUDENT["id"],))}
    for c in courses:
        selected = mine.get(c["id"])
        c["start"], c["end"] = TIMES[c["period"]]
        c["end_period"] = c["period"] + 1
        c["selected"] = selected is not None
        c["can_drop"] = selected is not None and selected["score"] is None
        c["conflict"] = next((other["id"] for other in courses
                              if other["id"] in mine and other["id"] != c["id"] and other["day"] == c["day"]
                              and abs(other["period"] - c["period"]) <= 1), "")
    return courses


def read_view(path, role, route, query):
    with transaction(path) as conn:
        courses = catalog(conn, role)
        if route == "/api/courses":
            term = parse_qs(query).get("q", [""])[0].strip().casefold()
            fields = ("id", "name", "teacher", "department", "category", "room")
            return {"courses": [c for c in courses if any(term in c[key].casefold() for key in fields)]}
        if route == "/api/timetable":
            selected = [c for c in courses if (c["selected"] if role == "student" else c["teacher_id"] == TEACHER["id"])]
            return {"courses": sorted(selected, key=lambda c: (c["day"], c["period"]))}
        if role == "student":
            logs = conn.execute("""SELECT id,course_id,action,actor,time FROM audit
                                   WHERE student_id=? AND action!='录入成绩' ORDER BY id DESC""", (STUDENT["id"],))
        else:
            logs = conn.execute("""SELECT a.id,a.course_id,a.action,a.actor,a.time FROM audit a
                                   JOIN courses c ON c.id=a.course_id WHERE c.teacher_id=? ORDER BY a.id DESC""",
                                (TEACHER["id"],))
        return dict(term="2026 秋季学期", role=role, student=STUDENT, teacher=TEACHER, courses=courses,
                    enrollments=roster(conn, role), audit=[dict(log) for log in logs])


def select_course(conn, code, action, data):
    if data:
        raise RequestError(400, "选退课不接受其他身份或参数。")
    course = next((c for c in catalog(conn, "student") if c["id"] == code), None)
    if not course:
        raise RequestError(404, "课程不存在。")
    student = STUDENT["id"]
    if action == "enroll":
        if course["selected"]:
            raise RequestError(409, "已选该课程，请勿重复选课。")
        if course["enrolled"] >= course["capacity"]:
            raise RequestError(409, "该课程人数已满。")
        if course["conflict"]:
            raise RequestError(409, f"该课程与 {course['conflict']} 时间冲突。")
        conn.execute("INSERT INTO enrollments(course_id, student_id) VALUES(?,?)", (code, student))
    else:
        if not course["selected"]:
            raise RequestError(409, "尚未选择该课程。")
        if not course["can_drop"]:
            raise RequestError(409, "该课程已进入成绩管理，不能退课。")
    row = next(r for r in roster(conn, "student") if r["course_id"] == code)
    if action == "drop":
        conn.execute("DELETE FROM enrollments WHERE id=?", (row["id"],))
    record(conn, code, student, "选课" if action == "enroll" else "退课", STUDENT["name"])
    return row


def grade(conn, enrollment_id, action, data):
    row = next((r for r in roster(conn, "teacher") if r["id"] == enrollment_id), None)
    if not row:
        raise RequestError(403, "只能操作本人任课的在册学生。")
    if row["published"]:
        raise RequestError(409, "成绩已发布，不能再次修改或发布。")
    if action == "grade":
        if set(data) != {"score"} or type(data["score"]) is not int or not 0 <= data["score"] <= 100:
            raise RequestError(400, "成绩必须是 0 到 100 的整数。")
        conn.execute("UPDATE enrollments SET score=? WHERE id=?", (data["score"], enrollment_id))
        row["score"] = data["score"]
        label = "录入成绩"
    else:
        if data:
            raise RequestError(400, "发布成绩不接受其他参数。")
        if row["score"] is None:
            raise RequestError(409, "请先录入成绩再发布。")
        conn.execute("UPDATE enrollments SET published=1 WHERE id=?", (enrollment_id,))
        row["published"] = True
        label = "发布成绩"
    record(conn, row["course_id"], row["student_id"], label, TEACHER["name"])
    return row


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, status, value, mime="application/json"):
        body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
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

    def _body(self):
        if self.headers.get_content_type() != "application/json":
            raise RequestError(415, "请提交 JSON 数据。")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch("[0-9]{1,9}", lengths[0]) or "Transfer-Encoding" in self.headers:
            raise RequestError(400, "请求长度无效。")
        size = int(lengths[0])
        if size > 8192:
            raise RequestError(413, "请求内容过长。")
        try:
            data = json.loads(self.rfile.read(size).decode("utf-8"))
        except (ValueError, RecursionError):
            raise RequestError(400, "JSON 格式无效。") from None
        if not isinstance(data, dict):
            raise RequestError(400, "请提交 JSON 对象。")
        return data

    def _route(self):
        self._check_origin()
        request = urlsplit(self.path)
        route = request.path
        roles = self.headers.get_all("X-Academic-Role", [])
        if self.command in ("GET", "HEAD"):
            if route in ("/api/dashboard", "/api/courses", "/api/timetable"):
                roles = roles or ["student"]
                if roles not in (["student"], ["teacher"]):
                    raise RequestError(403, "请选择学生或教师身份。")
                return self._reply(200, read_view(self.server.database, roles[0], route, request.query))
            name = "index.html" if route == "/" else route.removeprefix("/")
            if name in ASSETS:
                asset = FRONTEND / name
                if asset.is_file() and not asset.is_symlink():
                    return self._reply(200, asset.read_bytes(), ASSETS[name])
        elif self.command == "POST":
            course = re.fullmatch("/api/courses/([A-Z0-9]{1,16})/(enroll|drop)", route)
            enrollment = re.fullmatch("/api/enrollments/([1-9][0-9]{0,17})/(grade|publish)", route)
            if course or enrollment:
                if roles != (["student"] if course else ["teacher"]):
                    raise RequestError(403, "请使用学生身份选退课。" if course else "请使用教师身份管理成绩。")
                data = self._body()
                with transaction(self.server.database, write=True) as conn:
                    if course:
                        result = select_course(conn, course[1], course[2], data)
                    else:
                        result = grade(conn, int(enrollment[1]), enrollment[2], data)
                return self._reply(200, result)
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
    parser = argparse.ArgumentParser(description="教务管理教学样板（虚构数据）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, help="默认保存在 ~/.heliu/campus-academic.sqlite3")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.database = (args.db or Path.home() / ".heliu" / "campus-academic.sqlite3").expanduser().resolve()
        initialize(server.database)
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
