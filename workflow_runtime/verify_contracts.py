#!/usr/bin/env python3
"""11 项本地契约闭环验证。

用法（从仓库根目录执行）：

    python workflow_runtime/verify_contracts.py
    python workflow_runtime/verify_contracts.py --json

全部通过退出码为 0，否则为 1。验证只使用临时 SQLite 文件，不读写工作台
``data/`` 下的演示数据库。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workflow.kernel.verification import run_verification  # noqa: E402


def _configure_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="验证内核的 11 项契约闭环（演示文稿第 17 页）。")
    parser.add_argument("--json", action="store_true", help="输出 JSON 报告")
    args = parser.parse_args(argv)

    _configure_stdout()
    report = run_verification()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    print("通用多智能体协作开发平台 · 本地契约闭环验证")
    print(f"内核版本 {report['version']}  |  临时数据库  |  确定性 mock 执行器")
    print("=" * 72)
    for check in report["checks"]:
        mark = "通过" if check["passed"] else "失败"
        print(f"[{mark}] {check['id']} {check['title']} "
              f"({check['duration_ms']} ms)")
        if check["detail"]:
            print(f"        {check['detail']}")
        if check["error"]:
            for line in check["error"].splitlines():
                print(f"        {line}")
    print("=" * 72)
    print(f"结果：{report['passed']}/{report['total']} 项通过 "
          f"（{report['duration_ms']} ms）")
    if report["ok"]:
        print("本地执行的 11 项闭环检查全部通过。")
        return 0
    print("存在未通过的检查，请查看上面的失败原因。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
