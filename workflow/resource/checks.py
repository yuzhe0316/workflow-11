"""Run the installed server in an isolated database and exercise its public HTTP contract."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import io
import json
from pathlib import Path
from queue import Queue
import sqlite3
import subprocess
import sys
import tempfile
from threading import Barrier, Thread
import unittest
from urllib.parse import urlsplit

DOMAIN = "reservation"
API_ONLY = False
SERVER = Path(__file__).with_name("server.py")


@contextmanager
def running(db):
    with subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(SERVER),
                           "--db", str(db), "--port", "0"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        try:
            line = Queue()
            Thread(target=lambda: line.put(process.stdout.readline()), daemon=True).start()
            url = urlsplit(line.get(timeout=8).decode().strip())
            if url.hostname != "127.0.0.1" or not url.port:
                raise RuntimeError("服务未启动")
            yield url.port
        finally:
            if process.poll() is None:
                process.terminate()


def request(port, path="/api/dashboard", body=None, user="alice", **headers):
    with closing(HTTPConnection("127.0.0.1", port, timeout=8)) as conn:
        if user:
            headers["X-User"] = user
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
        conn.request("GET" if body is None else "POST", path,
                     None if body is None else json.dumps(body).encode(), headers)
        response = conn.getresponse()
        raw = response.read()
        return response.status, json.loads(raw) if response.getheader("Content-Type").startswith("application/json") else raw


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.db = Path(cls.tmp.name) / "test.sqlite3"
        cls.port = cls.enterClassContext(running(cls.db))

    def setUp(self):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("DELETE FROM audit")
            conn.execute("DELETE FROM bookings")
        res = self.dashboard()["resources"][0]
        self.body = dict(resource_id=res["id"], slot=res["slots"][0]["id"])

    def dashboard(self, user="alice"):
        status, body = request(self.port, user=user)
        self.assertEqual(status, 200)
        return body

    def post(self, expected, data=None, user="alice", cancel=None):
        path = "/api/bookings" if cancel is None else f"/api/bookings/{cancel}/cancel"
        code, res = request(self.port, path, self.body if data is None else data, user)
        self.assertEqual(code, expected, res)
        return res

    def test_catalog(self):
        data = self.dashboard()
        self.assertEqual(data["domain"], DOMAIN)
        self.assertEqual(data["user"], "alice")
        self.assertEqual(set(data["users"]), {"alice", "bob"})
        self.assertEqual(data["bookings"], [])
        self.assertGreaterEqual(len(data["resources"]), 2)
        for row in data["resources"]:
            self.assertTrue(row["name"] and row["category"] and row["detail"])
            self.assertEqual(len(row["slots"]), 56 if DOMAIN == "reservation" else 1)
            self.assertTrue(all(s["available"] for s in row["slots"]))

    def test_origin_and_paths(self):
        self.assertEqual(request(self.port, Origin="https://foreign.invalid")[0], 403)
        self.assertEqual(request(self.port, user=None)[0], 403)
        self.assertEqual(request(self.port, "/../backend/server.py")[0], 404)
        self.assertEqual(request(self.port, "/backend/checks.py")[0], 404)
        if API_ONLY:
            self.assertEqual(request(self.port, "/")[0], 404)
            self.assertEqual(request(self.port, "/app.js")[0], 404)
        self.assertEqual(request(self.port, "/api/bookings", self.body, **{"Content-Type": "text/plain"})[0], 415)
        self.assertFalse(self.dashboard()["bookings"])

    def test_validation(self):
        self.post(403, user="carol")
        self.post(400, dict(self.body, owner="bob"))
        self.post(400, dict(self.body, resource_id=True))
        self.post(400, dict(self.body, slot="unlisted"))
        self.post(404, dict(self.body, resource_id=999))
        self.assertFalse(self.dashboard()["bookings"])

    def test_create(self):
        row = self.post(201)
        self.assertEqual(row["owner"], "alice")
        self.assertEqual(row["status"], "active")
        self.assertEqual(self.dashboard()["bookings"], [row])
        self.assertFalse(self.dashboard("bob")["resources"][0]["slots"][0]["available"])

    def test_duplicate(self):
        row = self.post(201)
        self.post(409)
        self.post(409, user="bob")
        self.assertEqual(self.dashboard()["bookings"], [row])

    def test_rule(self):
        self.post(201)
        data = self.dashboard("bob")
        if DOMAIN == "reservation":
            other = data["resources"][0]["slots"][1]["id"]
            self.post(201, dict(self.body, slot=other), user="bob")
            self.assertEqual(len([s for s in self.dashboard()["resources"][0]["slots"] if not s["available"]]), 2)
        else:
            self.assertEqual(self.body["slot"], "only")
            self.post(400, dict(self.body, slot="extra"))
            self.post(201, dict(self.body, resource_id=2), user="bob")
            self.assertEqual(len(self.dashboard("bob")["bookings"]), 1)

    def test_parallel(self):
        wait = Barrier(2, timeout=6)

        def submit(user):
            wait.wait()
            return request(self.port, "/api/bookings", self.body, user)[0]

        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertEqual(sorted(workers.map(submit, ["alice", "bob"])), [201, 409])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit").fetchone()[0], 1)

    def test_owner(self):
        row = self.post(201)
        self.assertFalse(self.dashboard("bob")["bookings"])
        self.post(403, {}, user="bob", cancel=row["id"])
        self.assertEqual(self.dashboard()["bookings"], [row])

    def test_cancel(self):
        key = self.post(201)["id"]
        self.post(400, {"owner": "alice"}, cancel=key)
        self.assertEqual(self.post(200, {}, cancel=key)["status"], "cancelled")
        self.post(409, {}, cancel=key)
        self.assertTrue(self.dashboard()["resources"][0]["slots"][0]["available"])
        self.post(201, user="bob")
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT actor,action FROM audit ORDER BY id").fetchall(),
                             [("alice", "book"), ("alice", "cancel"), ("bob", "book")])

    def test_atomicity(self):
        row = self.post(201)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TRIGGER reject_audit BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT,'offline'); END")
            try:
                self.post(503, {}, cancel=row["id"])
                self.post(503, dict(self.body, resource_id=2))
                self.assertEqual(self.dashboard()["bookings"], [row])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM audit").fetchone()[0], 1)
            finally:
                db.execute("DROP TRIGGER reject_audit")

    def test_restart(self):
        path = Path(self.tmp.name) / "restart.sqlite3"
        with running(path) as port:
            code, row = request(port, "/api/bookings", self.body)
            self.assertEqual(code, 201)
        with running(path) as port:
            self.assertEqual(request(port)[1]["bookings"], [row])
            self.assertEqual(request(port, "/api/bookings", self.body, "bob")[0], 409)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
    names = [case.id().split(".")[-1] for case in suite]
    log = io.StringIO()
    result = unittest.TextTestRunner(stream=log, verbosity=0).run(suite)
    ok = result.wasSuccessful() and not result.skipped and result.testsRun == len(names) and len(names) >= 8
    if not ok:
        print(log.getvalue(), file=sys.stderr)
    print(json.dumps(dict(passed=ok, tests=result.testsRun, checks=names if ok else [])))
    sys.exit(0 if ok else 1)

