"""Exercise two approved finance builds with their real markers in one disposable home."""
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import sqlite3
import subprocess
import sys
import tempfile
from threading import Thread

from ..finance_login import checks as api
from . import delivery_store


@contextmanager
def _start(root, home):
    env = dict(os.environ, USERPROFILE=str(home), HOME=str(home))
    command = [sys.executable, "-I", "-B", "-X", "utf8", str(root / "backend/server.py"), "--port", "0"]
    with subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        try:
            lines = Queue()
            Thread(target=lambda: lines.put(proc.stdout.readline()), daemon=True).start()
            address = re.fullmatch(rb"http://127\.0\.0\.1:(\d+)", lines.get(timeout=15).strip())
            if not address:
                raise ValueError("跨版本验收未取得本地启动地址。")
            port = int(address[1])
            with closing(HTTPConnection("127.0.0.1", port, timeout=8)) as client:
                client.request("GET", "/")
                reply = client.getresponse()
                if reply.status != 200 or reply.read() != (root / "frontend/index.html").read_bytes():
                    raise ValueError("财务版本启动入口与已核对的页面不一致。")
            yield port
        except Empty:
            raise ValueError("财务跨版本启动超时。") from None
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()


def _snapshot(port, path):
    status, data = api.request(port, role="finance")
    if status != 200 or not path.is_file():
        raise ValueError("财务工作台或默认数据库未就绪。")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {}
        for key in ("departments", "claims", "audit"):
            rows = [dict(r) for r in db.execute("SELECT * FROM "+key+" ORDER BY id")]
            if rows != sorted(data[key], key=lambda r:r["id"]):
                raise ValueError("数据库与财务看板不符 · " + key)
            tables[key] = rows
    digest = sha256(json.dumps(tables, sort_keys=True).encode()).hexdigest()
    return dict(sha256=digest, claims=len(data["claims"]), audit=len(data["audit"]),
                balances_cents={row["id"]:api.balance(data, row["id"]) for row in data["departments"]})


def verify(engine, state):
    from .split import sources, validate_source
    link = state["replan"]
    previous = engine._load(link["parent"])
    if (previous.get("delivery_status") != "verified" or not link.get("package")
            or previous["package"]["sha256"] != link["package"] or previous["id"] == state["id"]):
        raise ValueError("无法核对上版财务包，不执行跨版本写入。")
    with tempfile.TemporaryDirectory(prefix="heliu-versions-") as folder:
        home = Path(folder).resolve()
        directory = home / ".heliu" / "deliveries"
        directory.mkdir(parents=True)
        def prepare(version):
            files = sources(version)
            validate_source(engine._workspace(version) / "solution", files)
            if files.get(delivery_store.MARKER) != version["id"]:
                raise ValueError("交付实例编号缺失或不符。")
            root = home / version["id"] / "solution"
            for name, text in files.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(text.encode())
            return root, directory / (version["id"] + ".sqlite3")

        old, db1 = prepare(previous)
        new, db2 = prepare(state)
        # Only a local snapshot can enter the temporary home. No records go to reviewers.
        original = Path.home() / ".heliu" / "deliveries" / db1.name
        copied = original.is_file() and not original.is_symlink()
        if copied:
            with closing(sqlite3.connect(original.as_uri()+"?mode=ro", uri=True)) as src, \
                    closing(sqlite3.connect(db1)) as dst:
                src.backup(dst)
        with _start(old, home) as port:
            before = _snapshot(port, db1)
        with _start(new, home) as port:
            initial = _snapshot(port, db2)
            status, claim = api.request(port, "/api/claims", api.FORM, "teacher")
            if status != 201 or api.request(port, api.decision(claim), api.APPROVE, "finance")[0] != 200:
                raise ValueError("新版审批写入失败。")
            written = _snapshot(port, db2)
            balances = dict(initial["balances_cents"])
            balances[api.FORM["department"]] -= api.FORM["amount"]
            if (written["balances_cents"] != balances or written["claims"] != initial["claims"] + 1
                    or written["audit"] != initial["audit"] + 2):
                raise ValueError("跨版本测试未核准新版预算或审计增量。")
        with _start(new, home) as port:
            reopened = _snapshot(port, db2)
        with _start(old, home) as port:
            after = _snapshot(port, db1)
        if before != after or reopened != written or db1.samefile(db2):
            raise ValueError("跨版本数据不独立或重启前后对账失败。")
        return dict(passed=True, home="同一临时用户目录，默认解析 ~/.heliu/deliveries，未传 --db",
                    baseline="原库只读快照" if copied else "未发现原库，按原版入口初始化教学数据",
                    parent=dict(id=previous["id"], package=link["package"], path=db1.name, before=before, after=after),
                    current=dict(id=state["id"], path=db2.name, before=initial, approved_cents=api.FORM["amount"],
                                 written=written, restarted=reopened),
                    checks=["前后两次启动两版首页与登录", "两版默认数据库独立", "新版本审批与审计重启一致",
                            "原版六学院余额、申请和审计全表摘要未变"])
