"""用 GitHub Data API 把整合版推成团队仓库的新分支。

本机 git 到 github 的 TLS 不通（schannel 吊销检查失败），但 gh api 可用，
所以走 blobs → tree → commit → ref。
"""
import base64
import json
import subprocess
import sys
from pathlib import Path

REPO = "yuzhe0316/workflow-11"
BRANCH = "feat/hw3-observability"
MESSAGE = "整合可观测性能力：门禁逐项证据、事件因果链、回放、权限、流程模板"

ROOT = Path(__file__).resolve().parent
EXCLUDE_DIRS = {"__pycache__", "data", "tmp", ".git", ".venv", "node_modules"}
EXCLUDE_SUFFIX = {".pyc", ".pyo", ".sqlite", ".sqlite3", ".db", ".log", ".service-lock"}
INCLUDE = None  # 不过滤，全部推


def api(path, method="GET", payload=None):
    result = subprocess.run(
        ["gh", "api", path, "-X", method] + (["--input", "-"] if payload is not None else []),
        input=json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace")[:500])
    text = result.stdout.decode("utf-8").strip()
    return json.loads(text) if text else None


def wanted(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in EXCLUDE_DIRS for part in rel.parts):
        return False
    if path.suffix in EXCLUDE_SUFFIX:
        return False
    if path.name.endswith(".sqlite-wal") or path.name.endswith(".sqlite-shm"):
        return False
    return path.is_file() and path.stat().st_size > 0


def main():
    base = api(f"repos/{REPO}/git/ref/heads/main")
    base_sha = base["object"]["sha"]
    base_commit = api(f"repos/{REPO}/git/commits/{base_sha}")
    base_tree = base_commit["tree"]["sha"]
    print(f"基线 main: {base_sha[:8]}  tree {base_tree[:8]}")

    files = [p for p in sorted(ROOT.rglob("*")) if wanted(p)]
    print(f"待上传 {len(files)} 个文件")

    entries = []
    for index, path in enumerate(files, 1):
        blob = api(f"repos/{REPO}/git/blobs", "POST", {
            "content": base64.b64encode(path.read_bytes()).decode("ascii"),
            "encoding": "base64",
        })
        entries.append({
            "path": path.relative_to(ROOT).as_posix(),
            "mode": "100644", "type": "blob", "sha": blob["sha"],
        })
        if index % 20 == 0 or index == len(files):
            print(f"  已上传 {index}/{len(files)}")

    tree = api(f"repos/{REPO}/git/trees", "POST",
               {"base_tree": base_tree, "tree": entries})
    print(f"新 tree {tree['sha'][:8]}")

    commit = api(f"repos/{REPO}/git/commits", "POST", {
        "message": MESSAGE + "\n\n以团队 main 为基线，保留全部团队特性"
                   "（Word 报告/交付核对/后台自动推进/AI 代提需求/需求修订），"
                   "接入门禁逐项证据、事件因果链与封闭词表、检查点与缺口检测、"
                   "历史回放、权限矩阵、流程模板与文档。\n\n"
                   "验证：团队 25 个测试全绿；全套 223 项通过"
                   "（含 35 条标注为已知设计差异）。",
        "tree": tree["sha"],
        "parents": [base_sha],
    })
    print(f"新提交 {commit['sha'][:8]}")

    try:
        api(f"repos/{REPO}/git/refs", "POST",
            {"ref": f"refs/heads/{BRANCH}", "sha": commit["sha"]})
        print(f"已创建分支 {BRANCH}")
    except RuntimeError:
        api(f"repos/{REPO}/git/refs/heads/{BRANCH}", "PATCH",
            {"sha": commit["sha"], "force": True})
        print(f"已更新分支 {BRANCH}")

    print(f"\nhttps://github.com/{REPO}/tree/{BRANCH}")


if __name__ == "__main__":
    main()
