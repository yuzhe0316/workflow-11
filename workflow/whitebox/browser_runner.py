"""Only run the pinned verifier against an isolated copy of the sealed bytes."""
from hashlib import sha256
import base64
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

from .browser_evidence import evaluate_report
from ..store import utcnow


def record_images(report, expected, engine=None, state=None):
    images = report.pop("screenshots", {})
    if not isinstance(images, dict) or set(images) != set(expected):
        raise ValueError("实测截图与验收范围不符，需核对" + "、".join(expected.values()))
    for key, title in expected.items():
        data = base64.b64decode(images[key], validate=True)
        if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) > 4_000_000:
            raise ValueError("浏览器截图无效。")
        report.setdefault("screenshot_hashes", {})[key] = sha256(data).hexdigest()
        if engine is not None:
            engine._artifact(state, "e2e_test", "test", key+".png", "浏览器实测 · "+title, data)


def run_script(script, target):
    base = Path(__file__).resolve().parents[2]
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "TEMP", "TMP", "SYSTEMROOT", "COMSPEC", "LOCALAPPDATA", "PROGRAMFILES",
        "PROGRAMFILES(X86)", "USERPROFILE", "APPDATA", "PROGRAMW6432", "PATHEXT", "WINDIR"}}
    exe = base.parents[2] / "Heliu.exe"
    if base.parts[-3:] == ("resources", "app", "backend") and exe.is_file():
        env["ELECTRON_RUN_AS_NODE"] = "1"
    else:
        exe = shutil.which("node")
        if "NODE_PATH" in os.environ:
            env["NODE_PATH"] = os.environ["NODE_PATH"]
        if os.environ.get("HELIU_BROWSER") == "chromium":
            env["HELIU_BROWSER"] = "chromium"
        bundled = base / "dist" / "Heliu-win32-x64" / "Heliu.exe"
        bundled_mods = base / "dist" / "Heliu-win32-x64" / "resources" / "app" / "backend" / "scripts" / "node_modules"
        if bundled.is_file() and bundled_mods.is_dir() and (
                not exe or os.environ.get("HELIU_USE_BUNDLED_NODE") == "1"):
            exe = bundled
            env["ELECTRON_RUN_AS_NODE"] = "1"
            env.setdefault("NODE_PATH", str(bundled_mods))
    if not exe:
        raise ValueError("请使用新版桌面应用，或为源码环境安装 Node 和 Playwright。")
    try:
        result = subprocess.run([str(exe), str(base / "scripts" / script), str(target)],
                                env=env, cwd=base, timeout=240, capture_output=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if b"Playwright requires Node.js" in result.stderr or b"Playwright requires Node.js" in result.stdout:
            bundled = base / "dist" / "Heliu-win32-x64" / "Heliu.exe"
            bundled_mods = base / "dist" / "Heliu-win32-x64" / "resources" / "app" / "backend" / "scripts" / "node_modules"
            if bundled.is_file() and bundled_mods.is_dir() and Path(exe) != bundled:
                env2 = dict(env, ELECTRON_RUN_AS_NODE="1", NODE_PATH=str(bundled_mods))
                result = subprocess.run([str(bundled), str(base / "scripts" / script), str(target)],
                                        env=env2, cwd=base, timeout=240, capture_output=True,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                raise RuntimeError("当前 Node.js 版本过低。请用合流桌面版内置环境，或在源码环境切换到受支持的 Node.js。")
        report = json.loads(result.stdout.decode("utf8"))
        if script in ("verify_finance_ui.cjs", "verify_resource_ui.cjs", "verify_registry_ui.cjs", "verify_exchange_ui.cjs") and result.returncode == 1 and isinstance(report, dict) and report.get("error"):
            return {"passed": False, "error": str(report["error"])[:160]}
        if (not isinstance(report, dict) or report.get("error") or result.returncode not in (0, 1)
                or report.get("passed") is not (result.returncode == 0)):
            raise ValueError
    except subprocess.TimeoutExpired:
        raise ValueError("浏览器验收超过 180 秒，未签收。请检查交互用例。") from None
    except (OSError, ValueError):
        raise ValueError("未取得完整的浏览器报告。请检查 Microsoft Edge、验收组件和交付清单。") from None
    return report


def examine(state, payload):
    with tempfile.TemporaryDirectory(prefix="heliu-check-") as directory, \
            zipfile.ZipFile(io.BytesIO(payload)) as archive:
        entries = archive.infolist()
        if len(entries) > 1024 or sum(e.file_size for e in entries) > 64 * 1024 * 1024:
            raise ValueError("交付包过大，未执行浏览器实测。")
        for entry in entries:
            if not re.fullmatch(r"MANIFEST\.sha256|(?:solution|artifacts)/[a-zA-Z0-9_-][a-zA-Z0-9._-]*",
                                entry.filename):
                raise ValueError("交付清单包含无效路径。")
            path = Path(directory) / entry.filename
            path.parent.mkdir(exist_ok=True)
            with path.open("xb") as output:
                output.write(archive.read(entry))
        digest = sha256(archive.read("MANIFEST.sha256")).hexdigest()
        report = run_script("verify_delivery_browser.cjs", directory)
        evidence = evaluate_report(state, report, digest)
        evidence.update(checked_at=utcnow(), package_sha256=sha256(payload).hexdigest(), report=report)
        return evidence
