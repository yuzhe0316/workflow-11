"""One-time, local-only project snapshot for the Windows installer."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile


def skip_private(folder, names):
    return [name for name in names if name == "__pycache__" or name.startswith(".env")
            or name.endswith((".pyc", ".key", ".pem"))
            or (Path(folder) / name).is_symlink() or (Path(folder) / name).is_junction()]


def seed(source, dest):
    db = source / "workflow.sqlite3"
    if dest.exists() or not db.is_file():
        print("Existing desktop data or no source database. Skipped project copy.")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Stage locally, then publish once. Never merge into a live desktop workspace.
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix="initial-") as temp:
        stage = Path(temp) / "Data"
        stage.mkdir()
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as original, \
                closing(sqlite3.connect(stage / db.name)) as backup:
            original.backup(backup)
            if backup.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("Invalid project database")
            rows = backup.execute("SELECT id, snapshot FROM runs").fetchall()
            for run_id, raw in rows:
                if not re.fullmatch(r"wb-[0-9a-f]+", run_id):
                    continue
                run = json.loads(raw)
                folder = source / "whitebox" / run_id
                target = stage / "whitebox" / run_id
                if folder.is_dir():
                    if not folder.resolve().is_relative_to(source.resolve()):
                        raise ValueError("Cannot copy an external project folder")
                    shutil.copytree(folder, target, ignore=skip_private)
                package = run.get("package") or {}
                if package.get("verified"):
                    archive = (target / "dist" / package["filename"]).resolve()
                    if not archive.is_relative_to(target.resolve()):
                        raise ValueError("Unexpected package path")
                    with archive.open("rb") as stream:
                        if hashlib.file_digest(stream, "sha256").hexdigest() != package["sha256"]:
                            raise ValueError("Package checksum mismatch")
        stage.rename(dest)
        print(f"Copied {len(rows)} projects. Verified database and delivery archives.")


if __name__ == "__main__":
    seed(Path(sys.argv[1]), Path(sys.argv[2]))
