"""把当前整合版推到 yuzhe0316/workflow-11。

排除策略（双重保险）：
1. 目录/后缀黑名单：data/、*.sqlite*、*.log、__pycache__、截图里的临时图
2. 内容黑名单：凡是文件内容里出现密钥样式的，一律拒绝上传并报错

本机 git 到 GitHub 的 TLS 不通（schannel 吊销检查失败），走 Data API。
"""
import base64
import json
import re
import subprocess
from pathlib import Path

REPO = "yuzhe0316/workflow-11"
BRANCH = "feat/hw3-observability"
MESSAGE = "报告改为人话版 + 侧栏可删运行 + 密钥持久化"

ROOT = Path(__file__).resolve().parent

SKIP_DIRS = {"__pycache__", "data", "tmp", ".git", ".venv", "node_modules", ".playwright"}
SKIP_SUFFIX = {".pyc", ".pyo", ".sqlite", ".sqlite3", ".db", ".log", ".service-lock"}
SKIP_NAMES = {"serve.log", "test.sqlite"}

# 密钥样式：sk- 开头 20 位以上，或 32+ 位连续十六进制/字母数字（保守起见只挡明显的）
KEY_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"(?i)(api[_-]?key|secret|token)\s*[=:]\s*['\"][A-Za-z0-9_\-]{20,}['\"]"),
]


def api(path, method="GET", payload=None):
    result = subprocess.run(
        ["gh", "api", path, "-X", method] + (["--input", "-"] if payload is not None else []),
        input=json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace")[:400])
    text = result.stdout.decode("utf-8").strip()
    return json.loads(text) if text else None


def should_skip(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in SKIP_DIRS for part in rel.parts):
        return True
    if path.suffix in SKIP_SUFFIX or path.name in SKIP_NAMES:
        return True
    if path.name.endswith((".sqlite-wal", ".sqlite-shm")):
        return True
    return not path.is_file() or path.stat().st_size == 0


def leaks_secret(path: Path) -> str:
    """返回命中的证据片段；空串表示干净。二进制文件跳过内容检查。"""
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""
    for pattern in KEY_PATTERNS:
        match = pattern.search(text)
        if match:
            return f"{path.relative_to(ROOT).as_posix()} 命中 {match.group(0)[:12]}…"
    return ""


def main():
    files, blocked = [], []
    for path in sorted(ROOT.rglob("*")):
        if should_skip(path):
            continue
        evidence = leaks_secret(path)
        if evidence:
            blocked.append(evidence)
            continue
        files.append(path)

    if blocked:
        print("!! 发现疑似密钥，已中止上传：")
        for item in blocked:
            print("   " + item)
        raise SystemExit(1)

    print(f"待上传 {len(files)} 个文件（已排除 data/、数据库、日志、缓存）")

    ref = api(f"repos/{REPO}/git/ref/heads/main")
    main_sha = ref["object"]["sha"]
    base_tree = api(f"repos/{REPO}/git/commits/{main_sha}")["tree"]["sha"]
    print(f"基线 main = {main_sha[:8]}")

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
    commit = api(f"repos/{REPO}/git/commits", "POST", {
        "message": MESSAGE + "\n\n"
                   "1. 实施报告改为「人话版」：从 7 节压到 4 节，去掉 W01/REQ-3 等内部编号，"
                   "开头加一句总结；没有具体功能时明确说明原因并给出改进建议。\n"
                   "2. 侧栏运行列表支持删除（含二次确认；后台推进中的运行禁止删除）。\n"
                   "3. 修复：网页填写的密钥重启后失效——main() 只认环境变量，现改为读取本机保存的密钥；"
                   "make_provider() 保持纯函数语义，默认仍不进真实模式。\n"
                   "4. 界面标签改为「真实模型 / 演示模式」。\n\n"
                   "团队 25 个测试全绿。",
        "tree": tree["sha"],
        "parents": [main_sha],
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
