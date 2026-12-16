"""Preview task waves, create explicitly requested worktrees and audit their file scope."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from heliu import Client, CliError


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow import parallel_plan
from workflow.parallel_plan import contains


def plan(run, extra):
    try:
        return parallel_plan.plan(run, extra)
    except ValueError as error:
        raise CliError(str(error)) from None


def scope_path(value):
    try:
        return parallel_plan.scope_path(value)
    except ValueError as error:
        raise CliError(str(error)) from None


def git(root, *args, filters=(), allow_missing=False):
    # Ignore ambient repository redirection, suppress hook/filter helpers, network and lazy fetch.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    cmd = ["git", "--no-pager", "-C", str(root), "-c", f"core.hooksPath={os.devnull}",
           "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false", "-c", "protocol.allow=never"]
    for name in filters:
        for setting in ("smudge=", "clean=", "process=", "required=false"):
            cmd.extend(("-c", f"{name}.{setting}"))
    proc = subprocess.run([*cmd, *args], env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=120, shell=False)
    if proc.returncode and not (allow_missing and proc.returncode == 1):
        raise CliError(f"Git {args[0]} 失败。{proc.stderr.decode('utf8', 'replace')[:400]}")
    return proc.stdout.decode("utf8")


def filter_names(root):
    keys = git(root, "config", "--null", "--name-only", "--get-regexp",
               r"^filter\..*\.(clean|smudge|process|required)$", allow_missing=True)
    return {key.rsplit(".", 1)[0] for key in keys.split("\0") if key}


def destination(repo, run, task, kernel):
    payload = json.dumps([str(repo), kernel, run, task], ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(payload.encode()).hexdigest()[:16]
    slug = re.sub("[^a-zA-Z0-9_-]+", "-", task["id"])[:24]
    name = f"heliu-{slug}-{digest}"
    home = Path.home().resolve()
    path = home / ".codex" / "worktrees" / name / repo.name
    if path.resolve() != path or path.is_relative_to(repo):
        raise CliError("目标工作树路径经过链接或位于源仓库内，已停止。")
    return path, f"codex/{name}-"


def audit(root, repo, prefix, scope):
    def common(path):
        return Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).resolve()

    if Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve() != root or common(root) != common(repo):
        raise CliError("目标路径不属于该仓库的工作树。")
    branch = git(root, "symbolic-ref", "--short", "HEAD").strip()
    match = re.fullmatch(re.escape(prefix) + r"([0-9a-f]{40}|[0-9a-f]{64})", branch)
    if not match:
        raise CliError("目标分支已变更，无法确认创建基线。")
    base = match.group(1)
    filters = filter_names(root)
    raw = git(root, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-status",
              "-z", base, "--", filters=filters).rstrip("\0").split("\0")
    changes = list(zip(raw[::2], raw[1::2]))
    others = git(root, "ls-files", "-z", "--others", "--exclude-standard", filters=filters)
    changes.extend(("?", path) for path in others.split("\0") if path)
    violations = [path for _, path in changes if not any(contains(s, path) for s in scope)]
    return {"branch": branch, "base": base, "changes": [{"status": s, "path": p} for s, p in changes],
            "out_of_scope": violations}


def execute(args):
    if not 1 <= args.port <= 65535 or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", args.run):
        raise CliError("请检查本机端口和运行编号。")
    endpoint = "/api/kernel/runs/" if args.kernel else "/api/runs/"
    run = Client(args.port).request(endpoint + args.run)
    if (run.get("id") or run.get("run_id")) != args.run:
        raise CliError("工作台返回的项目编号不匹配。")
    preview = plan(run, args.scope)
    if args.command == "plan":
        return preview
    if len(set(args.task)) != len(args.task) or any(key not in preview["tasks"] for key in args.task):
        raise CliError("任务编号无效或重复。")
    if args.command == "add" and not any(set(args.task) <= set(wave) for wave in preview["waves"]):
        raise CliError("一次只能创建同一个并行组中的工作树。")
    if not args.repo.is_absolute() or str(args.repo).startswith(("//", "\\\\")):
        raise CliError("--repo 需要本机 Git 仓库根目录的绝对路径。")
    repo = args.repo.resolve(strict=True)
    if not repo.name or Path(git(repo, "rev-parse", "--show-toplevel").strip()).resolve() != repo:
        raise CliError("指定目录必须为仓库根目录。")
    head = git(repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
        raise CliError("请先确认源仓库有有效的 HEAD 提交。")
    results = []
    for key in args.task:
        task = preview["tasks"][key]
        if not task["write_scope"]:
            raise CliError(f"{key} 没有文件写入范围。")
        path, prefix = destination(repo, args.run, task, args.kernel)
        item = {"task": key, "role": task["role"], "path": str(path), "write_scope": task["write_scope"]}
        if args.command == "report":
            item.update(audit(path, repo, prefix, task["write_scope"]))
        else:
            if os.path.lexists(path):
                raise CliError(f"工作树目标已存在，请先核查 {path}。")
            item.update(branch=prefix + head, base=head)
        results.append(item)
    apply = args.command == "add" and args.apply
    if apply:
        filters = filter_names(repo)
        created = []
        for item in results:
            try:
                git(repo, "worktree", "add", "--no-track", "-b", item["branch"], "--",
                    item["path"], head, filters=filters)
            except (CliError, OSError, subprocess.TimeoutExpired) as exc:
                raise CliError(f"{exc} 已确认创建 {created}，请用 git worktree list 核对，未自动清理。") from exc
            created.append(item["path"])
    return {"version": run["version"], "applied": apply, "worktrees": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description="合流 · Git 工作树并行规划和写入范围核对")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--kernel", action="store_true", help="从独立编排内核读取任务")
    cmds = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("plan", "预览并行组"), ("add", "预览或创建工作树"), ("report", "核对改动")):
        sub = cmds.add_parser(name, help=help_text, allow_abbrev=False)
        sub.add_argument("run", help="运行编号")
        sub.add_argument("--scope", action="append", default=[], help="为未声明范围的任务补充 任务编号=路径")
        if name in ("add", "report"):
            sub.add_argument("--repo", type=Path, required=True, help="可信本地仓库根目录的绝对路径")
            sub.add_argument("--task", action="append", required=True, help="任务编号，可重复指定")
        if name == "add":
            sub.add_argument("--apply", action="store_true", help="确认执行 git worktree add")
    args = parser.parse_args(argv)
    try:
        result = execute(args)
    except (CliError, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 4 if any(item.get("out_of_scope") for item in result.get("worktrees", [])) else 0


if __name__ == "__main__":
    sys.exit(main())
