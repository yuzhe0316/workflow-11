"""A02 & A03 & A04 support: explicit workspace selection, upgrade backup/restore, and crash summary.

- A02: Detects conflicts when both a portable sibling workspace and user-profile workspace exist,
  lists project/run counts and latest update time for user selection, persists choice in
  workspace-choice.json, and never auto-switches on restart.
- A03: Creates SHA-256 verified backups of projects, versions, attachment references, budget
  records, pending requests, and whitebox delivery packages; supports rollback/recovery when
  an upgrade migration is interrupted mid-way.
- A04: Sanitizes backend crash summaries (redacting secrets and local paths) so reconnect
  restores context cleanly without leaking sensitive info.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ==============================================================================
# A02: Workspace Inspection, Conflict Detection & Persisted Selection
# ==============================================================================
def inspect_workspace_db(db_path: Path) -> dict:
    """Read-only inspection of a Heliu SQLite workspace database."""
    path = Path(db_path).resolve()
    info = {
        "path": str(path),
        "data_dir": str(path.parent),
        "exists": path.is_file(),
        "size_bytes": path.stat().st_size if path.is_file() else 0,
        "run_count": 0,
        "project_count": 0,
        "latest_updated_at": None,
        "pending_requests": 0,
        "valid": False,
    }
    if not path.is_file() or info["size_bytes"] == 0:
        return info
    try:
        uri = path.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "runs" not in tables:
                return info
            info["valid"] = True
            row = conn.execute("SELECT COUNT(*), MAX(updated_at) FROM runs").fetchone()
            info["run_count"] = int(row[0] or 0)
            info["latest_updated_at"] = row[1]
            # Count distinct projects (by budget_parent/root or run id)
            if "request_families" in tables:
                fam_rows = conn.execute("SELECT run_id, family FROM request_families").fetchall()
                fam_map = {r: f for r, f in fam_rows}
            else:
                fam_map = {}
            run_ids = [r[0] for r in conn.execute("SELECT id FROM runs").fetchall()]
            roots = {fam_map.get(rid, rid) for rid in run_ids}
            info["project_count"] = len(roots)
            if "model_requests" in tables:
                pending_row = conn.execute(
                    "SELECT COUNT(*) FROM model_requests WHERE state IN ('started', 'pending')"
                ).fetchone()
                info["pending_requests"] = int(pending_row[0] or 0)
    except sqlite3.Error:
        info["valid"] = False
    if not info["latest_updated_at"] and path.is_file():
        info["latest_updated_at"] = datetime.fromtimestamp(
            path.stat().st_mtime, tz=timezone.utc
        ).isoformat(timespec="seconds")
    return info


def load_workspace_choice(config_path: Path) -> dict | None:
    path = Path(config_path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    selected = data.get("selected")
    if not isinstance(selected, str) or not selected.strip():
        return None
    return {
        "selected": str(Path(selected).resolve()),
        "kind": data.get("kind") or "custom",
        "chosen_at": data.get("chosen_at"),
    }


def save_workspace_choice(config_path: Path, selected_db: Path, *, kind: str = "custom") -> dict:
    path = Path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "selected": str(Path(selected_db).resolve()),
        "kind": kind,
        "chosen_at": _utcnow(),
    }
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8", suffix=".tmp") as tmp:
        json.dump(record, tmp, ensure_ascii=False, indent=2)
        tmp_name = tmp.name
    Path(tmp_name).replace(path)
    return record


def resolve_workspace(portable_db: Path, user_db: Path, config_path: Path) -> dict:
    """Resolve active workspace explicitly without silent auto-switching.

    - If both portable_db and user_db exist and no saved choice exists, returns conflict=True
      with both candidates (including project_count and latest_updated_at) so UI/user chooses.
    - Once a choice is persisted in config_path, always keeps that chosen DB across restarts
      (never auto-switches even if the other DB is newer or has more runs).
    """
    p_info = inspect_workspace_db(portable_db)
    p_info["kind"] = "portable"
    p_info["label"] = "程序目录工作区（便携库）"
    u_info = inspect_workspace_db(user_db)
    u_info["kind"] = "user"
    u_info["label"] = "用户目录工作区（本机默认库）"

    same_file = p_info["path"].lower() == u_info["path"].lower()
    candidates = [p_info] if same_file else [p_info, u_info]
    existing = [c for c in candidates if c["exists"] and c["size_bytes"] > 0]

    saved = load_workspace_choice(config_path)
    if saved:
        chosen_path = saved["selected"]
        if Path(chosen_path).is_file():
            matched = next((c for c in candidates if c["path"].lower() == chosen_path.lower()), None)
            return {
                "conflict": False,
                "locked": True,
                "selected": chosen_path,
                "selected_kind": (matched or {}).get("kind", saved.get("kind", "custom")),
                "chosen_at": saved.get("chosen_at"),
                "candidates": candidates,
                "reason": "沿用已确认的工作区选择，重启不自动切库。",
            }

    if len(existing) >= 2:
        return {
            "conflict": True,
            "locked": False,
            "selected": None,
            "selected_kind": None,
            "chosen_at": None,
            "candidates": existing,
            "reason": "检测到程序目录与用户目录均存在项目库，请明确选择本次使用的工作区。",
        }

    if len(existing) == 1:
        sole = existing[0]
        return {
            "conflict": False,
            "locked": False,
            "selected": sole["path"],
            "selected_kind": sole["kind"],
            "chosen_at": None,
            "candidates": candidates,
            "reason": "仅发现单一有效工作区。",
        }

    return {
        "conflict": False,
        "locked": False,
        "selected": u_info["path"],
        "selected_kind": "user",
        "chosen_at": None,
        "candidates": candidates,
        "reason": "尚未创建项目库，默认使用用户目录工作区。",
    }


# ==============================================================================
# A03: Transactional Upgrade Backup & Interrupted-Migration Restore
# ==============================================================================
BACKUP_ITEMS = (
    "workflow.sqlite3",
    "controls.sqlite3",
    "preferences.json",
    "workspace-choice.json",
    "journal",
    "whitebox",
)


def _db_inventory(db_path: Path) -> dict:
    """Extract verifiable inventory of projects, versions, attachments, budget, and pending requests."""
    inv = {
        "runs": {},
        "version_lineages": {},
        "attachment_refs": {},
        "request_families": {},
        "model_requests": {},
        "pending_request_ids": [],
        "packages": {},
    }
    if not db_path.is_file():
        return inv
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "runs" in tables:
            for rid, ver, updated, snap_raw in conn.execute(
                "SELECT id, version, updated_at, snapshot FROM runs ORDER BY id"
            ).fetchall():
                inv["runs"][rid] = {"version": ver, "updated_at": updated}
                try:
                    snap = json.loads(snap_raw)
                except ValueError:
                    snap = {}
                if snap.get("budget_parent") or snap.get("lineage"):
                    inv["version_lineages"][rid] = {
                        "parent": snap.get("budget_parent"),
                        "lineage": snap.get("lineage"),
                    }
                atts = snap.get("attachments") or []
                if atts:
                    inv["attachment_refs"][rid] = atts
                pkg = snap.get("package") or {}
                if pkg.get("path") and pkg.get("sha256"):
                    inv["packages"][rid] = {
                        "path": pkg["path"],
                        "sha256": pkg["sha256"],
                        "filename": pkg.get("filename"),
                    }
        if "request_families" in tables:
            for rid, fam, cap, lim in conn.execute(
                "SELECT run_id, family, cap, limits FROM request_families ORDER BY run_id"
            ).fetchall():
                inv["request_families"][rid] = {"family": fam, "cap": cap, "limits": lim}
        if "model_requests" in tables:
            for req_id, rid, node_id, role, state, started_at in conn.execute(
                "SELECT id, run_id, node_id, role, state, started_at FROM model_requests ORDER BY id"
            ).fetchall():
                inv["model_requests"][req_id] = {
                    "run_id": rid,
                    "node_id": node_id,
                    "role": role,
                    "state": state,
                    "started_at": started_at,
                }
                if state in ("started", "pending"):
                    inv["pending_request_ids"].append(req_id)
    return inv


def create_upgrade_backup(data_dir: Path, backup_root: Path, *, label: str = "upgrade") -> dict:
    """Create a complete, SHA-256 verified backup of projects, versions, attachments, budget, and zips."""
    src_dir = Path(data_dir).resolve()
    dst_root = Path(backup_root).resolve()
    dst_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    safe_label = re.sub(r"[^A-Za-z0-9._-]+", "-", label).strip("-") or "upgrade"
    backup_dir = dst_root / f"backup-{safe_label}-{stamp}"
    staging = dst_root / f".staging-{safe_label}-{stamp}"
    staging.mkdir(parents=True, exist_ok=True)

    files_manifest = {}
    try:
        # 1. Online SQLite backup for workflow.sqlite3 and controls.sqlite3 (safe even in WAL mode)
        for db_name in ("workflow.sqlite3", "controls.sqlite3"):
            src_db = src_dir / db_name
            if src_db.is_file():
                dst_db = staging / db_name
                with closing(sqlite3.connect(src_db.as_uri() + "?mode=ro", uri=True, timeout=10)) as sconn, \
                        closing(sqlite3.connect(dst_db)) as dconn:
                    sconn.backup(dconn)
                files_manifest[db_name] = {
                    "size": dst_db.stat().st_size,
                    "sha256": _sha256_file(dst_db),
                }

        # 2. Config JSON files & directories (journal, whitebox with all ZIP deliveries)
        for item in ("preferences.json", "workspace-choice.json", "journal", "whitebox"):
            src_p = src_dir / item
            if not src_p.exists():
                continue
            dst_p = staging / item
            if src_p.is_file():
                shutil.copy2(src_p, dst_p)
                files_manifest[item] = {"size": dst_p.stat().st_size, "sha256": _sha256_file(dst_p)}
            elif src_p.is_dir():
                for f in sorted(src_p.rglob("*")):
                    if f.is_file() and not f.is_symlink():
                        rel = f.relative_to(src_dir).as_posix()
                        target = staging / rel
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, target)
                        files_manifest[rel] = {"size": target.stat().st_size, "sha256": _sha256_file(target)}

        inventory = _db_inventory(staging / "workflow.sqlite3")
        manifest = {
            "format_version": 1,
            "created_at": _utcnow(),
            "label": safe_label,
            "source_dir": str(src_dir),
            "file_count": len(files_manifest),
            "files": files_manifest,
            "inventory": inventory,
        }
        (staging / "backup-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        staging.replace(backup_dir)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return {
        "backup_dir": str(backup_dir),
        "manifest_path": str(backup_dir / "backup-manifest.json"),
        "created_at": manifest["created_at"],
        "file_count": manifest["file_count"],
        "run_count": len(inventory["runs"]),
        "pending_request_ids": inventory["pending_request_ids"],
        "package_count": len(inventory["packages"]),
    }


def verify_workspace_integrity(data_dir: Path, manifest: dict, *, check_db_bytes: bool = True) -> dict:
    """Verify every backed-up file, version lineage, budget ledger, pending request, and delivery zip."""
    target = Path(data_dir).resolve()
    mismatches = []
    # 1. File-level SHA-256 check (WAL-mode live DBs may differ in raw bytes before checkpointing)
    for rel, meta in (manifest.get("files") or {}).items():
        fp = target / rel
        if not fp.is_file():
            mismatches.append(f"缺失文件：{rel}")
            continue
        if not check_db_bytes and rel in ("workflow.sqlite3", "controls.sqlite3"):
            continue
        if _sha256_file(fp) != meta["sha256"]:
            mismatches.append(f"文件摘要不一致：{rel}")

    # 2. SQLite integrity check
    db_file = target / "workflow.sqlite3"
    if db_file.is_file():
        try:
            with closing(sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
                chk = conn.execute("PRAGMA quick_check").fetchone()
                if not chk or chk[0] != "ok":
                    mismatches.append(f"数据库完整性检查失败：{chk}")
        except sqlite3.Error as exc:
            mismatches.append(f"数据库无法读取：{exc}")

    # 2. Logical SQLite inventory check
    actual_inv = _db_inventory(target / "workflow.sqlite3")
    expected_inv = manifest.get("inventory") or {}
    versions_ok = (
        actual_inv["runs"] == expected_inv.get("runs", {})
        and actual_inv["version_lineages"] == expected_inv.get("version_lineages", {})
    )
    budget_ok = (
        actual_inv["request_families"] == expected_inv.get("request_families", {})
        and actual_inv["model_requests"] == expected_inv.get("model_requests", {})
    )
    pending_ok = actual_inv["pending_request_ids"] == expected_inv.get("pending_request_ids", [])
    attachments_ok = actual_inv["attachment_refs"] == expected_inv.get("attachment_refs", {})

    packages_ok = True
    for rid, pkg in (expected_inv.get("packages") or {}).items():
        pkg_path = target / "whitebox" / rid / pkg["path"]
        if not pkg_path.is_file() or _sha256_file(pkg_path) != pkg["sha256"]:
            packages_ok = False
            mismatches.append(f"交付包校验失败：{rid}/{pkg['path']}")

    if not versions_ok:
        mismatches.append("历史版本或项目列表与备份不一致")
    if not budget_ok:
        mismatches.append("项目预算或调用账本与备份不一致")
    if not pending_ok:
        mismatches.append("未结请求列表与备份不一致")
    if not attachments_ok:
        mismatches.append("附件引用记录与备份不一致")

    return {
        "passed": len(mismatches) == 0,
        "versions_ok": versions_ok,
        "budget_ok": budget_ok,
        "pending_requests_ok": pending_ok,
        "attachments_ok": attachments_ok,
        "packages_ok": packages_ok,
        "mismatches": mismatches,
        "run_count": len(actual_inv["runs"]),
        "pending_request_ids": actual_inv["pending_request_ids"],
    }


def restore_upgrade_backup(
    backup_dir: Path,
    target_data_dir: Path,
    *,
    simulate_interrupt_after: int | None = None,
) -> dict:
    """Restore a verified backup transactionally, rolling back cleanly if interrupted mid-way."""
    src = Path(backup_dir).resolve()
    dst = Path(target_data_dir).resolve()
    manifest_path = src / "backup-manifest.json"
    if not manifest_path.is_file():
        raise ValueError("备份目录缺少 backup-manifest.json，已拒绝恢复。")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    # Pre-verify backup integrity before touching destination
    precheck = verify_workspace_integrity(src, manifest)
    if not precheck["passed"]:
        raise ValueError("备份本身不完整，已拒绝恢复：" + "；".join(precheck["mismatches"][:3]))

    dst.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    stage = dst.parent / f".restore-stage-{stamp}"
    rollback = dst.parent / f".restore-rollback-{stamp}"
    stage.mkdir(parents=True, exist_ok=True)
    rollback.mkdir(parents=True, exist_ok=True)

    copied = 0
    try:
        # Step 1: Copy all backed-up files into stage first (with optional fault injection)
        for rel in sorted((manifest.get("files") or {}).keys()):
            if simulate_interrupt_after is not None and copied >= simulate_interrupt_after:
                raise InterruptedError(f"模拟迁移中断（已复制 {copied} 个文件）")
            out_file = stage / rel
            out_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, out_file)
            copied += 1

        # Step 2: Move existing managed items out to rollback (removing stale WAL/SHM sidecars too)
        managed_roots = set(BACKUP_ITEMS) | {
            "workflow.sqlite3-wal", "workflow.sqlite3-shm",
            "controls.sqlite3-wal", "controls.sqlite3-shm",
        }
        for name in managed_roots:
            existing = dst / name
            if existing.exists():
                shutil.move(str(existing), str(rollback / name))

        # Step 3: Move verified staged items into target
        for item in list(stage.iterdir()):
            shutil.move(str(item), str(dst / item.name))

        verification = verify_workspace_integrity(dst, manifest)
        if not verification["passed"]:
            raise RuntimeError("恢复后校验未通过：" + "；".join(verification["mismatches"][:3]))
        shutil.rmtree(rollback, ignore_errors=True)
        shutil.rmtree(stage, ignore_errors=True)
        return {
            "restored": True,
            "backup_dir": str(src),
            "target_dir": str(dst),
            "verification": verification,
        }
    except Exception:
        # Rollback: if anything was moved into rollback, put it back cleanly
        if any(rollback.iterdir()):
            for name in BACKUP_ITEMS:
                cur = dst / name
                if cur.exists():
                    if cur.is_dir():
                        shutil.rmtree(cur, ignore_errors=True)
                    else:
                        cur.unlink(missing_ok=True)
            for item in list(rollback.iterdir()):
                shutil.move(str(item), str(dst / item.name))
        shutil.rmtree(rollback, ignore_errors=True)
        shutil.rmtree(stage, ignore_errors=True)
        raise


def list_upgrade_backups(backup_root: Path) -> list[dict]:
    root = Path(backup_root)
    if not root.is_dir():
        return []
    out = []
    for sub in sorted(root.iterdir(), reverse=True):
        mf = sub / "backup-manifest.json"
        if sub.is_dir() and mf.is_file():
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
            except ValueError:
                continue
            inv = data.get("inventory") or {}
            out.append({
                "backup_dir": str(sub),
                "name": sub.name,
                "label": data.get("label"),
                "created_at": data.get("created_at"),
                "file_count": data.get("file_count", 0),
                "run_count": len(inv.get("runs") or {}),
                "pending_request_ids": inv.get("pending_request_ids") or [],
            })
    return out


# ==============================================================================
# A04: Sanitized Crash Summary Storage (Redacts Secrets & User Paths)
# ==============================================================================
_SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._-]{12,}|api[_-]?key\s*[:=]\s*[^\s,;]+|[a-f0-9]{48,})",
    re.IGNORECASE,
)
_WIN_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s\"'<>|]+")
_UNIX_HOME_RE = re.compile(r"/(?:Users|home)/[^\s\"'<>|]+")


def sanitize_error_summary(raw_text: str, *, max_len: int = 400) -> str:
    """Strip credentials, tokens, and personal filesystem paths from crash logs."""
    text = str(raw_text or "").strip()
    if not text:
        return "本机服务意外中断，已触发原地重连恢复。"
    text = _SECRET_RE.sub("[已脱敏凭据]", text)
    text = _WIN_PATH_RE.sub("[本机路径]", text)
    text = _UNIX_HOME_RE.sub("[本机路径]", text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    summary = " | ".join(lines[-4:])
    return summary[:max_len]


def record_crash_summary(data_dir: Path, exit_code: int | None, raw_stderr: str, *, route: str = "") -> dict:
    path = Path(data_dir) / "last-crash.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "occurred_at": _utcnow(),
        "exit_code": exit_code,
        "summary": sanitize_error_summary(raw_stderr),
        "route": route[:240] if isinstance(route, str) else "",
        "acknowledged": False,
    }
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def read_crash_summary(data_dir: Path) -> dict | None:
    path = Path(data_dir) / "last-crash.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
