"""Exercise the packaged marketplace over HTTP in fresh, isolated SQLite databases."""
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


EXPECTED = {"domain": "exchange", "brand": "拾光", "api_only": False, "title": "校园闲置市集", "categories": ["数码", "图书"], "items": [["机械键盘", "数码", "白色青轴，附连接线。", 8500], ["中国建筑史", "图书", "有少量铅笔批注。", 1800]]}
SERVER = Path(__file__).with_name('server.py')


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


def request(port, path="/api/dashboard", data=None, user="alice", **headers):
    with closing(HTTPConnection("127.0.0.1", port, timeout=8)) as conn:
        if user:
            headers["X-User"] = user
        if data is not None:
            headers.setdefault("Content-Type", "application/json")
        conn.request("GET" if data is None else "POST", path,
                     None if data is None else json.dumps(data).encode(), headers)
        response = conn.getresponse()
        raw = response.read()
        if response.getheader("Content-Type", "").startswith("application/json"):
            return response.status, json.loads(raw)
        return response.status, raw


class Tests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = folder / "test.sqlite3"
        self.port = self.enterContext(running(self.db))
        self.original = self.dashboard()
        self.entry = dict(title="验收物品", category=EXPECTED["categories"][0],
                          description="仅当面交接", price_cents=2535)

    def dashboard(self, user="alice"):
        status, body = request(self.port, user=user)
        self.assertEqual(status, 200)
        return body

    def post(self, path, user, expected, data=None):
        status, result = request(self.port, "/api/" + path, {} if data is None else data, user)
        self.assertEqual(status, expected, result)
        return result

    def audit(self):
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute("SELECT actor,action,listing_id,order_id FROM audit ORDER BY id").fetchall()

    def test_catalog(self):
        config = {k: EXPECTED[k] for k in ("title", "brand", "categories")}
        listings = [dict(id=i, title=title, category=category, description=description,
                         price_cents=price, seller="alice", status="available")
                    for i, (title, category, description, price) in enumerate(EXPECTED["items"], 1)]
        self.assertEqual(self.original, dict(config=config, listings=listings, orders=[], audit_count=0))
        for user in ("bob", "chen"):
            self.assertEqual(self.dashboard(user), self.original)

    def test_publish(self):
        records = self.original["listings"].copy()
        audit = []
        for price in (1, 100_000_000):
            data = dict(self.entry, title="书" * 40, description="好" * 140, price_cents=price)
            key = len(records) + 1
            records.append(dict(data, id=key, seller="chen", status="available"))
            self.assertEqual(self.post("listings", "chen", 201, data), records[-1])
            self.assertEqual(self.dashboard("bob")["listings"], records)
            audit.append(("chen", "publish", key, None))
        self.assertEqual(self.audit(), audit)
        self.assertEqual(self.dashboard()["audit_count"], 2)

    def test_validation(self):
        for invalid in (dict(title=" "), dict(title="长" * 41), dict(title=False), dict(title="空\n行"),
                        dict(description=""), dict(description="长" * 141), dict(description=None),
                        dict(category=[]), dict(category=""), dict(status="sold"), dict(seller="bob"),
                        dict(price_cents=True), dict(price_cents=0), dict(price_cents=-1),
                        dict(price_cents=100_000_001), dict(price_cents=1.5), dict(price_cents="1")):
            self.post("listings", "alice", 400, dict(self.entry, **invalid))
        self.post("listings", "alice", 400, [])
        self.post("listings", "alice", 400, {})
        self.post("listings/1/buy", "bob", 400, dict(price_cents=1))
        self.post("listings/99999/buy", "bob", 404)
        self.post("orders/99999/cancel", "bob", 404)
        self.assertEqual(self.dashboard(), self.original)
        self.assertEqual(self.audit(), [])

    def test_origin_and_paths(self):
        self.assertEqual(request(self.port, Origin="https://foreign.invalid")[0], 403)
        self.assertEqual(request(self.port, Host="foreign.invalid")[0], 403)
        self.assertEqual(request(self.port, "/api/listings", self.entry, Origin="https://foreign.invalid")[0], 403)
        self.assertEqual(request(self.port, "/api/listings", self.entry, **{"Content-Type": "text/plain"})[0], 415)
        for path in ("/../backend/server.py", "/backend/checks.py", "/instance.txt", "/api/unknown"):
            self.assertEqual(request(self.port, path)[0], 404)
        for path in ("/", "/index.html", "/app.js", "/style.css"):
            code, data = request(self.port, path, user=None)
            self.assertEqual(code, 404 if EXPECTED["api_only"] else 200)
            if not EXPECTED["api_only"]:
                self.assertIsInstance(data, bytes)
                self.assertTrue(data.strip())
        self.assertEqual(self.dashboard(), self.original)

    def test_buy(self):
        order = self.post("listings/1/buy", "bob", 201)
        self.assertEqual(order, dict(id=1, listing_id=1, buyer="bob", seller="alice",
                                     price_cents=EXPECTED["items"][0][3], status="pending"))
        for user in ("bob", "chen"):
            self.post("listings/1/buy", user, 409)
        self.assertEqual(self.dashboard()["listings"][0]["status"], "reserved")
        self.assertEqual(self.dashboard("bob")["orders"], [order])
        self.assertEqual(self.audit(), [("bob", "buy", 1, 1)])

    def test_parallel_buy(self):
        wait = Barrier(2, timeout=6)

        def race(user):
            wait.wait()
            return request(self.port, "/api/listings/1/buy", {}, user)

        users = ["bob", "chen"]
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(race, users))
        self.assertEqual(sorted(code for code, _ in results), [201, 409])
        winner, order = next((user, data) for user, (code, data) in zip(users, results) if code == 201)
        self.assertEqual(order["buyer"], winner)
        self.assertEqual(self.dashboard()["orders"], [order])
        self.assertEqual(self.dashboard()["listings"][0]["status"], "reserved")
        self.assertEqual(self.audit(), [(winner, "buy", 1, 1)])

    def test_cancel(self):
        order = self.post("listings/1/buy", "bob", 201)
        cancelled = self.post("orders/1/cancel", "bob", 200)
        self.assertEqual(cancelled, dict(order, status="cancelled"))
        self.assertEqual(self.dashboard()["listings"], self.original["listings"])
        new = self.post("listings/1/buy", "chen", 201)
        self.assertEqual(new, dict(order, buyer="chen", id=2))
        self.post("orders/1/cancel", "bob", 409)
        self.post("orders/1/handover", "alice", 409)
        self.assertEqual(self.dashboard()["listings"][0]["status"], "reserved")
        self.assertEqual(self.dashboard()["orders"], [cancelled, new])
        self.assertEqual(self.audit(), [("bob", "buy", 1, 1), ("bob", "cancel", 1, 1), ("chen", "buy", 1, 2)])

    def test_handover(self):
        order = self.post("listings/1/buy", "bob", 201)
        self.post("orders/1/confirm", "bob", 409)
        handed = self.post("orders/1/handover", "alice", 200)
        self.assertEqual(handed, dict(order, status="handed_over"))
        self.post("orders/1/handover", "alice", 409)
        self.post("orders/1/cancel", "bob", 409)
        self.post("listings/1/buy", "chen", 409)
        self.assertEqual(self.dashboard("bob")["orders"], [handed])
        self.assertEqual(self.dashboard()["listings"][0]["status"], "reserved")
        self.assertEqual(self.audit(), [("bob", "buy", 1, 1), ("alice", "handover", 1, 1)])

    def test_confirm(self):
        order = self.post("listings/1/buy", "bob", 201)
        self.post("orders/1/handover", "alice", 200)
        done = self.post("orders/1/confirm", "bob", 200)
        self.assertEqual(done, dict(order, status="completed"))
        self.post("orders/1/confirm", "bob", 409)
        self.post("orders/1/cancel", "bob", 409)
        self.post("listings/1/buy", "chen", 409)
        self.assertEqual(self.dashboard()["orders"], [done])
        self.assertEqual(self.dashboard("chen")["listings"][0]["status"], "sold")
        self.assertEqual(self.dashboard()["audit_count"], 3)
        self.assertEqual(self.audit(), [("bob", "buy", 1, 1), ("alice", "handover", 1, 1), ("bob", "confirm", 1, 1)])

    def test_permissions(self):
        for user in (None, "visitor"):
            self.assertEqual(request(self.port, user=user)[0], 403)
            self.post("listings", user, 403, self.entry)
            self.post("listings/1/buy", user, 403)
        self.post("listings/1/buy", "alice", 403)
        self.assertEqual(self.dashboard(), self.original)
        self.post("listings/1/buy", "bob", 201)
        before = self.dashboard()
        self.post("orders/1/cancel", "alice", 403)
        self.post("orders/1/cancel", "chen", 403)
        self.post("orders/1/handover", "bob", 403)
        self.post("orders/1/handover", "chen", 403)
        self.post("orders/1/handover", "alice", 400, dict(buyer="chen"))
        self.assertEqual(self.dashboard(), before)
        self.post("orders/1/handover", "alice", 200)
        before = self.dashboard()
        self.post("orders/1/confirm", "alice", 403)
        self.post("orders/1/confirm", "chen", 403)
        self.assertEqual(self.dashboard(), before)

    def test_privacy(self):
        first = self.post("listings/1/buy", "bob", 201)
        item = self.post("listings", "chen", 201, self.entry)
        second = self.post(f"listings/{item['id']}/buy", "bob", 201)
        self.assertEqual(second, dict(id=2, listing_id=item["id"], buyer="bob", seller="chen",
                                      price_cents=item["price_cents"], status="pending"))
        self.assertEqual(self.dashboard()["orders"], [first])
        self.assertEqual(self.dashboard("bob")["orders"], [first, second])
        self.assertEqual(self.dashboard("chen")["orders"], [second])

    def test_atomicity(self):
        self.post("listings/1/buy", "bob", 201)
        before = self.dashboard()
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.execute("CREATE TRIGGER reject_audit BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT,'offline'); END")
            try:
                self.post("listings", "alice", 503, self.entry)
                self.post("listings/2/buy", "chen", 503)
                self.post("orders/1/cancel", "bob", 503)
                self.post("orders/1/handover", "alice", 503)
            finally:
                db.execute("DROP TRIGGER reject_audit")
        self.assertEqual(self.dashboard(), before)
        self.assertEqual(self.audit(), [("bob", "buy", 1, 1)])

    def test_restart(self):
        path = self.db.with_name("restart.sqlite3")
        with running(path) as port:
            self.assertEqual(request(port, "/api/listings/1/buy", {}, "bob")[0], 201)
            before = request(port)[1]
        with running(path) as port:
            self.assertEqual(request(port)[1], before)
            self.assertEqual(request(port, "/api/listings/1/buy", {}, "chen")[0], 409)
            self.assertEqual(request(port, "/api/orders/1/handover", {}, "alice")[0], 200)
            self.assertEqual(request(port, "/api/orders/1/confirm", {}, "bob")[0], 200)
        with running(path) as port:
            data = request(port, user="bob")[1]
            self.assertEqual(data["listings"][0]["status"], "sold")
            self.assertEqual(data["orders"][0]["status"], "completed")
            self.assertEqual(data["audit_count"], 3)
        self.assertEqual(self.dashboard(), self.original)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
    names = [case.id().split(".")[-1] for case in suite]
    log = io.StringIO()
    result = unittest.TextTestRunner(stream=log, verbosity=0).run(suite)
    ok = result.wasSuccessful() and not result.skipped and result.testsRun == len(names) and len(names) >= 13
    if not ok:
        print(log.getvalue(), file=sys.stderr)
    print(json.dumps(dict(passed=ok, tests=result.testsRun, checks=names if ok else [])))
    sys.exit(0 if ok else 1)
