"""Build a portable x64 Windows app. Only distributable source files enter the archive."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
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


def checked(source, override):
    url, expected = source
    path = override or CACHE / url.split("/")[-1]
    if not override and not path.exists():
        CACHE.mkdir(exist_ok=True)
        with urllib.request.urlopen(url, timeout=90) as response, path.open("xb") as out:
            shutil.copyfileobj(response, out)
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")
    return path


def runtime(path, target, skip):
    with zipfile.ZipFile(path) as package:
        for file in package.infolist():
            if file.filename not in skip:
                package.extract(file, target)


def build(args):
    electron = checked(ELECTRON, args.electron)
    python = checked(PYTHON, args.python_zip)
    application = PRODUCT / "resources" / "app"
    backend = application / "backend"
    if PRODUCT.exists() and not (PRODUCT / ".heliu-build").is_file():
        raise ValueError("Choose a clean build folder. The target contains unrelated files.")
    PRODUCT.mkdir(parents=True, exist_ok=True)
    (PRODUCT / ".heliu-build").write_text("Heliu Windows x64\n", encoding="ascii")
    if not (PRODUCT / "Heliu.exe").exists() or args.runtime:
        runtime(electron, PRODUCT, {"resources/default_app.asar"})
        (PRODUCT / "electron.exe").replace(PRODUCT / "Heliu.exe")
        # The delivery checks run Python -m in fresh solution folders. Let Python
        # resolve that working directory. Electron pins PYTHONHOME and disables user site.
        runtime(python, PRODUCT / "resources" / "python", {"python313._pth"})
    application.mkdir(parents=True, exist_ok=True)
    for name in ("main.cjs", "package.json", "heliu.ico"):
        shutil.copyfile(ROOT / "desktop" / name, application / name)
    files = [ROOT / "app.py", ROOT / "workflow/report-template.docx", ROOT / "workflow/whitebox/board.html"]
    for folder, exts in (("config", {".json"}), ("workflow", {".py"}), ("workflow_runtime", {".py"}),
                         ("frontend", {".html", ".css", ".js", ".svg"})):
        files += [p for p in (ROOT / folder).rglob("*") if p.suffix in exts and p.is_file()]
    for source in files:
        if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
            raise ValueError(f"Unexpected source {source.name}")
        dest = backend / source.relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
    print("Built", PRODUCT, flush=True)
    if args.no_zip:
        return
    archive = DIST / "Heliu-win32-x64.zip"
    expected = {backend / p.relative_to(ROOT) for p in files}
    expected.update(application / name for name in ("main.cjs", "package.json", "heliu.ico"))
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


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--electron", type=Path)
    cli.add_argument("--python-zip", type=Path)
    cli.add_argument("--runtime", action="store_true", help="Refresh the embedded runtimes")
    cli.add_argument("--no-zip", action="store_true", help="Build only the application folder")
    build(cli.parse_args())
