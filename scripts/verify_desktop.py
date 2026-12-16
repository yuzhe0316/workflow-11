"""Exercise the source or bundled backend without touching an existing project.

    python -X utf8 scripts/verify_desktop.py [--app-dir "path/to/Heliu"]
"""

import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
from zipfile import ZipFile


TEST_KEY = "desktop-offline-sentinel-DO-NOT-SEND"
HOST = "127.0.0.1"


@contextmanager
def isolated_server(python, backend, requested_port=0):
    # The desktop bootstrap reserves an ephemeral port atomically and announces
    # the port and secret only over its parent's private pipe.
    with tempfile.TemporaryDirectory(prefix="合流 smoke-") as tmp:
        home = Path(tmp)
        env = {k: v for k, v in os.environ.items()
               if k.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL"}}
        env.update(USERPROFILE=tmp, HOME=tmp, APPDATA=tmp, LOCALAPPDATA=tmp,
                   TEMP=tmp, TMP=tmp, TMPDIR=tmp, PATH=str(python.parent),
                   OPENAI_API_KEY=TEST_KEY, OPENAI_MODEL="gpt-4o-mini")
        if (python.parent / "python313.zip").is_file():
            env.update(PYTHONHOME=str(python.parent), PYTHONNOUSERSITE="1", PYTHONUTF8="1",
                       PYTHONDONTWRITEBYTECODE="1")
        db = home / "workspace.sqlite3"
        argv = [str(python), "-B", "-X", "utf8", "app.py", "--provider", "demo",
                "--db", str(db), "--desktop", "--port", str(requested_port)]
        with subprocess.Popen(argv, cwd=backend, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            try:
                lines = []
                listener = Thread(target=lambda: lines.append(proc.stdout.readline(4096)), daemon=True)
                listener.start()
                listener.join(timeout=60)
                if not lines or not lines[0]:
                    raise RuntimeError(f"Desktop backend did not announce a port (status {proc.poll()})")
                ready = json.loads(lines[0])
                port, token = ready["port"], ready["token"]
                assert 0 < port <= 65535 and len(token) >= 32
                assert db.is_file(), "Isolated database was not created"
                try:
                    yield port, token
                except AssertionError:
                    for output in (home / "whitebox").glob("*/solution/test-*-output.txt"):
                        diagnostics = output.read_text("utf-8", errors="replace")[-700:]
                        print(output.name, diagnostics.replace(TEST_KEY, "***").replace(token, "***"))
                    raise
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                    raise
            assert proc.returncode == 0, f"Backend quit unexpectedly ({proc.returncode})"


def verify(port, token):
    def request(path, payload=None, status=200, *, anonymous=False, cross_site=False):
        conn = HTTPConnection(HOST, port, timeout=300 if path.endswith("/actions") else 30)
        try:
            headers = {"Content-Type": "application/json", "Origin": f"http://{HOST}:{port}"}
            if not anonymous:
                headers["X-Heliu-Desktop"] = token
            if cross_site:
                headers["Sec-Fetch-Site"] = "cross-site"
            conn.request("GET" if payload is None else "POST", path,
                         None if payload is None else json.dumps(payload).encode(), headers)
            response = conn.getresponse()
            content = response.read()
            assert TEST_KEY.encode() not in content, f"Discovery leaked a key on {path}"
            assert token.encode() not in content, f"Backend leaked a session token on {path}"
            assert response.status == status, (path, response.status, content[:250])
            assert content, path
            return json.loads(content) if "application/json" in response.getheader("Content-Type", "") else content
        finally:
            conn.close()

    request("/api/health", status=403, anonymous=True)
    request("/api/settings/discovery", status=403, cross_site=True)
    health = request("/api/health")
    assert health["status"] == "ok" and health["provider"] == "demo" and health["offline"]
    assert not request("/api/runs")["runs"], "Expected an empty test database"
    for path in ("/", "/app.js", "/style.css", "/insights.js", "/workspace.js", "/workspace.css",
                 "/shell.js", "/shell.css", "/provider-presets.js", "/provider-icons.svg", "/agent-icons.svg", "/agent-access.js", "/agent-access.css", "/kernel",
                 "/kernel.js", "/kernel.css"):
        request(path)
    print("OK: isolated demo backend and frontend resources", flush=True)

    prefs = "/api/settings/preferences"
    assert request(prefs) == {}
    patch = {"theme": "dark", "motion": False, "sort": "recent", "nickname": "研发组",
             "archived": ["wb-123"], "pinned": [], "participation": "manual"}
    assert request(prefs, patch) == patch
    for invalid in ({"motion": 1}, {"theme": "sepia"}, {"archived": ["../oops"]},
                    {"nickname": "x" * 25}, {"key": TEST_KEY}, {"default": "x"}):
        request(prefs, invalid, status=400)
    assert request(prefs) == patch
    assert request(prefs, {"theme": "light"}) == {**patch, "theme": "light"}
    print("OK: workspace preferences, partial updates and invalid payload rejection", flush=True)

    items = request("/api/settings/discovery")["items"]
    assert any(row["kind"] == "env" and row["model"] == "gpt-4o-mini" for row in items)
    assert not request("/api/settings/models")["services"], "Discovery must not register a service"
    print("OK: environment model discovered, no credential exposed or service saved", flush=True)

    run = request("/api/runs", {"flow": "whitebox", "variant": "web", "title": "桌面版验证",
                                "idea": "离线需求看板，支持录入、筛选和状态流转。"}, 201)
    base = "/api/runs/" + run["id"]
    result = request(base + "/actions", {"action": "run_all", "expected_version": run["version"]})
    assert result["status"] == "completed", (result["status"], result.get("node"), result.get("error"))
    assert result["progress"]["completed"] == 10
    assert result["checks"] and all(row["passed"] for row in result["checks"])
    package = result["package"]
    cold = package["cold_start"]
    assert package["verified"] and cold["passed"] and cold["tests"] > 0
    assert cold["persistence"]["passed"] and cold["persistence"]["commands"] >= 4
    archive = request(base + "/package")
    assert sha256(archive).hexdigest() == package["sha256"]
    with ZipFile(BytesIO(archive)) as bundle:
        assert bundle.testzip() is None
        assert {"solution/index.html", "solution/reqboard/cli.py", "MANIFEST.sha256"} <= set(bundle.namelist())
    print(f"OK: 10 phases, {len(result['checks'])} checks, {cold['tests']} cold-start tests, "
          f"{cold['persistence']['commands']} CLI invocations and ZIP digest")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-dir", type=Path, help="Desktop directory containing resources/")
    args = parser.parse_args()
    if args.app_dir:
        resources = args.app_dir.resolve() / "resources"
        python = resources / "python" / "python.exe"
        backend = resources / "app" / "backend"
    else:
        python = Path(sys.executable)
        backend = Path(__file__).resolve().parents[1]
    for file in (python, backend / "app.py", backend / "workflow" / "report-template.docx",
                 backend / "workflow" / "project_mcp.py", backend / "workflow_runtime" / "verify_contracts.py"):
        if not file.is_file():
            parser.error(f"Missing desktop resource: {file}")
    with isolated_server(python, backend) as (port, token):
        if os.name == "nt":
            with isolated_server(python, backend, port) as (second_port, second_token):
                assert second_port != port and second_token != token
                conn = HTTPConnection(HOST, second_port, timeout=10)
                try:
                    conn.request("GET", "/api/health", headers={"X-Heliu-Desktop": second_token})
                    assert conn.getresponse().status == 200, "The second desktop reached a different backend"
                finally:
                    conn.close()
            print("OK: occupied port fallback and independent desktop handshakes")
        verify(port, token)
    print("OK: desktop handshake and parent-pipe shutdown")


if __name__ == "__main__":
    main()
