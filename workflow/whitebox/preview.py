"""Read-only snapshots of registered source files, separate from release packages."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import stat
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import custom, finance, nodes, delivery_store
from ..agent_handoff import _check_text


_FILES = {"custom": tuple(custom.FILES.values()), "finance": tuple(finance.FILES),
          "resource": tuple(finance.FILES), "rest": ("backend/server.py", "backend/checks.py")}
_REASONS = {
    "receipt_pending": "模型请求回执尚未确认。请先核对服务商记录，避免重复调用。",
    "budget_exhausted": "本轮用量达到限制。请核对用量和剩余任务，再决定是否调整上限。",
    "stalled": "返修未取得新进展。请先补充复现步骤或调整方案，再重试。",
    "review_dispute": "补证后仍有阻塞项。请在合流查看审查意见，调整方案并重新验收。",
}
_STATES = {
    "failed": "当前节点执行失败或检查未通过。请在合流中查看节点检查，修复后再复验。",
    "cancelled": "运行已结束，后续检查未完成。请基于原方案创建新迭代并重新验收。",
    "waiting_human": "正在等待人工确认。请核对节点证据和未完成事项后再决定是否继续。",
    "ready": "后续验收尚未完成。请回到合流继续执行并查看检查结果。",
    "completed": "当前版本缺少通过的浏览器实测证据。请补充交互用例或修复失败项后复验。",
}


def _guide(state, variant):
    # Only use fixed labels. Even a title, check label or error may contain user data.
    stage = nodes.NODE_BY_ID.get(state.get("stage"))
    if not stage:
        raise ValueError("无法确认预览所在节点。")
    if variant in ("resource", "rest"):
        label = "接口与数据验证" if variant == "rest" else "前后端业务验证"
        usage = "进入 solution 目录，用 Python 3.11 或以上运行 python backend/server.py --port 0 --db preview.sqlite3。仅使用虚构数据。"
    elif variant == "finance":
        label = finance.TITLES[nodes.NODE_IDS.index(stage["id"])]
        usage = ("这是校园财务教学样板，仅使用虚构数据。审阅后可在隔离环境进入 `solution` 目录，"
                 "使用 Python 3.11 或更高版本执行 `python -I -B backend/server.py --port 0 --db preview.sqlite3`，"
                 "打开终端显示的本机地址。请勿录入真实财务数据。")
    else:
        label = {"api_test": "结构与语法检查", "e2e_test": "交互与验收审阅",
                 "release": "封存与完整性验证"}.get(stage["id"], stage["title"])
        usage = "请先审阅网页源码，再在隔离环境解压并打开 `solution/index.html`。请勿输入真实账号或密钥。"
    pause = (state.get("pause") or {}).get("reason")
    reason = _REASONS.get(pause, _STATES[state["status"]])
    return ("# 合流 · 未验收预览包\n\n"
            "本包未签收，仅供查看和排查问题。请勿作为正式交付或直接部署。\n\n"
            f"当前节点为 **{stage['code']} · {label}**。{reason}\n\n"
            f"{usage}\n\n"
            "`MANIFEST.sha256` 记录本说明与源码的文件摘要，仅用于核对文件完整性。"
            "导出预览不会通过门禁或改变项目状态。\n").encode()


def _read(workspace, name, record):
    """Check all components, then hash the same bytes that enter the ZIP."""
    path = workspace
    for part in ("", *name.split("/")):
        path = path / part
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("预览路径不能包含链接。")
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or path.resolve(strict=True) != workspace.resolve(strict=True) / name):
        raise ValueError("预览源码不是工作区内的独立文件。")
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("预览源码已更换。")
        data = stream.read(2 * 1024 * 1024 + 1)
    if not data.strip() or len(data) > 2 * 1024 * 1024:
        raise ValueError("预览源码为空或超过大小限制。")
    if not record.get("byte_exact"):
        data = data.replace(b"\r\n", b"\n")  # Match historical Windows artifact digests.
    if sha256(data).hexdigest() != record.get("sha256") or record.get("size", len(data)) != len(data):
        raise ValueError("预览源码与最新登记摘要不一致。")
    _check_text(data.decode("utf-8"))
    return data


def export(state, workspace: Path):
    """Return (ZIP bytes, download name) without running code or changing the run."""
    variant, status = state.get("variant"), state.get("status")
    if (variant not in _FILES or status not in _STATES or state.get("delivery_status") == "verified"
            or status == "completed" and state.get("delivery_status") != "preview"
            or not any(n.get("id") == "coding" and n.get("status") == "completed"
                       for n in state.get("nodes") or [])):
        raise ValueError("当前没有可导出的未验收源码。")
    # Repair writes append a new registration for the same path. Never fall back
    # to old revisions, workspace traversal, or a partially assembled project.
    latest = {r["path"]: r for r in state.get("artifacts") or [] if isinstance(r.get("path"), str)}
    files = {"PREVIEW.md": _guide(state, variant)}
    selected = _FILES[variant]
    if state.get("storage_schema") and variant != "custom":
        selected += (delivery_store.MARKER,)
    for item in selected:
        name = "solution/" + item
        record = latest.get(name, {})
        if record.get("kind") != "code" or record.get("node") not in ("coding", "api_test", "review"):
            raise ValueError("缺少完整的源码登记。")
        try:
            files[name] = _read(workspace, name, record)
        except (OSError, RuntimeError, UnicodeError):
            raise ValueError("预览源码缺失、不可读或格式无效。") from None
    files["MANIFEST.sha256"] = "".join(
        f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())
    ).encode()
    output = BytesIO()
    with ZipFile(output, "w") as package:
        for name, data in files.items():
            package.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return output.getvalue(), f"Heliu-{variant}-preview.zip"
