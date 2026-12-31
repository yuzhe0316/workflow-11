"""Build a portable x64 Windows app. Only distributable source files enter the archive."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".desktop-cache"
DIST = ROOT / "dist"
PRODUCT = DIST / "Heliu-win32-x64"
ELECTRON = ("https://github.com/electron/electron/releases/download/v44.11.1/electron-v44.11.1-win32-x64.zip",
            "54baa4732de5bee3f537f1a803c2554cf033cc5ce895e5c65f906fdb6b67f561")
PYTHON = ("https://www.python.org/ftp/python/3.13.13/python-3.13.13-embed-amd64.zip",
          "8766a8775746235e23cf5aee5027ab1060bb981d93110577adcf3508aa0cbd55")


def checksum(path):
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def checked(source, override):
    url, expected = source
    path = override or CACHE / url.split("/")[-1]
    if path.is_file() and checksum(path) == expected:
        return path
    if override:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")
    CACHE.mkdir(exist_ok=True)
    print("正在准备运行环境", path.name, flush=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        partial = Path(tmp) / path.name
        with urllib.request.urlopen(url, timeout=90) as response, partial.open("xb") as out:
            shutil.copyfileobj(response, out)
        if checksum(partial) != expected:
            raise ValueError(f"Unexpected SHA-256 for {path.name}")
        partial.replace(path)
    return path


def runtime(path, target, skip):
    with zipfile.ZipFile(path) as package:
        for file in package.infolist():
            if file.filename not in skip:
                package.extract(file, target)


def sync_application():
    """Use the same allowlist for one-click source launches and release builds."""
    application = PRODUCT / "resources" / "app"
    backend = application / "backend"
    copies = {ROOT / "desktop" / n: application / n for n in ("main.cjs", "package.json", "heliu.ico")}
    files = [ROOT / "app.py", ROOT / "workflow/report-template.docx", ROOT / "workflow/whitebox/board.html"]
    for folder, exts in (("config", {".json"}), ("workflow", {".py"}), ("workflow_runtime", {".py"}),
                         ("frontend", {".html", ".css", ".js", ".svg", ".png"})):
        files += [p for p in (ROOT / folder).rglob("*") if p.suffix in exts and p.is_file()
                  and not {"academic", "academic_template", "academic.py"}.intersection(p.relative_to(ROOT).parts)]
    files.extend(ROOT / "workflow/finance_v2" / name for name in ("index.html", "app.js"))
    files.extend(ROOT / "workflow/finance_login" / name for name in ("index.html", "app.js", "login.css"))
    copies.update({f: backend / f.relative_to(ROOT) for f in files})
    for source, dest in copies.items():
        if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
            raise ValueError(f"Unexpected source {source.name}")
        if dest.is_symlink() or not dest.resolve().is_relative_to(PRODUCT.resolve()):
            raise ValueError(f"Unexpected target {dest.name}")
        if dest.is_file() and dest.read_bytes() == source.read_bytes():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False, suffix=".tmp") as out:
            out.write(source.read_bytes())
        Path(out.name).replace(dest)
    if __package__:
        from .browser_runtime import sync_browser_runtime
    else:
        from browser_runtime import sync_browser_runtime
    expected = set(copies.values())
    expected.update(sync_browser_runtime(backend))
    return expected


def runtime_ready():
    return all((PRODUCT / name).is_file() for name in (
        "Heliu.exe", "resources/python/python.exe", "resources/python/pythonw.exe",
        "resources/python/python313.zip", "resources/python/python313.dll", "icudtl.dat"))


def build(args):
    if os.name != "nt":
        raise RuntimeError("请在 Windows 上构建 Windows 桌面版，以便嵌入并校验应用图标。")
    if __package__:
        from .windows_icon import icon_matches, install_executable
    else:
        from windows_icon import icon_matches, install_executable
    if PRODUCT.exists() and not (PRODUCT / ".heliu-build").is_file():
        raise ValueError("Choose a clean build folder. The target contains unrelated files.")
    refresh = args.runtime or not runtime_ready()
    exe = PRODUCT / "Heliu.exe"
    icon = (ROOT / "desktop/heliu.ico").read_bytes()
    # Old builds used a renamed stock Electron binary. Check the actual resources
    # even if the sidecar ICO is already current. Never rewrite on an ordinary launch.
    rebuild_exe = refresh or not args.no_zip or not icon_matches(exe, icon)
    if rebuild_exe:
        electron = checked(ELECTRON, args.electron)
    if refresh or not args.no_zip:
        python = checked(PYTHON, args.python_zip)
    if refresh:
        PRODUCT.mkdir(parents=True, exist_ok=True)
        (PRODUCT / ".heliu-build").write_text("Heliu Windows x64\n", encoding="ascii")
    if rebuild_exe:
        install_executable(electron, exe, icon)
    if refresh:
        runtime(electron, PRODUCT, {"resources/default_app.asar", "electron.exe"})
        # The Python child resolves the backend from its working directory.
        runtime(python, PRODUCT / "resources" / "python", {"python313._pth"})
    expected = sync_application()
    print("Built", PRODUCT, flush=True)
    if args.no_zip:
        return
    version = json.loads((ROOT / "desktop/package.json").read_text(encoding="utf-8"))["version"]
    from workflow.release_info import build_metadata, render_download_guide, validate_release_tag
    if args.release_tag:
        validate_release_tag(version, args.release_tag)
    archive = DIST / f"Heliu-{version}-win32-x64.zip"
    with zipfile.ZipFile(electron) as js, zipfile.ZipFile(python) as py:
        expected.update(PRODUCT / entry.filename for entry in js.infolist() if not entry.is_dir()
                        and entry.filename not in {"electron.exe", "resources/default_app.asar"})
        expected.add(PRODUCT / "Heliu.exe")
        expected.update(PRODUCT / "resources/python" / entry.filename for entry in py.infolist()
                        if not entry.is_dir() and entry.filename != "python313._pth")
    temporary = archive.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as out:
        for p in sorted(PRODUCT.rglob("*")):
            if not p.is_file() or p.name == ".heliu-build" or "__pycache__" in p.parts:
                continue
            if p not in expected or not p.resolve().is_relative_to(PRODUCT.resolve()):
                raise ValueError(f"Unexpected release file {p.name}")
            expected.remove(p)
            if p.is_symlink() or p.suffix in {".db", ".sqlite3", ".log", ".pyc"} or p.name.startswith(".env"):
                raise ValueError(f"Not a release asset: {p.name}")
            out.write(p, p.relative_to(DIST))
    if expected:
        raise ValueError(f"Missing release file {next(iter(expected)).name}")
    temporary.replace(archive)
    print("Portable ZIP", archive, archive.stat().st_size)
    meta = build_metadata(ROOT, declared_tag=args.release_tag)
    (DIST / "release-manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (DIST / "DOWNLOAD.md").write_text(render_download_guide(meta), encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--electron", type=Path)
    cli.add_argument("--python-zip", type=Path)
    cli.add_argument("--runtime", action="store_true", help="Refresh the embedded runtimes")
    cli.add_argument("--no-zip", action="store_true", help="Build only the application folder")
    cli.add_argument("--release-tag", type=str, help="Declared release tag; blocks if older than package version")
    build(cli.parse_args())
