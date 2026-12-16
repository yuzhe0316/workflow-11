"""合流本机命令行。仅依赖 Python 标准库，所有操作都经工作台 HTTP 接口。"""

from __future__ import annotations

import argparse
import http.client
import io
import json
from pathlib import Path
import re
import sys
import time
import uuid
import zipfile


class CliError(Exception):
    """可直接呈现给本机使用者的错误。"""


class WaitExpired(CliError):
    pass


class Client:
    def __init__(self, port):
        self.port = port

    def request(self, path, data=None, timeout=15):
        # 固定回环地址。http.client 不读取代理设置，也不跟随重定向。
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            body = None if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
            conn.request("GET" if body is None else "POST", path, body, {"Content-Type": "application/json"})
            response = conn.getresponse()
            raw = response.read()
            if response.status == 200 and path.endswith("/dossier.zip"):
                if response.headers.get_content_type() != "application/zip" or not zipfile.is_zipfile(io.BytesIO(raw)):
                    raise CliError("服务未返回有效的 ZIP 档案。")
                return raw
            if response.headers.get_content_type() != "application/json":
                raise CliError(f"本机服务返回 HTTP {response.status}，请核对合流端口。")
            result = json.loads(raw)
            if response.status != 200:
                reason = result.get("error", {}).get("message", "请求失败")
                raise CliError(f"HTTP {response.status} {reason}")
            return result
        except (OSError, http.client.HTTPException) as exc:
            hint = "写入状态未知，请先查询最新记录。" if data is not None else "请确认工作台正在运行。"
            raise CliError(f"本机端口 {self.port} 通信失败。{hint}") from exc
        finally:
            conn.close()


def fields(item, *keys):
    return {key: item[key] for key in keys if key in item}


def summary(run):
    return fields(run, "id", "title", "flow", "variant", "stage", "node", "node_label", "status",
                  "version", "progress", "updated_at", "allowed_actions", "error")


def node_id(run, node):
    return next((phase["id"] for phase in run.get("phases", []) if phase.get("code") == node), node)


def step(client, path, run, args):
    action = "step" if run.get("flow") == "whitebox" else "advance"
    needs_model = False
    if action == "advance" or run.get("variant") == "custom":
        info = client.request("/api/info")
        needs_model = not info.get("offline") and info.get("provider") != "demo"
    if not args.confirm:
        return {"preview": True, "action": action, "run": summary(run),
                "requires_allow_model": needs_model}
    if args.version != run["version"]:
        raise CliError(f"请用 --version 指定已核对的当前版本 {run['version']}。")
    if action not in run["allowed_actions"]:
        raise CliError("当前不允许单步推进，请先在工作台查看待处理事项。")
    if needs_model and not args.allow_model:
        raise CliError("这步可能向已配置的模型发送项目数据并计费，确认后请加 --allow-model。")
    command_id = args.command_id or f"cli-{uuid.uuid4().hex}"
    payload = {"action": action, "expected_version": args.version, "command_id": command_id}
    result = client.request(path + "/actions", payload, timeout=300)
    return {**payload, "run": summary(result)}


def wait_reply(client, path, question_id, timeout):
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WaitExpired("等待回复超时。问题仍保留在项目档案中。")
        entries = client.request(path, timeout=min(15, remaining))["entries"]
        question = next((e for e in entries if e["id"] == question_id and e["kind"] == "question"), None)
        if not question:
            raise CliError("本项目没有这条提问。")
        replies = [e for e in entries if e["parentId"] == question_id]
        if replies or question["resolved"]:
            return {"question": question, "replies": replies}
        time.sleep(max(0, min(1.5, deadline - time.monotonic())))


