"""A01: Single-source build metadata, release tag guard, and verified package manifest.

Every surface ("About", package manifest, download guide, and build scripts) reads from the
same build information derived from desktop/package.json. Stale release tags are rejected
before publishing, and when no matching release page exists yet, only locally verified
packages are exposed.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


def _parse_version_tuple(tag_or_version: str):
    match = SEMVER_RE.match((tag_or_version or "").strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def read_version(root: Path = ROOT) -> str:
    pkg = Path(root) / "desktop" / "package.json"
    data = json.loads(pkg.read_text(encoding="utf-8"))
    version = str(data.get("version") or "").strip()
    if not _parse_version_tuple(version):
        raise ValueError(f"desktop/package.json 中的版本号无效：{version!r}")
    return version


_HASH_CACHE: dict[tuple[str, int, int], str] = {}


def _sha256_file(path: Path) -> str:
    resolved = path.resolve()
    st = resolved.stat()
    key = (str(resolved), st.st_size, st.st_mtime_ns)
    cached = _HASH_CACHE.get(key)
    if cached is not None:
        return cached
    digest = sha256()
    with resolved.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    value = digest.hexdigest()
    _HASH_CACHE[key] = value
    return value


def _git_commit(root: Path = ROOT) -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(root), stderr=subprocess.DEVNULL, timeout=3,
        )
        return out.decode("utf-8", "replace").strip()
    except Exception:
        return "unknown"


def validate_release_tag(version: str, declared_tag: str | None, *, published_tags: list[str] | None = None) -> dict:
    """Validate that a declared release tag matches the current build version.

    Raises ValueError if declared_tag is older than or mismatched with version.
    When published_tags is given and does not contain a tag matching version,
    has_release_page is False so callers show only locally verified packages.
    """
    current_tuple = _parse_version_tuple(version)
    if current_tuple is None:
        raise ValueError(f"当前版本号无效：{version!r}")
    expected_tag = f"v{version}"
    if declared_tag is not None:
        clean = declared_tag.strip()
        declared_tuple = _parse_version_tuple(clean)
        if not clean or declared_tuple is None:
            raise ValueError(f"发布标签格式无效：{declared_tag!r}，应匹配 {expected_tag}。")
        if declared_tuple < current_tuple:
            raise ValueError(
                f"阻止发布：填写了旧版本标签 {clean}，低于当前构建版本 {version}（应为 {expected_tag}）。"
            )
        if clean.lstrip("v") != version:
            raise ValueError(
                f"阻止发布：发布标签 {clean} 与当前构建版本 {version} 不一致（应为 {expected_tag}）。"
            )
    published = [t.strip() for t in (published_tags or []) if isinstance(t, str) and t.strip()]
    matching = next((t for t in published if t.lstrip("v") == version), None)
    return {
        "version": version,
        "expected_tag": expected_tag,
        "declared_tag": declared_tag.strip() if isinstance(declared_tag, str) and declared_tag.strip() else None,
        "has_release_page": bool(matching),
        "published_tag": matching,
    }


def scan_verified_packages(root: Path = ROOT, version: str | None = None) -> list[dict]:
    """Return locally verified package archives matching the current build version."""
    root = Path(root)
    ver = version or read_version(root)
    verified = []
    # 1. Single portable zip in dist/
    dist_zip = root / "dist" / f"Heliu-{ver}-win32-x64.zip"
    if dist_zip.is_file() and dist_zip.stat().st_size > 0:
        verified.append({
            "kind": "portable_zip",
            "version": ver,
            "filename": dist_zip.name,
            "path": dist_zip.relative_to(root).as_posix(),
            "size": dist_zip.stat().st_size,
            "sha256": _sha256_file(dist_zip),
            "verified": True,
        })
    # 2. Split archive inside 送审/合流程序安装包/ matching current version
    split_dir = root / "送审" / "合流程序安装包"
    sums_file = split_dir / "SHA256SUMS.txt"
    if split_dir.is_dir() and sums_file.is_file():
        expected_map = {}
        for line in sums_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and len(parts[0]) == 64:
                expected_map[parts[1]] = parts[0].lower()
        target_name = f"Heliu-{ver}-win32-x64.zip"
        part_files = sorted(split_dir.glob(f"{target_name}.[0-9][0-9][0-9]"))
        if part_files and target_name in expected_map:
            parts_ok = True
            part_records = []
            for pf in part_files:
                actual = _sha256_file(pf)
                exp = expected_map.get(pf.name)
                ok = (exp is None) or (actual == exp)
                if not ok:
                    parts_ok = False
                part_records.append({
                    "filename": pf.name,
                    "size": pf.stat().st_size,
                    "sha256": actual,
                    "verified": ok,
                })
            if parts_ok:
                verified.append({
                    "kind": "split_zip",
                    "version": ver,
                    "filename": target_name,
                    "path": split_dir.relative_to(root).as_posix(),
                    "size": sum(p["size"] for p in part_records),
                    "sha256": expected_map[target_name],
                    "parts": part_records,
                    "verified": True,
                })
    return verified


def build_metadata(
    root: Path = ROOT,
    *,
    declared_tag: str | None = None,
    published_tags: list[str] | None = None,
    repo_url: str = "https://github.com/yuzhe0316/workflow-11",
) -> dict:
    """Single source of truth for About info, package manifest, and download instructions."""
    root = Path(root)
    version = read_version(root)
    tag_check = validate_release_tag(version, declared_tag, published_tags=published_tags)
    packages = scan_verified_packages(root, version)
    release_url = f"{repo_url.rstrip('/')}/releases/tag/{tag_check['published_tag']}" if tag_check["has_release_page"] else None
    return {
        "product": "合流 · Heliu",
        "version": version,
        "expected_tag": tag_check["expected_tag"],
        "commit": _git_commit(root),
        "has_release_page": tag_check["has_release_page"],
        "release_url": release_url,
        "verified_packages": packages,
        "about": {
            "name": "合流 · Heliu",
            "version": version,
            "commit": _git_commit(root),
            "release_tag": tag_check["published_tag"] or "未发布对应标签",
            "verified_package_count": len(packages),
        },
    }


def render_download_guide(meta: dict) -> str:
    """Generate human-readable download instructions directly from unified build metadata."""
    lines = [
        f"# 合流 · Heliu {meta['version']} 下载与核验说明",
        "",
        f"- **当前构建版本**：`{meta['version']}`（期望标签：`{meta['expected_tag']}`，源码提交：`{meta['commit']}`）",
    ]
    if meta.get("has_release_page") and meta.get("release_url"):
        lines.append(f"- **官方发布页**：{meta['release_url']}")
    else:
        lines.append("- **官方发布页**：当前版本尚未创建对应远端发布页，下方仅展示已核实的本地构建包（不指向旧版标签）。")
    lines.append("")
    packages = meta.get("verified_packages") or []
    if not packages:
        lines.append("当前构建版本尚无已核实的本地安装包，请执行 `python scripts/build_desktop.py` 构建后核验。")
    else:
        lines.append("## 已核实安装包清单")
        lines.append("")
        lines.append("| 类型 | 文件 | 大小 | SHA-256 |")
        lines.append("|---|---|---:|---|")
        for pkg in packages:
            size_mb = f"{pkg['size'] / (1024 * 1024):.2f} MB"
            lines.append(f"| `{pkg['kind']}` | `{pkg['path']}` | {size_mb} | `{pkg['sha256']}` |")
    return "\n".join(lines) + "\n"
