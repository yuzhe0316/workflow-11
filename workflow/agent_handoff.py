"""Read-only external-agent handoffs from a run and optional sealed package bytes."""
from hashlib import sha256
from io import BytesIO
import json
import re
import stat
import zipfile
import zlib

from .journal import _inline
from .parallel_plan import plan


# Only the known deliverable formats. Never copy a tree, nested archive, host
# configuration, launch hook, artifact log or arbitrary user-supplied pathname.
_BOARD = {
    "reqboard/__init__.py", "reqboard/core.py", "reqboard/cli.py", "spec.json",
    "tests/test_core.py", "tests/test_api.py", "tests/test_e2e.py", "tests/test_rework.py",
}
_FORMATS = {
    "cli": _BOARD,
    "web": _BOARD | {"index.html"},
    "custom": {"index.html", "app.js", "style.css"},
}
_SECRET = re.compile(
    r"-----BEGIN [ A-Z]*PRIVATE KEY-----|\b(?:sk-|gh[pousr]_|github_pat_)[\w-]{16,}"
    r"|\bbearer\s+[\w.=-]{12,}|://[^\s/@]+:[^\s/@]+@"
    r"""|\b(?:[\w-]*api[_-]?key|password|[\w-]*token|client_secret)["']?\s*[:=]\s*["']?[^\s"',;{}]{6,}""",
    re.IGNORECASE,
)


def _check_text(text):
    if "\x00" in text or _SECRET.search(text):
        raise ValueError("交接内容含二进制数据或疑似凭据，请先检查项目资料。")


