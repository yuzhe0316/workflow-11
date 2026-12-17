"""Windows regression: desktop and development server alternate on one isolated workspace."""
from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "dist/Heliu-win32-x64/resources"


def command(desktop):
    python = RESOURCES / "python/python.exe" if desktop else Path(sys.executable)
    backend = RESOURCES / "app/backend" if desktop else ROOT
    return [str(python), "-B", "-X", "utf8", str(backend / "app.py"),
            "--desktop" if desktop else "--web", "--provider", "demo", "--port", "0"]


def runtime_env(env, desktop):
    if desktop:
        runtime = str(RESOURCES / "python")
        return dict(env, PYTHONHOME=runtime, PYTHONNOUSERSITE="1", PATH=runtime)
    return env


@contextmanager
def session(env, desktop):
    with subprocess.Popen(command(desktop), env=runtime_env(env, desktop), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        try:
            lines = []
            reader = Thread(target=lambda: lines.append(proc.stdout.readline()), daemon=True)
            reader.start()
            reader.join(timeout=30)
            assert lines, "Startup timed out"
            assert lines[0], f"Startup failed ({proc.wait(timeout=5)}): " + proc.stderr.read().decode("utf8", "replace")[-750:]
            if desktop:
                meta = json.loads(lines[0])
                port, headers = meta["port"], {"X-Heliu-Desktop": meta["token"]}
            else:
                port, headers = int(re.search(rb"127\.0\.0\.1:(\d+)", lines[0])[1]), {}

            def request(path, data=None):
                conn = HTTPConnection("127.0.0.1", port, timeout=8)
                try:
                    conn.request("GET" if data is None else "POST", path,
                                 None if data is None else json.dumps(data).encode(),
                                 {**headers, "Content-Type": "application/json"})
                    reply = conn.getresponse()
                    assert reply.status in (200, 201), (path, reply.status)
                    return json.loads(reply.read())
                finally:
                    conn.close()
            yield request
        finally:
            if desktop:
                proc.stdin.close()
            else:
                proc.terminate()
            proc.wait(timeout=15)


def verify():
    with TemporaryDirectory(prefix="合流 workspace ") as name:
        env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATH"}}
        env.update(LOCALAPPDATA=name, APPDATA=name, USERPROFILE=name, HOME=name, TEMP=name, TMP=name)
        settings = "/api/settings/preferences"
        runs = "/api/runs"
        with session(env, True) as request:
            assert (Path(name) / "Heliu/Data/workflow.sqlite3").is_file()
            assert not request(runs)["runs"]
            project = request(runs, {"flow": "whitebox", "variant": "web", "title": "同步测试", "idea": "看板"})
            request(settings, {"agentFavorites": ["codex"], "theme": "dark", "sidebarHidden": True})
            other = subprocess.run(command(False), env=env, timeout=10, capture_output=True)
            assert other.returncode == 1 and "工作区已打开" in other.stderr.decode("utf8")
        with session(env, False) as request:
            assert [row["id"] for row in request(runs)["runs"]] == [project["id"]]
            assert request(settings) == {"agentFavorites": ["codex"], "theme": "dark", "sidebarHidden": True}
            request(settings, {"theme": "light"})
            other = subprocess.run(command(True), env=runtime_env(env, True), timeout=10, capture_output=True)
            assert other.returncode == 1 and json.loads(other.stdout)["error"] == "workspace_in_use"
        with session(env, True) as request:
            assert request(settings)["theme"] == "light"
            assert request(runs)["runs"][0]["id"] == project["id"]
    print("PASS desktop -> web -> desktop: project, settings, favorites, exclusive ownership")


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Windows only")
    verify()
