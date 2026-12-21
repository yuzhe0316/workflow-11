"""使用临时数据库和独立 HTTP 服务做验收。只在标准输出写一份 JSON 结果。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import queue
import re
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier, Thread
import unittest
from urllib.parse import quote


SERVER = Path(__file__).resolve().with_name("server.py")


@contextmanager
def serve(folder):
    command = [sys.executable, "-I", "-B", "-X", "utf8", str(SERVER), "--port", "0", "--db", str(folder / "test.sqlite3")]
    with subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        try:
            first_line = queue.Queue()
            Thread(target=lambda: first_line.put(child.stdout.readline()), daemon=True).start()
            url = first_line.get(timeout=10).strip()
            match = re.fullmatch(rb"http://127\.0\.0\.1:([0-9]+)", url)
            if not match:
                raise RuntimeError("后端未返回本机访问地址")
            yield int(match[1])
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()


def request(port, path="/api/dashboard", data=None, role=None, **headers):
    body = None
    if data is not None:
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        headers.setdefault("Content-Type", "application/json")
    if role:
        headers["X-Academic-Role"] = role
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET" if body is None else "POST", path, body, headers)
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def item(view, course):
    return next(row for row in view["courses"] if row["id"] == course)


def enrollment(view, course):
    return next(row for row in view["enrollments"] if row["course_id"] == course and row["student_id"] == "S001")


def grading(row):
    return f"/api/enrollments/{row['id']}/"


class AcademicChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.server = self.enterContext(ExitStack())
        self.port = self.server.enter_context(serve(self.folder))

    def read(self, role="student", path="/api/dashboard"):
        status, result = request(self.port, path, role=role)
        self.assertEqual(status, 200)
        return result

    def write(self, path, role="student", data=None, expected=200, **headers):
        status, result = request(self.port, path, {} if data is None else data, role, **headers)
        self.assertEqual(status, expected, result)
        if status != 200:
            self.assertRegex(result["error"], "[一-龥]")
        return result

    def test_seed_and_timetable(self):
        data = self.read()
        self.assertEqual(len(data["courses"]), 12)
        self.assertEqual(data["student"]["id"], "S001")
        self.assertEqual(data["teacher"]["id"], "T001")
        self.assertEqual({r["student_id"] for r in data["enrollments"]}, {"S001"})
        self.assertEqual(enrollment(data, "MA102")["score"], 92)
        self.assertIsNone(enrollment(data, "CS201")["score"])
        timetable = self.read(path="/api/timetable")["courses"]
        self.assertEqual([c["id"] for c in timetable], ["CS101", "MA102", "EN103", "CS201"])
        self.assertEqual((timetable[0]["start"], timetable[0]["end"]), ("08:00", "09:40"))
        teaching = self.read("teacher", "/api/timetable")["courses"]
        self.assertEqual([c["id"] for c in teaching], ["CS101", "CS201", "CS301"])
        for c in data["courses"]:
            self.assertTrue(0 < c["enrolled"] <= c["capacity"])
            self.assertEqual(c["end_period"], c["period"] + 1)

    def test_search(self):
        for keyword, expected in (("cs301", {"CS301"}), ("数据库", {"CS201"}), ("沈清禾", {"CS101", "CS201", "CS301"}),
                                  ("未知科目", set()), ("' OR 1=1 --", set())):
            found = self.read(path="/api/courses?q=" + quote(keyword))["courses"]
            self.assertEqual({course["id"] for course in found}, expected)

    def test_origin_and_roles(self):
        before = self.read()
        path = "/api/courses/CS301/enroll"
        for role in (None, "teacher", "unknown"):
            self.write(path, role, expected=403)
        self.write(path, Origin="http://other.invalid", expected=403)
        self.write(path, data={"student_id": "S002"}, expected=400)
        self.write(path, data=b"broken", expected=400)
        self.write(path, data=b"x"*9000, expected=413)
        self.assertEqual(request(self.port, Host="host.invalid")[0], 403)
        self.assertEqual(request(self.port, role="superadmin")[0], 403)
        for url in ("/backend/server.py", "/../checks.py", "/test.sqlite3", "/api/missing"):
            self.assertEqual(request(self.port, url)[0], 404)
        self.assertEqual(before, self.read())

    def test_enroll_drop(self):
        count = item(self.read(), "CS301")["enrolled"]
        added = self.write("/api/courses/CS301/enroll", Origin=f"http://127.0.0.1:{self.port}")
        self.assertEqual(added, enrollment(self.read(), "CS301"))
        self.assertEqual(item(self.read(), "CS301")["enrolled"], count + 1)
        self.write("/api/courses/CS301/enroll", expected=409)
        self.write("/api/courses/CS301/drop", "teacher", expected=403)
        self.assertEqual(added, self.write("/api/courses/CS301/drop"))
        self.write("/api/courses/CS301/drop", expected=409)
        self.assertEqual(item(self.read(), "CS301")["enrolled"], count)
        self.assertNotEqual(added["id"], self.write("/api/courses/CS301/enroll")["id"])
        self.write(grading(added) + "grade", "teacher", {"score": 70}, 403)
        logs = [row["action"] for row in self.read()["audit"] if row["course_id"] == "CS301"]
        self.assertEqual(logs, ["选课", "退课", "选课"])

    def test_full_course(self):
        before = self.read()
        course = item(before, "AR202")
        self.assertEqual(course["enrolled"], course["capacity"])
        self.assertIn("满", self.write("/api/courses/AR202/enroll", expected=409)["error"])
        self.assertEqual(before, self.read())

    def test_schedule_conflict(self):
        self.assertEqual(item(self.read(), "PH201")["conflict"], "CS101")
        self.assertIn("冲突", self.write("/api/courses/PH201/enroll", expected=409)["error"])
        self.write("/api/courses/CS101/drop")
        self.assertEqual(item(self.read(), "PH201")["conflict"], "")
        self.write("/api/courses/PH201/enroll")
        self.assertEqual(item(self.read(), "CS101")["conflict"], "PH201")

    def race(self, paths, role):
        barrier = Barrier(2, timeout=8)

        def send(path):
            barrier.wait()
            return request(self.port, path, {}, role)[0]

        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertCountEqual(workers.map(send, paths), (200, 409))

    def test_concurrent_selection(self):
        before = self.read()
        self.race(["/api/courses/CS301/enroll"] * 2, "student")
        self.race(["/api/courses/EC206/enroll", "/api/courses/DS210/enroll"], "student")
        after = self.read()
        self.assertEqual(len(after["enrollments"]), len(before["enrollments"]) + 2)
        self.assertEqual(len(after["audit"]), len(before["audit"]) + 2)
        self.assertEqual(sum(item(after, c)["selected"] for c in ("EC206", "DS210")), 1)

    def test_grading_authorization(self):
        student, teacher = self.read(), self.read("teacher")
        self.assertGreater(len({r["student_id"] for r in teacher["enrollments"]}), 1)
        self.assertEqual({r["course_id"] for r in teacher["enrollments"]}, {"CS101", "CS201", "CS301"})
        path = grading(enrollment(student, "CS101"))
        self.write(path + "grade", "student", {"score": 88}, 403)
        self.write(path + "publish", "student", expected=403)
        other = grading(enrollment(student, "MA102"))
        self.write(other + "grade", "teacher", {"score": 88}, 403)
        self.write(other + "publish", "teacher", expected=403)
        self.write(path + "publish", "teacher", expected=409)
        for score in (False, -1, 101, "90", None, 0.5):
            self.write(path + "grade", "teacher", {"score": score}, 400)
        self.write(path + "grade", "teacher", {"score": 90, "published": True}, 400)
        self.assertEqual(teacher, self.read("teacher"))

    def test_private_draft(self):
        path = grading(enrollment(self.read(), "CS101"))
        self.assertEqual(enrollment(self.read("teacher"), "CS201")["score"], 87)
        for score in (0, 100):
            self.write(path + "grade", "teacher", {"score": score})
            self.assertEqual(enrollment(self.read("teacher"), "CS101")["score"], score)
            hidden = enrollment(self.read(), "CS101")
            self.assertIsNone(hidden["score"])
            self.assertFalse(hidden["published"])
        self.assertFalse(any(r["action"] == "录入成绩" for r in self.read()["audit"]))
        self.write("/api/courses/CS101/drop", expected=409)

    def test_publish_once(self):
        path = grading(self.write("/api/courses/CS301/enroll"))
        self.write(path + "grade", "teacher", {"score": 0})
        self.assertIsNone(enrollment(self.read(), "CS301")["score"])
        self.race([path + "publish"] * 2, "teacher")
        published = enrollment(self.read(), "CS301")
        self.assertTrue(published["published"])
        self.assertEqual(published["score"], 0)
        self.write(path + "grade", "teacher", {"score": 90}, 409)
        self.write("/api/courses/CS301/drop", expected=409)
        self.assertEqual(enrollment(self.read(), "CS301"), published)
        logs = [row for row in self.read()["audit"] if row["course_id"] == "CS301"]
        self.assertEqual([row["action"] for row in logs], ["发布成绩", "选课"])

    def test_audit_rollback(self):
        before, teacher = self.read(), self.read("teacher")
        with closing(sqlite3.connect(self.folder / "test.sqlite3")) as db, db:
            db.execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON audit
                          BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
        self.write("/api/courses/CS301/enroll", expected=503)
        self.write("/api/courses/CS101/drop", expected=503)
        self.write(grading(enrollment(before, "CS101")) + "grade", "teacher", {"score": 82}, 503)
        self.write(grading(enrollment(before, "CS201")) + "publish", "teacher", expected=503)
        self.assertEqual(before, self.read())
        self.assertEqual(teacher, self.read("teacher"))

    def test_restart(self):
        path = grading(self.write("/api/courses/CS301/enroll"))
        self.write(path + "grade", "teacher", {"score": 93})
        self.write(path + "publish", "teacher")
        student, teacher = self.read(), self.read("teacher")
        self.server.close()
        with serve(self.folder) as port:
            self.assertEqual(request(port), (200, student))
            self.assertEqual(request(port, role="teacher"), (200, teacher))
            self.assertEqual(request(port, path + "publish", {}, "teacher")[0], 409)


class Results(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.checks = []

    def addSuccess(self, test):
        self.checks.append(test._testMethodName)
        super().addSuccess(test)


if __name__ == "__main__":
    tests = unittest.defaultTestLoader.loadTestsFromTestCase(AcademicChecks)
    details = io.StringIO()
    result = unittest.TextTestRunner(stream=details, verbosity=0, resultclass=Results).run(tests)
    passed = result.wasSuccessful() and len(result.checks) == result.testsRun and result.testsRun >= 12
    if not passed:
        print(details.getvalue(), file=sys.stderr)
    print(json.dumps({"passed": passed, "tests": result.testsRun, "checks": result.checks}))
    sys.exit(0 if passed else 1)