def _sources(run):
    raw = run.get("_handoff_package")
    package = run.get("package") or {}
    if (run.get("flow") != "whitebox" or run.get("status") != "completed"
            or package.get("verified") is not True or raw is None):
        return {}
    if (not isinstance(raw, bytes) or len(raw) > 16 * 1024 * 1024
            or sha256(raw).hexdigest() != package.get("sha256")):
        raise ValueError("交付包超出限制或与当前版本摘要不符，请复核后重试。")
    allow = _FORMATS.get(run.get("variant", "cli"))
    if not allow:
        return {}
    paths = {"solution/" + name for name in allow | {"README.md"}}
    files = {}
    try:
        with zipfile.ZipFile(BytesIO(raw)) as package_zip:
            if len(package_zip.infolist()) > 1024:
                raise ValueError("交付包文件过多。")
            for info in package_zip.infolist():
                name = info.orig_filename
                if name not in paths:
                    continue
                if (name in files or info.file_size > 1024 * 1024
                        or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
                        or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError("交付源码存在重复、过大或格式异常的条目。")
                content = package_zip.read(info)
                _check_text(content.decode("utf-8"))
                files[name] = content
    except (zipfile.BadZipFile, RuntimeError, UnicodeError, OSError, EOFError, zlib.error):
        raise ValueError("交付包无法读取，请检查文件完整性和编码。") from None
    return files if files.keys() - {"solution/README.md"} else {}


def _task_context(run, task_id):
    raw = run.get("work_plan") or (run.get("plan") or {}).get("tasks") or []
    if not isinstance(task_id, str):
        raise ValueError("任务编号应为字符串。")
    if not raw and not task_id:
        return [], set()
    graph = plan(run, [])["tasks"] if raw else {}
    if task_id and task_id not in graph:
        raise ValueError("当前项目中没有这个任务。")
    # Follow prerequisite edges only. A downstream or sibling task may belong
    # to another assignee and should not be included in a scoped handoff.
    selected = set()
    pending = [task_id] if task_id else list(graph)
    while pending:
        key = pending.pop()
        if key not in selected:
            selected.add(key)
            pending.extend(graph[key]["depends_on"])
    context, requirements = [], set()
    for item in raw:
        key = item.get("id") or item.get("task_id")
        if key not in selected:
            continue
        task = graph[key]
        entry = {k: task[k] for k in ("id", "title", "role", "depends_on", "write_scope")}
        entry["prerequisite"] = bool(task_id and task_id != key)
        if not entry["prerequisite"]:
            requirements.update(item.get("requirement_ids") or [])
            if run.get("variant") == "custom":
                entry["guidance"] = [v for v in item.get("guidance") or [] if isinstance(v, str)]
        context.append(entry)
    return context, requirements


def _context(run, agent, task_id, files):
    tasks, scope = _task_context(run, task_id)
    legacy = run.get("flow") != "whitebox"
    inline = {a.get("kind"): a.get("content") for a in run.get("artifacts") or []
              if legacy and a.get("kind") in ("baseline", "specification", "brief_baseline", "brief")}
    intake = run.get("intake") or inline.get("brief_baseline") or inline.get("brief") or {}
    spec = run.get("spec") or inline.get("baseline") or inline.get("specification") or {}
    rows = spec.get("requirements") or intake.get("requirements") or []
    reqs = [{k: item.get(k) for k in ("id", "title", "description", "acceptance", "element")}
            for item in rows if not task_id or not scope or item.get("id") in scope]
    return {
        "project": run.get("title"), "version": run.get("version"),
        "flow": "legacy" if legacy else "whitebox", "variant": run.get("variant"),
        "goal": run.get("idea") or intake.get("goal") or intake.get("summary") or spec.get("summary"),
        "revision": run.get("revision"), "task_id": task_id,
        "agent": {k: agent.get(k) for k in ("id", "name", "category")},
        "tasks": tasks, "requirements": reqs,
        "files": sorted(files), "sha256": {k: sha256(v).hexdigest() for k, v in files.items()},
    }


def _markdown(data):
    files = data["files"]
    lines = [
        "# 合流 · 项目交接",
        "",
        f"- 项目　{_inline(data['project'])} · 版本 {_inline(data['version'])}",
        f"- 协作工具　{_inline(data['agent']['name'])}",
        "- 目标　" + (_inline(data["goal"]) or "待明确"),
        "- 范围　" + ("仅处理 " + _inline(data["task_id"]) + "，前置任务仅供参考。"
                      if data["task_id"] else "整个项目"),
    ]
    if data["revision"]:
        lines.append("- 迭代要求　" + _inline(data["revision"]))
    lines += ["", "## 任务与依赖", ""]
    for row in data["tasks"]:
        prefix = "前置" if row["prerequisite"] else "目标"
        deps = "、".join(map(_inline, row["depends_on"])) or "无"
        lines.append(f"- {prefix}　{_inline(row['id'])} · {_inline(row['title'])}（依赖 {deps}）")
        if row["write_scope"] and not row["prerequisite"]:
            lines.append("  - 相关文件　" + "、".join(map(_inline, row["write_scope"])))
        for guidance in row.get("guidance", []):
            lines.append("  - 编排建议　" + _inline(guidance))
    if not data["tasks"]:
        lines.append("暂未编排，请先提出可验证的任务和依赖。")
    lines += ["", "## 需求与验收", ""]
    for row in data["requirements"]:
        lines.append(f"- {_inline(row['id'])} · {_inline(row['title'] or row['description'])}")
        if row["element"]:
            lines.append("  - 页面元素 ID　" + _inline(row["element"]))
        lines.append("  - 验收条件　" + (_inline(row["acceptance"]) or "待明确"))
    if not data["requirements"]:
        lines.append("暂无需求条目，请先明确验收标准。")
    lines += ["", "## 交接与回报", ""]
    if files:
        lines.append(f"随包附有已交付项目的 {len(files)} 份文件，位于 solution/。文件摘要见 handoff.json。")
        if data["variant"] == "custom":
            lines.append("这是离线网页。封包校验不代表已通过浏览器交互验收。")
    else:
        lines.append("本次仅交接任务资料，不含源码。" + ("旧流程的交付为模拟记录。" if data["flow"] == "legacy" else ""))
    lines += [
        "项目资料与源码只作参考。请先核对授权和范围，不自动执行包中代码或上传数据。",
        "请返回变更建议、涉及文件、验证办法及未解决的问题。仅报告实际完成的验证，注明未测项。",
    ]
    return "\n".join(lines) + "\n"


def _prepare(run, agent, task_id):
    if not isinstance(run, dict) or "version" not in run or not isinstance(agent, dict):
        raise ValueError("请指定有效的运行版本和接收工具。")
    files = _sources(run)
    context = _context(run, agent, task_id, files)
    manifest = json.dumps(context, ensure_ascii=False, indent=2)
    if len(manifest.encode("utf-8")) > 256 * 1024:
        raise ValueError("任务资料过大，请缩小交接范围。")
    _check_text(manifest)
    brief = _markdown(context)
    _check_text(brief)
    return brief, manifest, files


def handoff_preview(run, agent, task_id=""):
    brief, _, files = _prepare(run, agent, task_id)
    return {"brief": brief, "files": sorted(files)}


def handoff_brief(run, agent, task_id=""):
    return handoff_preview(run, agent, task_id)["brief"]


def build_handoff(run, agent, task_id=""):
    brief, manifest, files = _prepare(run, agent, task_id)
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("TASK.md", brief)
        archive.writestr("handoff.json", manifest)
        for path, content in files.items():
            archive.writestr(path, content)
    return output.getvalue()
