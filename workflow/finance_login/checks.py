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


SERVER = Path(__file__).resolve().with_name("server.py")
FORM = dict(department="engineering", applicant="沈予安", category="教学材料", title="讲义印制", amount=12345)
APPROVE = {"decision": "approved", "reason": ""}
ACCOUNTS = {"teacher": "teach-01", "teacher2": "teach-02", "finance": "audit-01"}


@contextmanager
def serve(folder):
    command = [sys.executable, "-B", str(SERVER), "--port", "0", "--db", str(folder / "test.sqlite3")]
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


def login(port, role, **headers):
    reply = {}
    result = request(port, "/api/login", {"username": role, "password": ACCOUNTS[role]},
                     response_headers=reply, **headers)
    if result != (200, {"role": role}):
        raise AssertionError("教学账号登录失败")
    cookie = reply["Set-Cookie"]
    if not re.fullmatch(r"heliu_finance=[0-9a-f]{64}", cookie.partition(";")[0]) or not all(
            field in cookie.split("; ") for field in ("HttpOnly", "SameSite=Strict", "Path=/api/")):
        raise AssertionError("没有收到限定作用域的教学会话")
    return cookie.partition(";")[0]


def request(port, path="/api/dashboard", data=None, role=None, *, response_headers=None, **headers):
    body = None
    if data is not None:
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        headers.setdefault("Content-Type", "application/json")
    if role:
        headers["Cookie"] = login(port, role)
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET" if body is None else "POST", path, body, headers)
        response = conn.getresponse()
        if response_headers is not None:
            response_headers.update(response.getheaders())
        return response.status, json.loads(response.read())
    finally:
        conn.close()


def balance(data, department="engineering"):
    budget = next(row["budget"] for row in data["departments"] if row["id"] == department)
    return budget - sum(row["amount"] for row in data["claims"]
                        if row["department"] == department and row["status"] == "approved")


def decision(claim):
    return f"/api/claims/{claim['id']}/decision"


class FinanceChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.server = self.enterContext(ExitStack())
        self.port = self.server.enter_context(serve(self.folder))

    def dashboard(self, role="finance"):
        status, data = request(self.port, role=role)
        self.assertEqual(status, 200)
        return data

    def submit(self, **fields):
        status, claim = request(self.port, "/api/claims", {**FORM, **fields}, "teacher")
        self.assertEqual(status, 201)
        self.assertEqual(claim["status"], "pending")
        return claim

    def blocked(self, code, path, data=None, role=None, **headers):
        status, result = request(self.port, path, data, role, **headers)
        self.assertEqual(status, code)
        self.assertRegex(result["error"], "[一-龥]")

    def test_seed(self):
        data = self.dashboard()
        self.assertEqual(len(data["departments"]), 6)
        self.assertGreaterEqual(len(set(data["categories"])), 6)
        self.assertGreaterEqual(sum(r["status"] == "pending" for r in data["claims"]), 5)
        budget = sum(d["budget"] for d in data["departments"])
        months = [0] * 12
        for row in data["claims"]:
            self.assertIn(row["department"], [d["id"] for d in data["departments"]])
            self.assertIn(row["category"], data["categories"])
            self.assertIs(type(row["amount"]), int)
            self.assertGreater(row["amount"], 0)
            self.assertRegex(row["date"], r"^2026-(0[1-9]|1[0-2])-\d\d$")
            if row["status"] == "approved":
                months[int(row["date"][5:7]) - 1] += row["amount"]
        self.assertTrue(all(months))
        self.assertGreater(len(set(months)), 5)
        self.assertTrue(65 * budget <= 100 * sum(months) <= 75 * budget)

    def test_origin_role_and_file_boundary(self):
        before = self.dashboard()
        for path in ("/backend/server.py", "/../server.py", "/test.sqlite3", "/api/unknown"):
            self.blocked(404, path)
        self.blocked(401, "/api/claims", FORM)
        self.blocked(403, "/api/claims", FORM, "finance")
        self.blocked(403, "/api/claims", FORM, **{"X-Finance-Role": "unknown"})
        self.blocked(403, "/api/claims", FORM, "teacher", Origin="http://elsewhere.invalid")
        self.blocked(403, "/api/dashboard", role="teacher", Host="elsewhere.invalid")
        self.blocked(403, "/api/claims/1/decision", APPROVE, "teacher")
        self.assertEqual(before, self.dashboard())
        status, _ = request(self.port, "/api/claims", FORM, "teacher", Origin=f"http://127.0.0.1:{self.port}")
        self.assertEqual(status, 201)

    def test_teacher_scope(self):
        before = self.dashboard()
        self.blocked(401, "/api/dashboard")
        for role in ("unknown", "teacher, finance"):
            self.blocked(403, "/api/dashboard", **{"X-Finance-Role": role})
        self.blocked(403, "/api/dashboard", role="teacher", **{"x-finance-role": "finance"})
        self.blocked(403, "/api/claims", {**FORM, "applicant": "唐文嘉"}, "teacher")
        self.assertEqual(before, self.dashboard())
        claim = self.submit()
        self.assertEqual(request(self.port, decision(claim), APPROVE, "finance")[0], 200)
        full, own = self.dashboard(), self.dashboard("teacher")
        expected = [c for c in full["claims"] if c["applicant"] == FORM["applicant"]]
        ids = {c["id"] for c in expected}
        self.assertIn(claim["id"], ids)
        self.assertLess(len(ids), len(full["claims"]))
        self.assertEqual(own["claims"], expected)
        self.assertEqual(own["audit"], [a for a in full["audit"] if a["claim_id"] in ids])
        self.assertEqual(set(own), {"claims", "audit", "departments", "categories", "totals"})
        totals = {}
        for item in full["claims"]:
            key = item["department"], item["category"], item["date"][:7] + "-01", item["status"]
            row = totals.setdefault(key, dict(department=key[0], category=key[1], date=key[2],
                                              status=key[3], amount=0, count=0))
            row["amount"] += item["amount"]
            row["count"] += 1
        self.assertCountEqual(own["totals"], list(totals.values()))

    def test_login_and_logout(self):
        anon = (200, {"role": None})
        self.assertEqual(request(self.port, "/api/session"), anon)
        before = self.dashboard()
        for username, password in (("teacher", "wrong"), ("finance", "teach-01"), ("unknown", ""), ([], None)):
            reply = {}
            self.blocked(401, "/api/login", dict(username=username, password=password), response_headers=reply)
            self.assertNotIn("Set-Cookie", reply)
        self.blocked(403, "/api/login", dict(username="finance", password="audit-01"), Origin="http://elsewhere.invalid")
        self.blocked(401, "/api/claims/1/decision", APPROVE)
        self.blocked(401, "/api/dashboard", Cookie="heliu_finance=" + "a" * 64)
        self.blocked(403, "/api/dashboard", **{"X-Finance-Role": "finance"})
        cookie = login(self.port, "teacher")
        self.assertEqual(request(self.port, "/api/session", Cookie=cookie), (200, {"role": "teacher"}))
        self.blocked(403, "/api/claims/1/decision", APPROVE, Cookie=cookie, **{"X-Finance-Role": "finance"})
        self.blocked(403, "/api/dashboard", Cookie=cookie, **{"X-Finance-Role": "finance"})
        other = login(self.port, "teacher2")
        self.blocked(401, "/api/dashboard", Cookie=cookie + "; " + other)
        replacement = login(self.port, "finance", Cookie=cookie)
        self.assertNotEqual(replacement, cookie)
        self.blocked(401, "/api/dashboard", Cookie=cookie)
        self.assertEqual(request(self.port, Cookie=replacement), (200, before))
        reply = {}
        self.assertEqual(request(self.port, "/api/logout", {}, Cookie=replacement, response_headers=reply), anon)
        self.assertIn("Max-Age=0", reply["Set-Cookie"])
        self.assertEqual(request(self.port, "/api/session", Cookie=replacement), anon)
        self.blocked(401, "/api/dashboard", Cookie=replacement)
        self.blocked(401, "/api/claims/1/decision", APPROVE, Cookie=replacement)
        self.assertEqual(request(self.port, "/api/session", Cookie=other), (200, {"role": "teacher2"}))
        self.assertEqual(self.dashboard(), before)
        self.server.close()
        with serve(self.folder) as port:
            self.assertEqual(request(port, "/api/session", Cookie=other), anon)

    def test_two_teacher_isolation(self):
        form2 = {**FORM, "applicant": "唐文嘉", "title": "第二位教师教材印制"}
        before = self.dashboard()
        self.blocked(403, "/api/claims", FORM, "teacher2")
        self.blocked(403, "/api/claims", form2, "teacher")
        self.blocked(403, "/api/claims", form2, "teacher2", **{"x-finance-role": "teacher"})
        self.assertEqual(before, self.dashboard())
        first = self.submit()
        status, second = request(self.port, "/api/claims", form2, "teacher2")
        self.assertEqual(status, 201)
        self.assertEqual(second["status"], "pending")
        for row in (first, second):
            self.blocked(403, decision(row), APPROVE, "teacher2")
        self.assertEqual(request(self.port, decision(first), APPROVE, "finance")[0], 200)
        rejection = {"decision": "rejected", "reason": "请补充印制份数。"}
        self.assertEqual(request(self.port, decision(second), rejection, "finance")[0], 200)
        full, one, two = self.dashboard(), self.dashboard("teacher"), self.dashboard("teacher2")
        self.assertEqual(balance(full), balance(before) - first["amount"])
        self.assertEqual(one["totals"], two["totals"])
        for view, claim, action in ((one, first, "审核通过"), (two, second, "驳回申请")):
            visible = [row for row in full["claims"] if row["applicant"] == claim["applicant"]]
            self.assertEqual(view["claims"], visible)
            ids = {row["id"] for row in visible}
            self.assertIn(claim["id"], ids)
            self.assertEqual(view["audit"], [row for row in full["audit"] if row["claim_id"] in ids])
            self.assertCountEqual([a["action"] for a in view["audit"] if a["claim_id"] == claim["id"]],
                                  ["提交申请", action])
        rejected = next(c for c in two["claims"] if c["id"] == second["id"])
        self.assertEqual(rejected, {**second, "status": "rejected", "reason": rejection["reason"]})
        self.server.close()
        with serve(self.folder) as port:
            for role, expected in (("teacher", one), ("teacher2", two), ("finance", full)):
                self.assertEqual((200, expected), request(port, role=role))

    def test_validation_and_atomicity(self):
        before = self.dashboard()
        for amount in (True, 0, -1, 0.01, "100", None):
            self.blocked(400, "/api/claims", {**FORM, "amount": amount}, "teacher")
        for key, value in (("department", "missing"), ("category", "其他"), ("applicant", "  "),
                           ("title", "X" * 101), ("status", "approved")):
            self.blocked(400, "/api/claims", {**FORM, key: value}, "teacher")
        self.blocked(400, "/api/claims", b"{", "teacher")
        self.blocked(413, "/api/claims", b"x" * 9000, "teacher")
        self.blocked(415, "/api/claims", FORM, "teacher", **{"Content-Type": "text/plain"})
        self.blocked(404, "/api/claims/99999/decision", APPROVE, "finance")
        self.assertEqual(before, self.dashboard())
        # 仅在本例的临时库注入故障，验证写入审计失败时申请和审批都回滚。
        claim = self.submit()
        before = self.dashboard()
        with closing(sqlite3.connect(self.folder / "test.sqlite3")) as database, database:
            database.execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON audit
                                BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
        self.blocked(503, "/api/claims", FORM, "teacher")
        self.blocked(503, decision(claim), APPROVE, "finance")
        self.assertEqual(before, self.dashboard())

    def test_approve_and_audit(self):
        before = self.dashboard()
        claim = self.submit(amount=1)
        self.assertEqual(balance(self.dashboard()), balance(before))
        status, result = request(self.port, decision(claim), APPROVE, "finance")
        self.assertEqual(status, 200)
        self.assertEqual(result, {**claim, "status": "approved"})
        self.blocked(409, decision(claim), APPROVE, "finance")
        after = self.dashboard()
        self.assertEqual(balance(after), balance(before) - 1)
        logs = [a for a in after["audit"] if a["claim_id"] == claim["id"]]
        self.assertEqual(len(logs), 2)
        self.assertCountEqual([a["action"] for a in logs], ["提交申请", "审核通过"])
        self.assertTrue(all(a["time"] and a["actor"] for a in logs))

    def test_reject_and_reason(self):
        before = self.dashboard()
        claim = self.submit()
        for data in ({"decision": "rejected", "reason": " "}, {"decision": "pending"}, {"decision": "other"}):
            self.blocked(400, decision(claim), data, "finance")
        reason = "缺少明细\n请补充项目名称。"
        status, result = request(self.port, decision(claim), {"decision": "rejected", "reason": reason}, "finance")
        self.assertEqual(status, 200)
        self.assertEqual(result, {**claim, "status": "rejected", "reason": reason})
        self.blocked(409, decision(claim), APPROVE, "finance")
        self.assertEqual(balance(self.dashboard()), balance(before))

    def race(self, claims):
        barrier = Barrier(len(claims), timeout=5)

        def approve(claim):
            barrier.wait()
            return request(self.port, decision(claim), APPROVE, "finance")[0]

        with ThreadPoolExecutor(max_workers=len(claims)) as pool:
            self.assertCountEqual(pool.map(approve, claims), [200, 409])

    def test_budget_race(self):
        available = balance(self.dashboard())
        self.blocked(409, "/api/claims", {**FORM, "amount": available + 1}, "teacher")
        self.race([self.submit(amount=available), self.submit(amount=available, title="设备维护")])
        self.assertEqual(balance(self.dashboard()), 0)
        self.blocked(409, "/api/claims", {**FORM, "amount": 1}, "teacher")

    def test_double_approval_race(self):
        claim = self.submit()
        self.race([claim, claim])
        data = self.dashboard()
        self.assertEqual(sum(row["claim_id"] == claim["id"] for row in data["audit"]), 2)

    def test_reopen_database(self):
        claim = self.submit()
        self.assertEqual(request(self.port, decision(claim), APPROVE, "finance")[0], 200)
        before = self.dashboard()
        self.server.close()
        with serve(self.folder) as port:
            self.assertEqual((200, before), request(port, role="finance"))
            self.assertEqual(request(port, decision(claim), APPROVE, "finance")[0], 409)


if __name__ == "__main__":
    tests = unittest.defaultTestLoader.loadTestsFromTestCase(FinanceChecks)
    names = [test.id().split(".")[-1] for test in tests]
    count = tests.countTestCases()
    details = io.StringIO()
    result = unittest.TextTestRunner(stream=details, verbosity=0).run(tests)
    passed = result.wasSuccessful() and result.testsRun == count and count > 0 and not result.skipped
    if not passed:
        print(details.getvalue(), file=sys.stderr)
    print(json.dumps({"passed": passed, "tests": result.testsRun, "checks": names if passed else []}))
    sys.exit(0 if passed else 1)