def execute(args):
    client = Client(args.port)
    command = args.command
    if command == "projects":
        return {"runs": [summary(run) for run in client.request("/api/runs")["runs"]]}
    if command == "roles":
        models = client.request("/api/settings/models")
        names = {item["id"]: item["name"] for item in models["services"]}
        names[""] = models["base"]["mode"]
        return {"roles": [{**fields(r, "id", "name", "group", "ready"),
                           "service": names.get(r["service"] or models["default"])}
                          for r in models["roles"]]}
    if command == "mcp":
        return {"servers": [{**fields(s, "id", "name", "transport", "enabled"),
                             "tools": [tool["name"] for tool in s["tools"]]}
                            for s in client.request("/api/settings/mcp")["servers"]]}
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", args.run):
        raise CliError("请输入 projects 列出的运行编号。")
    path = "/api/runs/" + args.run
    journal = path + "/journal"
    if command == "journal":
        return client.request(journal)
    if command == "wait":
        return wait_reply(client, journal, args.question, args.timeout)
    if command == "export":
        raw = client.request(path + "/dossier.zip")
        with args.output.open("xb") as out:
            out.write(raw)
        return {"path": str(args.output.resolve()), "size": len(raw)}
    if command in ("ask", "reply", "resolve", "reopen"):
        if command in ("resolve", "reopen"):
            payload = {"action": command, "id": args.question}
        else:
            body = sys.stdin.read() if args.text == "-" else args.text
            if command == "ask":
                node = node_id(client.request(path), args.node) if args.node else ""
                payload = {"action": "add", "kind": "question", "node": node, "text": body}
            else:
                payload = {"action": "reply", "parentId": args.question, "text": body}
        result = client.request(journal, payload)
        return fields(result, "entryId", "openQuestions")

    run = client.request(path)
    if command == "status":
        return {**summary(run), "phases": run["phases"]}
    if command == "tasks":
        return {"version": run["version"], "tasks": run.get("work_plan") or []}
    if command == "agents":
        node = node_id(run, args.node) if args.node else ""
        records = run.get("agent_runs") or run.get("attempts") or []
        keys = ("id", "node", "actor_id", "label", "role", "status", "model", "duration_ms",
                "started_at", "finished_at", "summary", "error", "usage")
        return {"version": run["version"], "agents": [fields(record, *keys) for record in records
                                                     if not node or record.get("node") == node]}
    if command == "step":
        return step(client, path, run, args)
    raise CliError("未知命令。")


def parser():
    cli = argparse.ArgumentParser(description="合流 · 本机工作台 CLI，输出 JSON")
    cli.add_argument("--port", type=int, default=8765, help="工作台端口，默认 8765")
    commands = cli.add_subparsers(dest="command", required=True, metavar="命令")
    commands.add_parser("projects", help="列出项目和运行编号")
    commands.add_parser("roles", help="查看角色、绑定服务和配置状态")
    commands.add_parser("mcp", help="列出已配置的 MCP 服务和工具名")
    for name, help_text in (
        ("status", "查看运行版本和进度"), ("tasks", "查看任务依赖"),
        ("agents", "查看节点的 Agent 回执"), ("journal", "查看项目档案和证据"),
        ("ask", "提出问题"), ("reply", "回复问题"), ("wait", "等待回复或解决"),
        ("resolve", "标记已解决"), ("reopen", "重新打开提问"),
        ("export", "导出 Markdown 档案 ZIP"), ("step", "预览或确认推进一个节点"),
    ):
        sub = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        sub.add_argument("run", help="运行编号")
        if name in ("reply", "wait", "resolve", "reopen"):
            sub.add_argument("question", help="提问编号")
        if name in ("ask", "reply"):
            sub.add_argument("text", help="内容，可用 - 从标准输入读取")
        if name in ("agents", "ask"):
            sub.add_argument("--node", help="节点代码或 ID，例如 WB04、planning")
        if name == "wait":
            sub.add_argument("--timeout", type=int, default=60, help="等待秒数，默认 60")
        if name == "export":
            sub.add_argument("output", type=Path, help="新建的 ZIP 文件路径，不覆盖已有文件")
        if name == "step":
            sub.add_argument("--version", type=int, help="确认前核对的运行版本")
            sub.add_argument("--command-id", help="命令号，默认生成 UUID")
            sub.add_argument("--confirm", action="store_true", help="确认推进一步，不传只做预览")
            sub.add_argument("--allow-model", action="store_true", help="允许调用当前配置的模型，可能计费")
    return cli


def main(argv=None):
    cli = parser()
    args = cli.parse_args(argv)
    if not 1 <= args.port <= 65535:
        cli.error("端口应为 1 至 65535。")
    if args.command == "wait" and not 1 <= args.timeout <= 86400:
        cli.error("等待时长应为 1 至 86400 秒。")
    if args.command == "step" and args.command_id is not None and not re.fullmatch(r"[a-zA-Z0-9_.-]{1,120}", args.command_id):
        cli.error("命令号限 1 至 120 位英文字母、数字、点、下划线或短横线。")
    try:
        result = execute(args)
    except (CliError, OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 3 if isinstance(error, WaitExpired) else 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
