"""Launch the native window from a checkout without starting a second web service."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from contextlib import closing
from types import SimpleNamespace

if __package__:
    from . import build_desktop as desktop
else:
    # The packaged interpreter is launched with -I (no current directory on sys.path).
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_desktop as desktop


def launch():
    if os.name != "nt":
        raise RuntimeError("Windows 桌面版仅适用于 Windows x64。请使用 python app.py --web。")
    desktop.DIST.mkdir(parents=True, exist_ok=True)
    # Serialize simultaneous double-clicks during first-time runtime extraction.
    with closing(sqlite3.connect(desktop.DIST / ".launch.lock", timeout=240)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        desktop.build(SimpleNamespace(runtime=False, no_zip=True, electron=None, python_zip=None))
    env = {k: v for k, v in os.environ.items() if k.upper() not in
           {"ELECTRON_RUN_AS_NODE", "NODE_OPTIONS", "NODE_PATH", "PYTHONHOME", "PYTHONPATH"}}
    return subprocess.Popen([str(desktop.PRODUCT / "Heliu.exe")], cwd=desktop.PRODUCT,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=env)


if __name__ == "__main__":
    try:
        launch()
    except Exception as error:
        if sys.stderr is None:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"无法打开合流。请检查项目文件和目录权限。\n{error}",
                                             "合流 · 启动失败", 0x10)
            sys.exit(1)
        raise
