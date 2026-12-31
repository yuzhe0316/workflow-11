"""使用临时数据库和独立 HTTP 服务做验收。只在标准输出写一份 JSON 结果。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
import csv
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
ACCOUNTS = {
    "teacher": "teach-01",
    "teacher2": "teach-02",
    "finance": "audit-01",
    "director": "lead-01",
}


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


def raw_request(port, path="/api/dashboard", data=None, role=None, *, response_headers=None, **headers):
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
        return response.status, response.read()
    finally:
        conn.close()


def request(port, path="/api/dashboard", data=None, role=None, *, response_headers=None, **headers):
    status, payload = raw_request(port, path, data, role, response_headers=response_headers, **headers)
    return status, json.loads(payload)


def balance(data, department="engineering"):
    budget = next(row["budget"] for row in data["departments"] if row["id"] == department)
    return budget - sum(row["amount"] for row in data["claims"]
                        if row["department"] == department and row["status"] == "approved")


def decision(claim):
    return f"/api/claims/{claim['id']}/decision"


def final_decision(claim):
    return f"/api/claims/{claim['id']}/final-decision"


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
        self.blocked(403, "/api/claims", FORM, "director")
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
        self.assertEqual(set(own), {"claims", "audit", "departments", "categories", "totals", "policy", "adjustments"})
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
        for username, password in (("teacher", "wrong"), ("finance", "teach-01"), ("director", "audit-01"),
                                   ("unknown", ""), ([], None)):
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
                           ("title", "X" * 101), ("status", "approved"), ("invoice_no", "bad!#")):
            self.blocked(400, "/api/claims", {**FORM, key: value}, "teacher")
        self.blocked(400, "/api/claims", b"{", "teacher")
        self.blocked(413, "/api/claims", b"x" * 9000, "teacher")
        self.blocked(415, "/api/claims", FORM, "teacher", **{"Content-Type": "text/plain"})
        self.blocked(404, "/api/claims/99999/decision", APPROVE, "finance")
        self.assertEqual(before, self.dashboard())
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

    def race(self, claims, endpoint=decision, role="finance"):
        barrier = Barrier(len(claims), timeout=5)

        def approve(claim):
            barrier.wait()
            return request(self.port, endpoint(claim), APPROVE, role)[0]

        with ThreadPoolExecutor(max_workers=len(claims)) as pool:
            self.assertCountEqual(pool.map(approve, claims), [200, 409])

    def test_budget_race(self):
        available = balance(self.dashboard())
        self.blocked(409, "/api/claims", {**FORM, "amount": available + 1}, "teacher")
        # 两个大额全额单先经财务初审进入待终审，再并发由主管终审争用同一笔可用额度。
        c1 = self.submit(amount=available)
        c2 = self.submit(amount=available, title="设备维护")
        self.assertEqual(request(self.port, decision(c1), APPROVE, "finance")[0], 200)
        self.assertEqual(request(self.port, decision(c2), APPROVE, "finance")[0], 200)
        self.race([c1, c2], endpoint=final_decision, role="director")
        self.assertEqual(balance(self.dashboard()), 0)
        self.blocked(409, "/api/claims", {**FORM, "amount": 1}, "teacher")

    def test_double_approval_race(self):
        claim = self.submit()
        self.race([claim, claim])
        data = self.dashboard()
        self.assertEqual(sum(row["claim_id"] == claim["id"] for row in data["audit"]), 2)

    def test_withdraw_and_resubmit(self):
        before = self.dashboard()
        claim = self.submit(title="实验教材初版", amount=50_000, invoice_no="FP-2026-8101", notes="初版说明")
        self.blocked(403, f"/api/claims/{claim['id']}/withdraw", {}, "teacher2")
        self.blocked(403, f"/api/claims/{claim['id']}/withdraw", {}, "finance")
        self.blocked(403, f"/api/claims/{claim['id']}/withdraw", {}, "director")
        status, withdrawn = request(self.port, f"/api/claims/{claim['id']}/withdraw",
                                    {"reason": "金额核对有误"}, "teacher")
        self.assertEqual(status, 200)
        self.assertEqual(withdrawn["status"], "withdrawn")
        self.blocked(409, f"/api/claims/{claim['id']}/withdraw", {}, "teacher")
        self.blocked(409, decision(claim), APPROVE, "finance")
        resubmit_body = dict(department="engineering", category="教学材料", title="实验教材修订版",
                             amount=62_000, invoice_no="FP-2026-8101", notes="核对后重提")
        self.blocked(403, f"/api/claims/{claim['id']}/resubmit", resubmit_body, "teacher2")
        status, rev2 = request(self.port, f"/api/claims/{claim['id']}/resubmit", resubmit_body, "teacher")
        self.assertEqual(status, 200)
        self.assertEqual(rev2["id"], claim["id"])
        self.assertEqual(rev2["status"], "pending")
        self.assertEqual(rev2["revision"], 2)
        self.assertEqual(request(self.port, decision(rev2),
                                 {"decision": "rejected", "reason": "需补充课程号"}, "finance")[0], 200)
        status, rev3 = request(self.port, f"/api/claims/{claim['id']}/resubmit",
                               {**resubmit_body, "title": "实验教材最终版"}, "teacher")
        self.assertEqual(status, 200)
        self.assertEqual(rev3["revision"], 3)
        self.assertEqual(request(self.port, decision(rev3), APPROVE, "finance")[0], 200)
        after = self.dashboard()
        self.assertEqual(balance(after), balance(before) - 62_000)
        actions = [a["action"] for a in after["audit"] if a["claim_id"] == claim["id"]]
        self.assertCountEqual(actions, ["提交申请", "撤回申请", "修改重提", "驳回申请", "修改重提", "审核通过"])

    def test_invoice_duplicate_guard(self):
        first = self.submit(invoice_no="fp-2026-9901", amount=15_000)
        self.assertEqual(first["invoice_no"], "FP-2026-9901")
        self.blocked(409, "/api/claims", {**FORM, "invoice_no": "FP-2026-9901"}, "teacher")
        self.blocked(409, "/api/claims", {**FORM, "applicant": "唐文嘉", "invoice_no": "fp-2026-9901"}, "teacher2")
        barrier = Barrier(2, timeout=5)
        def submit_same(role, applicant):
            barrier.wait()
            return request(self.port, "/api/claims",
                           {**FORM, "applicant": applicant, "invoice_no": "FP-2026-9902"}, role)[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(submit_same, "teacher", "沈予安")
            f2 = pool.submit(submit_same, "teacher2", "唐文嘉")
            self.assertCountEqual([f1.result(), f2.result()], [201, 409])
        self.assertEqual(request(self.port, f"/api/claims/{first['id']}/withdraw", {}, "teacher")[0], 200)
        reused = self.submit(invoice_no="FP-2026-9901", amount=18_000)
        self.assertEqual(request(self.port, decision(reused), APPROVE, "finance")[0], 200)
        self.blocked(409, "/api/claims", {**FORM, "invoice_no": "FP-2026-9901"}, "teacher")

    def test_batch_decision_atomic(self):
        before = self.dashboard()
        c1 = self.submit(title="批量常规项一", amount=25_000)
        c2 = self.submit(title="批量大额项二", amount=1_200_000)
        self.blocked(403, "/api/claims/batch-decision",
                     {"ids": [c1["id"], c2["id"]], "decision": "approved"}, "teacher")
        self.blocked(403, "/api/claims/batch-decision",
                     {"ids": [c1["id"], c2["id"]], "decision": "approved"}, "director")
        status, res = request(self.port, "/api/claims/batch-decision",
                              {"ids": [c1["id"], c2["id"]], "decision": "approved", "reason": ""}, "finance")
        self.assertEqual(status, 200)
        self.assertEqual(res["approved_count"], 1)
        self.assertEqual(res["escalated_count"], 1)
        # 常规单立即扣减预算，大额单进入 review_l2 暂不扣预算。
        self.assertEqual(balance(self.dashboard()), balance(before) - 25_000)
        # 核减预算使剩余不足两笔常规单合计，验证整批原子回滚。
        left = balance(self.dashboard())
        self.assertEqual(request(self.port, "/api/budgets/adjust",
                                 {"department": "engineering", "delta": -(left - 800_000), "reason": "压测预留"}, "director")[0], 200)
        b1 = self.submit(title="常规超额批一", amount=500_000)
        b2 = self.submit(title="常规超额批二", amount=400_000)
        self.blocked(409, "/api/claims/batch-decision",
                     {"ids": [b1["id"], b2["id"]], "decision": "approved"}, "finance")
        after_fail = self.dashboard()
        self.assertEqual(balance(after_fail), 800_000)
        for cid in (b1["id"], b2["id"]):
            self.assertEqual(next(c for c in after_fail["claims"] if c["id"] == cid)["status"], "pending")
        self.blocked(400, "/api/claims/batch-decision",
                     {"ids": [b1["id"], b2["id"]], "decision": "rejected", "reason": "  "}, "finance")
        status, rej = request(self.port, "/api/claims/batch-decision",
                              {"ids": [b1["id"], b2["id"]], "decision": "rejected", "reason": "拆单重报"}, "finance")
        self.assertEqual(status, 200)
        self.assertEqual(rej["count"], 2)

    def test_withdraw_vs_approve_race(self):
        before = self.dashboard()
        claim = self.submit(amount=44_000)
        barrier = Barrier(2, timeout=5)
        def do_withdraw():
            barrier.wait()
            return request(self.port, f"/api/claims/{claim['id']}/withdraw", {}, "teacher")[0]
        def do_approve():
            barrier.wait()
            return request(self.port, decision(claim), APPROVE, "finance")[0]
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(do_withdraw)
            f2 = pool.submit(do_approve)
            self.assertCountEqual([f1.result(), f2.result()], [200, 409])
        after = self.dashboard()
        row = next(c for c in after["claims"] if c["id"] == claim["id"])
        self.assertIn(row["status"], ("approved", "withdrawn"))
        expected_left = balance(before) - (44_000 if row["status"] == "approved" else 0)
        self.assertEqual(balance(after), expected_left)

    def test_csv_export_isolation(self):
        self.blocked(401, "/api/export/claims.csv")
        danger = self.submit(title="=CMD|'/C calc'!A0", notes="+SUM(A1:A2)", invoice_no="FP-2026-7701", amount=12_300)
        status, raw_t = raw_request(self.port, "/api/export/claims.csv", role="teacher")
        self.assertEqual(status, 200)
        self.assertTrue(raw_t.startswith(b"\xef\xbb\xbf"))
        rows_t = list(csv.reader(io.StringIO(raw_t.decode("utf-8-sig"))))
        self.assertEqual(rows_t[0][0], "报销单号")
        self.assertTrue(all(r[3] == "沈予安" for r in rows_t[1:]))
        hit = next(r for r in rows_t[1:] if r[0] == f"BX{danger['id']:06d}")
        self.assertEqual(hit[5], "'=CMD|'/C calc'!A0")
        self.assertEqual(hit[11], "'+SUM(A1:A2)")
        status, raw_f = raw_request(self.port, "/api/export/claims.csv?department=engineering&status=approved", role="finance")
        self.assertEqual(status, 200)
        rows_f = list(csv.reader(io.StringIO(raw_f.decode("utf-8-sig"))))
        self.assertGreater(len(rows_f), len(rows_t))
        self.assertTrue(all(r[2] == "工学院" and r[9] == "已通过" for r in rows_f[1:]))

    def test_director_role_separation(self):
        claim = self.submit(amount=1_200_000)
        self.blocked(403, "/api/claims", FORM, "director")
        self.blocked(403, decision(claim), APPROVE, "director")
        self.blocked(409, final_decision(claim), APPROVE, "director")
        self.blocked(403, final_decision(claim), APPROVE, "finance")
        self.blocked(403, final_decision(claim), APPROVE, "teacher")
        self.blocked(403, "/api/budgets/adjust",
                     {"department": "education", "delta": 100_000, "reason": "越权调剂"}, "finance")
        self.blocked(403, "/api/budgets/adjust",
                     {"department": "education", "delta": 100_000, "reason": "越权调剂"}, "teacher")

    def test_two_tier_large_claim(self):
        before = self.dashboard()
        big = self.submit(title="科研平台核心设备维保", amount=1_500_000, invoice_no="FP-2026-9501")
        # 财务初审通过后进入待终审（review_l2），尚不扣减预算。
        status, l1 = request(self.port, decision(big), APPROVE, "finance")
        self.assertEqual(status, 200)
        self.assertEqual(l1["status"], "review_l2")
        self.assertEqual(balance(self.dashboard()), balance(before))
        self.blocked(409, decision(big), APPROVE, "finance")
        self.blocked(403, final_decision(big), APPROVE, "finance")
        self.blocked(409, f"/api/claims/{big['id']}/withdraw", {}, "teacher")
        # 并发主管终审只能成功一次。
        self.race([big, big], endpoint=final_decision, role="director")
        after = self.dashboard()
        self.assertEqual(balance(after), balance(before) - 1_500_000)
        actions = [a["action"] for a in after["audit"] if a["claim_id"] == big["id"]]
        self.assertCountEqual(actions, ["提交申请", "初审通过待终审", "主管终审通过"])
        # 第二笔大额单经初审后被主管终审驳回，须填写原因且释放发票号。
        big2 = self.submit(title="跨校联合实验室改造", amount=1_100_000, invoice_no="FP-2026-9502")
        self.assertEqual(request(self.port, decision(big2), APPROVE, "finance")[0], 200)
        self.blocked(400, final_decision(big2), {"decision": "rejected", "reason": " "}, "director")
        status, rej = request(self.port, final_decision(big2),
                              {"decision": "rejected", "reason": "缺少政府采购比价单"}, "director")
        self.assertEqual(status, 200)
        self.assertEqual(rej["status"], "rejected")
        self.assertEqual(balance(self.dashboard()), balance(before) - 1_500_000)
        # 发票号已释放，可被重新使用。
        self.submit(title="重报改造项目", amount=100_000, invoice_no="FP-2026-9502")

    def test_budget_adjustment_and_floor(self):
        before = self.dashboard("director")
        edu = next(d for d in before["departments"] if d["id"] == "education")
        spent = sum(c["amount"] for c in before["claims"]
                    if c["department"] == "education" and c["status"] == "approved")
        status, inc = request(self.port, "/api/budgets/adjust",
                              {"department": "education", "delta": 5_000_000, "reason": "新增师范实践基地专项"}, "director")
        self.assertEqual(status, 200)
        self.assertEqual(inc["department"]["budget"], edu["budget"] + 5_000_000)
        # 尝试调减到低于已批支出总额，必须被 409 底线拦截且不落库。
        too_much = -(inc["department"]["budget"] - spent + 1)
        self.blocked(409, "/api/budgets/adjust",
                     {"department": "education", "delta": too_much, "reason": "超底线核减"}, "director")
        status, dec = request(self.port, "/api/budgets/adjust",
                              {"department": "education", "delta": -2_000_000, "reason": "阶段性结余回收"}, "director")
        self.assertEqual(status, 200)
        self.assertEqual(dec["department"]["budget"], edu["budget"] + 3_000_000)
        after = self.dashboard("director")
        self.assertEqual(len(after["adjustments"]), 2)
        self.server.close()
        with serve(self.folder) as port:
            reopened = request(port, role="director")[1]
            self.assertEqual(reopened["adjustments"], after["adjustments"])
            self.assertEqual(next(d["budget"] for d in reopened["departments"] if d["id"] == "education"),
                             edu["budget"] + 3_000_000)

    def test_reconciliation_summary_export(self):
        self.blocked(401, "/api/export/summary.csv")
        self.assertEqual(request(self.port, "/api/budgets/adjust",
                                 {"department": "arts", "delta": 1_000_000, "reason": "人文学科专项追加"}, "director")[0], 200)
        data = self.dashboard("director")
        status, raw = raw_request(self.port, "/api/export/summary.csv", role="director")
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertEqual(len(rows), 8)  # 表头 + 6学院 + 全校合计
        self.assertEqual(rows[-1][0], "全校合计")
        total_budget_cents = sum(d["budget"] for d in data["departments"])
        total_spent_cents = sum(c["amount"] for c in data["claims"] if c["status"] == "approved")
        self.assertEqual(rows[-1][1], f"{total_budget_cents / 100:.2f}")
        self.assertEqual(rows[-1][8], f"{total_spent_cents / 100:.2f}")
        self.assertEqual(rows[-1][9], f"{(total_budget_cents - total_spent_cents) / 100:.2f}")

    def test_reopen_database(self):
        claim = self.submit(invoice_no="FP-2026-8899", notes="重启复验备注")
        self.assertEqual(request(self.port, decision(claim), APPROVE, "finance")[0], 200)
        self.assertEqual(request(self.port, "/api/budgets/adjust",
                                 {"department": "science", "delta": 500_000, "reason": "重启复验调剂"}, "director")[0], 200)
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
