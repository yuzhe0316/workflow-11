"""Read-only discovery and explicit, version-bound project handoffs."""
import io
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

from .agent_catalog import CATALOG
from .agent_handoff import build_handoff, handoff_preview
from .native_agents import discover


def catalog():
    from .local_driver import drivers
    found = discover()
    allowed = drivers()
    for data in found.values():
        if data.get("driver") and data["driver"] not in allowed:
            data.update(driver="", note="适配器不可用，请检查本机授权配置后重新扫描。")
    return {"terminal": os.name == "nt", "items": [
        {**row, **{k: found.get(row["id"], {}).get(k, default)
                   for k, default in (("detected", False), ("driver", ""), ("executable", ""), ("note", ""))}}
        for row in CATALOG
    ]}


def handoff(server, run_id, query, action):
    if set(query) - {"agent", "task", "version", "source"} or any(len(v) != 1 for v in query.values()):
        raise ValueError("交接请求的参数不正确。")
    target = query.get("agent", [""])[0]
    agent = next((row for row in CATALOG if row["id"] == target), None)
    if not agent:
        raise ValueError("请从接入中心选择 Agent。")
    if action == "terminal" and (not agent["command"] or agent["category"] not in ("native", "terminal")):
        raise ValueError("此工具不支持本机终端。")
    task = query.get("task", [""])[0]
    source = query.get("source", ["0"])[0]
    if source not in ("0", "1"):
        raise ValueError("请确认是否附带交付源码。")
    wb = run_id.startswith("wb-")
    engine = server.whitebox if wb else server.engine
    run = engine.get_run(run_id)
    if query.get("version", [""])[0] != str(run["version"]):
        raise ValueError("项目版本已更新，请刷新项目后重新交接。")
    package = run.get("package") or {}
    if source == "1" and wb and package.get("verified") and 0 < (package.get("size") or 0) <= 16 * 1024 * 1024:
        run = dict(run, _handoff_package=engine.package_bytes(run_id)[0])
    if action == "handoff":
        return handoff_preview(run, agent, task)
    archive = build_handoff(run, agent, task)
    if action == "handoff.zip":
        return archive
    if action == "terminal":
        return open_terminal(archive)
    raise ValueError("未知交接操作。")


def open_terminal(archive):
    """Never accept a directory, executable, argument or script from the browser."""
    if os.name != "nt":
        raise ValueError("当前系统请下载交接包，解压后在目录内打开终端。")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        # A fresh snapshot keeps edits away from both the workbench and the release.
        parent = Path.home() / "Heliu-Handoffs"
        parent.mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="task-", dir=parent))
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            for item in z.infolist():
                path = folder / item.filename
                if (not path.resolve().is_relative_to(folder.resolve())
                        or ":" in item.filename or "\\" in item.filename or ".." in item.filename.split("/")):
                    raise ValueError("交接包路径无效。")
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as f:
                    f.write(z.read(item))
        env = {k: v for k, v in os.environ.items()
               if k.lower() in {"systemroot", "windir", "comspec", "programdata", "programfiles",
                                "path", "pathext", "userprofile", "appdata", "localappdata", "temp",
                                "tmp", "username", "homedrive", "homepath", "processor_architecture"}}
        subprocess.Popen([str(shell), "-NoLogo", "-NoProfile", "-NoExit"], cwd=folder,
                         env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
        return {"folder": str(folder)}
    except OSError:
        raise ValueError("未能打开独立终端，请下载交接包并在解压目录打开。") from None
