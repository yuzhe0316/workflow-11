"""有限次只读巡检。只向 127.0.0.1 发送运行快照 GET 请求。"""

import argparse
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.inspection import inspect_run  # noqa: E402


FINAL = {"completed", "failed", "cancelled"}
STATES = FINAL | {"ready", "waiting_human", "blocked", "paused", "running"}
MAX_RESPONSE = 32 * 1024 * 1024


def read_snapshot(port, run_id):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", "/api/runs/" + run_id, headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError(f"工作台返回 HTTP {response.status}，请核对端口和运行编号。")
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError("运行快照超过 32 MiB，请在工作台内查看。")
        snapshot = json.loads(raw)
        if (not isinstance(snapshot, dict) or snapshot.get("id") != run_id
                or snapshot.get("status") not in STATES or type(snapshot.get("version")) is not int):
            raise ValueError("运行快照无效或与请求不符。")
        return snapshot
    finally:
        connection.close()


def watch(args, *, fetch=read_snapshot, sleep=time.sleep):
    previous = None
    for index in range(args.count):
        run = fetch(args.port, args.run)
        result = inspect_run(run)
        record = dict(run=args.run, version=run["version"], node=run.get("node"),
                      run_status=run["status"], **result)
        if not args.changes_only or record != previous:
            line = json.dumps({"at": datetime.now(timezone.utc).isoformat(), **record},
                              ensure_ascii=False, allow_nan=False)
            print(line, flush=True)
            if args.log:
                with args.log.open("a", encoding="utf-8") as output:
                    output.write(line + "\n")
        previous = record
        if run["status"] in FINAL or run["status"] == args.until:
            break
        if index + 1 < args.count:
            sleep(args.interval)
    if previous["status"] == "blocked":
        return 2
    if args.until and previous["run_status"] != args.until:
        return 3
    return 0 if previous["status"] == "passed" else 4


def main(argv=None):
    parser = argparse.ArgumentParser(description="合流 · 只读巡检，输出 JSONL", allow_abbrev=False)
    parser.add_argument("run", help="运行编号")
    parser.add_argument("--port", type=int, default=8765, help="本机工作台端口，默认 8765")
    parser.add_argument("--count", type=int, default=1, help="最多检查次数，默认 1")
    parser.add_argument("--interval", type=float, default=5, help="两次检查之间的秒数，默认 5")
    parser.add_argument("--until", choices=sorted(STATES), help="提前停止的工作流状态")
    parser.add_argument("--changes-only", action="store_true", help="仅输出第一次与变化后的记录")
    parser.add_argument("--log", type=Path, help="同时追加到指定的 .jsonl 日志")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", args.run) or not 1 <= args.port <= 65535:
        parser.error("请输入有效运行编号和端口。")
    if not 1 <= args.count <= 10000 or not 1 <= args.interval <= 3600:
        parser.error("次数范围为 1 至 10000，间隔范围为 1 至 3600 秒。")
    if args.log and (args.log.suffix.lower() != ".jsonl" or args.log.is_symlink()):
        parser.error("日志限普通 .jsonl 文件。")
    try:
        return watch(args)
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
