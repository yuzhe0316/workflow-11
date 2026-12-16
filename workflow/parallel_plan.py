"""Shared read-only task scheduling for the desktop and local CLI."""
import re


# Relative to the root of a checked-out deliverable, as in whitebox.handlers.coding.
BOARD_FILES = {
    "T1": ["reqboard/core.py", "spec.json"],
    "T2": ["reqboard/cli.py", "reqboard/__init__.py", "README.md"],
    "T3": ["tests/test_core.py"], "T4": ["tests/test_api.py"], "T5": ["tests/test_e2e.py"],
}


def scope_path(value):
    if not isinstance(value, str) or not value or re.search(r'[<>:"|?*\x00-\x1f]', value):
        raise ValueError("写入范围需要明确的仓库相对路径。")
    parts = value.replace("\\", "/").rstrip("/").split("/")
    if any(not p or p.endswith((" ", ".")) or p.casefold() == ".git" for p in parts):
        raise ValueError("写入范围不能包含绝对路径、目录跳转或 .git。")
    return "/".join(parts)


def contains(scope, path):
    return path == scope or path.startswith(scope + "/")


def conflicts(left, right):
    if left["role"] == right["role"]:
        return True
    for a in left["write_scope"]:
        for b in right["write_scope"]:
            a, b = a.casefold(), b.casefold()
            if contains(a, b) or contains(b, a):
                return True
    return False


def plan(run, extra):
    raw = run.get("work_plan") or (run.get("plan") or {}).get("tasks") or []
    if not raw:
        raise ValueError("尚未生成任务，请先完成项目编排。")
    tasks = {}
    for item in raw:
        key = item.get("id") or item.get("task_id")
        if not isinstance(key, str) or not key or key in tasks:
            raise ValueError("任务编号为空或重复。")
        scope = item.get("write_scope")
        source = "write_scope"
        if scope is None and item.get("path"):
            scope, source = [item["path"]], "path"
        if scope is None and run.get("flow") == "whitebox" and run.get("variant", "cli") in ("cli", "web"):
            scope, source = BOARD_FILES.get(key, []), "template"
            if key == "T2" and run.get("variant") == "web":
                scope = [*scope, "index.html"]
        if scope is None:
            scope, source = [], "unspecified"
        deps = item.get("depends_on", [])
        if not isinstance(scope, list) or not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            raise ValueError(f"{key} 的依赖或写入范围格式无效。")
        tasks[key] = {"id": key, "role": item.get("role") or item.get("kind") or key,
                      "title": item.get("title"), "depends_on": deps,
                      "write_scope": [scope_path(v) for v in scope], "source": source}
    for assignment in extra:
        key, _, path = assignment.partition("=")
        if key not in tasks or tasks[key]["source"] not in ("unspecified", "user"):
            raise ValueError("只能为没有声明范围的任务补充 --scope 任务编号=路径。")
        tasks[key]["write_scope"].append(scope_path(path))
        tasks[key]["source"] = "user"

    waves, done = [], set()
    while len(done) < len(tasks):
        wave = []
        for key, task in tasks.items():
            if key in done or not done.issuperset(task["depends_on"]):
                continue
            if not any(conflicts(task, tasks[other]) for other in wave):
                wave.append(key)
        if not wave:
            raise ValueError("任务存在循环依赖或缺失前置任务。")
        waves.append(wave)
        done.update(wave)
    return {"version": run["version"], "waves": waves, "tasks": tasks}
