"""Exercise the packaged registry over HTTP in fresh, isolated SQLite databases."""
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


EXPECTED = {"domain": "registry", "brand": "物录", "api_only": False, "title": "设备台账", "unit": "设备", "name_label": "设备名称", "value_label": "库存", "value_unit": "台", "categories": ["办公", "教学"], "statuses": ["在用", "备用"], "items": [["投影仪", "教学", "在用", 5], ["扫描仪", "办公", "备用", 2]]}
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


def request(port, path="/api/dashboard", data=None, user="admin", **headers):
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


def summary(records):
    rows = {c: dict(category=c, count=0, total=0) for c in EXPECTED["categories"]}
    for item in records:
        rows[item["category"]]["count"] += 1
        rows[item["category"]]["total"] += item["value"]
    return list(rows.values())


class Tests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = folder / "test.sqlite3"
        self.port = self.enterContext(running(self.db))
        self.original = self.dashboard()
        names = {row[0].casefold() for row in EXPECTED["items"]}
        free = (f"验收物品{i}" for i in range(len(names) + 2) if f"验收物品{i}" not in names)
        self.entry = dict(name=next(free), category=EXPECTED["categories"][0],
                          status=EXPECTED["statuses"][0], value=35)
        self.other_name = next(free)

    def dashboard(self, user="admin"):
        status, body = request(self.port, user=user)
        self.assertEqual(status, 200)
        return body

    def post(self, expected, data=None, suffix="", user="admin"):
        status, result = request(self.port, "/api/records" + suffix, self.entry if data is None else data, user)
        self.assertEqual(status, expected, result)
        return result

    def audit(self):
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute("SELECT actor,action,record_id,version FROM audit ORDER BY id").fetchall()

    def test_catalog(self):
        data = self.original
        config = {k: EXPECTED[k] for k in ("title", "unit", "brand", "name_label", "value_label",
                                            "value_unit", "categories", "statuses")}
        records = [dict(id=i, name=name, category=category, status=status, value=value, version=1)
                   for i, (name, category, status, value) in enumerate(EXPECTED["items"], 1)]
        self.assertEqual(data, dict(config=config, records=records, summary=summary(records), audit_count=0))
        self.assertEqual(self.dashboard("viewer"), data)

    def test_validation(self):
        for invalid in (dict(name="  "), dict(name="空\n行"), dict(name="长" * 33), dict(name=False),
                        dict(category=""), dict(status=""), dict(category=[]), dict(value=True),
                        dict(value=-1), dict(value=1_000_001), dict(value=3.5), dict(value="42"),
                        dict(user="viewer"), dict(version=1)):
            self.post(400, dict(self.entry, **invalid))
        self.post(400, {})
        self.post(400, [])
        self.post(400, dict(self.entry, version=0), "/1/update")
        self.post(400, dict(version=True), "/1/delete")
        self.post(400, dict(version=1, name="多余字段"), "/1/delete")
        self.post(404, dict(self.entry, version=1), "/99999/update")
        self.post(404, dict(version=1), "/99999/delete")
        self.assertEqual(self.dashboard(), self.original)
        self.assertEqual(self.audit(), [])

    def test_origin_and_paths(self):
        self.assertEqual(request(self.port, Origin="https://foreign.invalid")[0], 403)
        self.assertEqual(request(self.port, Host="foreign.invalid")[0], 403)
        self.assertEqual(request(self.port, "/api/records", self.entry, Origin="https://foreign.invalid")[0], 403)
        self.assertEqual(request(self.port, "/api/records", self.entry, **{"Content-Type": "text/plain"})[0], 415)
        for path in ("/../backend/server.py", "/backend/checks.py", "/instance.txt", "/api/unknown"):
            self.assertEqual(request(self.port, path)[0], 404)
        for path in ("/", "/index.html", "/app.js", "/style.css"):
            code, data = request(self.port, path, user=None)
            self.assertEqual(code, 404 if EXPECTED["api_only"] else 200)
            if not EXPECTED["api_only"]:
                self.assertIsInstance(data, bytes)
                self.assertTrue(data.strip())
        self.assertEqual(self.dashboard(), self.original)

    def test_create(self):
        for i, value in enumerate((0, 1_000_000)):
            entry = dict(self.entry, value=value)
            row = self.post(201, dict(entry, name=" " + entry["name"] + " "))
            self.assertEqual(row, dict(entry, id=len(EXPECTED["items"]) + i + 1, version=1))
            self.assertEqual(self.dashboard("viewer")["records"][-1], row)
            self.assertEqual(self.audit()[-1], ("admin", "create", row["id"], 1))
            self.post(200, dict(version=1), f"/{row['id']}/delete")
        self.assertEqual(self.dashboard()["audit_count"], 4)

    def test_duplicate(self):
        row = self.post(201)
        before = self.dashboard()
        self.post(409)
        self.post(409, dict(self.entry, name=" " + row["name"]))
        self.post(409, dict(self.entry, version=1), "/1/update")
        self.assertEqual(self.dashboard(), before)
        self.assertEqual(self.audit(), [("admin", "create", row["id"], 1)])

    def test_update(self):
        row = self.post(201)
        path = f"/{row['id']}/update"
        updated = dict(self.entry, category=EXPECTED["categories"][1], status=EXPECTED["statuses"][1], value=42)
        result = self.post(200, dict(updated, version=1), path)
        self.assertEqual(result, dict(updated, id=row["id"], version=2))
        self.post(409, dict(self.entry, version=1), path)
        self.post(409, dict(version=1), f"/{row['id']}/delete")
        self.assertEqual(self.dashboard("viewer")["records"][-1], result)
        self.assertEqual(self.audit(), [("admin", "create", row["id"], 1), ("admin", "update", row["id"], 2)])

    def test_delete(self):
        row = self.post(201)
        path = f"/{row['id']}/delete"
        self.assertEqual(self.post(200, dict(version=1), path), dict(id=row["id"], deleted=True))
        self.post(404, dict(version=1), path)
        self.assertEqual(self.dashboard("viewer"), dict(self.original, audit_count=2))
        self.assertEqual(self.audit(), [("admin", "create", row["id"], 1), ("admin", "delete", row["id"], 1)])

    def test_permissions(self):
        for user in (None, "visitor"):
            self.assertEqual(request(self.port, user=user)[0], 403)
        for user in (None, "visitor", "viewer"):
            self.post(403, user=user)
            self.post(403, dict(self.entry, version=1), "/1/update", user)
            self.post(403, dict(version=1), "/1/delete", user)
        self.assertEqual(self.dashboard("viewer"), self.original)
        self.assertEqual(self.audit(), [])

    def test_concurrent(self):
        row = self.post(201)
        wait = Barrier(2, timeout=6)

        def race(value):
            wait.wait()
            return request(self.port, f"/api/records/{row['id']}/update",
                           dict(self.entry, value=value, version=1))

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(race, [71, 89]))
        self.assertEqual(sorted(code for code, _ in results), [200, 409])
        winner = next(record for code, record in results if code == 200)
        self.assertIn(winner["value"], [71, 89])
        self.assertEqual(winner["version"], 2)
        self.assertEqual(self.dashboard()["records"][-1], winner)
        self.assertEqual(self.audit(), [("admin", "create", row["id"], 1), ("admin", "update", row["id"], 2)])

    def test_summary(self):
        row = self.post(201)
        expected = self.original["records"] + [row]
        self.assertEqual(self.dashboard()["summary"], summary(expected))
        moved = dict(self.entry, value=94, category=EXPECTED["categories"][1])
        self.post(200, dict(moved, version=1), f"/{row['id']}/update")
        self.assertEqual(self.dashboard("viewer")["summary"], summary(expected[:-1] + [moved]))
        for record in self.dashboard()["records"]:
            self.post(200, dict(version=record["version"]), f"/{record['id']}/delete")
        self.assertEqual(self.dashboard()["summary"], summary([]))

    def test_atomicity(self):
        row = self.post(201)
        before = self.dashboard()
        with closing(sqlite3.connect(self.db, isolation_level=None)) as db:
            db.execute("CREATE TRIGGER reject_audit BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT,'offline'); END")
            try:
                self.post(503, dict(self.entry, version=1, value=80), f"/{row['id']}/update")
                self.post(503, dict(version=1), f"/{row['id']}/delete")
                self.post(503, dict(self.entry, name=self.other_name))
            finally:
                db.execute("DROP TRIGGER reject_audit")
        self.assertEqual(self.dashboard(), before)
        self.assertEqual(self.audit(), [("admin", "create", row["id"], 1)])

    def test_restart(self):
        path = self.db.with_name("restart.sqlite3")
        with running(path) as port:
            status, row = request(port, "/api/records", self.entry)
            self.assertEqual(status, 201)
            before = request(port)[1]
        with running(path) as port:
            self.assertEqual(request(port, user="viewer")[1], before)
            self.assertEqual(request(port)[1]["records"][-1], row)
            for item in before["records"]:
                self.assertEqual(request(port, f"/api/records/{item['id']}/delete",
                                         dict(version=item["version"]))[0], 200)
        with running(path) as port:
            dashboard = request(port)[1]
            self.assertEqual(dashboard["records"], [])
            self.assertEqual(dashboard["summary"], summary([]))
            self.assertEqual(dashboard["audit_count"], len(before["records"]) + 1)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
    names = [case.id().split(".")[-1] for case in suite]
    log = io.StringIO()
    result = unittest.TextTestRunner(stream=log, verbosity=0).run(suite)
    ok = result.wasSuccessful() and not result.skipped and result.testsRun == len(names) and len(names) >= 12
    if not ok:
        print(log.getvalue(), file=sys.stderr)
    print(json.dumps(dict(passed=ok, tests=result.testsRun, checks=names if ok else [])))
    sys.exit(0 if ok else 1)
