"""Manual MCP discovery and test calls. Never start commands supplied by the browser."""

from __future__ import annotations

import http.client
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit


COMMAND_FILE = Path.home() / ".dsh" / "workflow-11-mcp.json"
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_BYTES = 1024 * 1024
TIMEOUT = 20
_slots = threading.BoundedSemaphore(4)


class _Error(ValueError):
    """Only messages from this class may be displayed after talking to a server."""


def _commands(store):
    # Only the owner of this local file chooses executable paths and arguments.
    # Neither the path nor argv is included in the public settings snapshot.
    commands = {}
    if getattr(store, "project_path", None):
        script = Path(__file__).resolve().with_name("project_mcp.py")
        commands["heliu-local"] = {
            "id": "heliu-local", "name": "合流 · 本地项目查询",
            "argv": [sys.executable, "-I", "-X", "utf8", str(script), str(store.project_path)],
        }
    try:
        with COMMAND_FILE.open("rb") as f:
            entries = json.loads(f.read(65537).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return commands
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        key, name, argv = entry.get("id"), entry.get("name"), entry.get("argv")
        if not isinstance(key, str) or key == "heliu-local" or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key):
            continue
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            continue
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and "\0" not in a for a in argv):
            continue
        exe = Path(argv[0])
        if not exe.is_absolute() or (os.name == "nt" and (exe.suffix.lower() != ".exe" or exe.drive.startswith("\\"))):
            continue
        if exe.is_file() and os.access(exe, os.X_OK):
            commands[key] = {"id": key, "name": name, "argv": argv}
    return commands


def _endpoint(url):
    try:
        address = urlsplit(url)
        port = address.port
    except ValueError:
        raise _Error("MCP 服务地址无效。") from None
    if (not address.hostname or "@" in address.netloc or port == 0
            or not re.fullmatch(r"[\x21-\x7e]+", url) or any(c in url for c in "\\?#%")):
        raise _Error("请填写不含凭据、查询串或片段的 MCP 服务地址。")
    host = address.hostname
    authority = (f"[{host}]" if ":" in host else host) + (f":{port}" if port else "")
    if address.netloc.lower() != authority:
        raise _Error("MCP 主机名或端口无效。")
    local = address.hostname in ("127.0.0.1", "localhost", "::1")
    if address.scheme != "https" and not (local and address.scheme == "http"):
        raise _Error("远程服务请使用 HTTPS，HTTP 仅支持本机回环地址。")
    return address


def _encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def _decode(raw, token):
    # Reject replies that echo the configured bearer token, even in a nested value.
    obj = json.loads(raw.decode("utf-8"))
    encoded = _encode(obj)
    if token and _encode(token)[1:-1] in encoded:
        raise _Error("服务返回内容包含访问令牌，已阻止展示和保存。")
    if not isinstance(obj, dict) or obj.get("jsonrpc") != "2.0":
        raise _Error("服务未返回有效的 JSON-RPC 消息。")
    return obj


def _lines(stream):
    budget = MAX_BYTES
    while True:
        line = stream.readline(budget + 1)
        if not line:
            break
        budget -= len(line)
        if budget < 0:
            raise _Error("MCP 响应超过 1 MiB。")
        yield line.rstrip(b"\r\n")


def _events(response):
    """The matching SSE response can arrive before the stream closes."""
    data = []
    for line in _lines(response):
        if not line:
            if data:
                yield b"\n".join(data)
                data = []
        elif line.startswith(b"data:"):
            data.append(line[5:].lstrip(b" "))
    if data:
        yield b"\n".join(data)


class _Client:
    def __init__(self, store, server):
        self.deadline = time.monotonic() + TIMEOUT
        self.version = self.session = ""
        self.seq = 0
        self.process = None
        self.address = None
        self.token = server.get("token", "")
        if server["transport"] == "http":
            self.address = _endpoint(server["url"])
        else:
            command = _commands(store).get(server["command"])
            if not command:
                raise _Error("本机未授权此命令，或可执行文件已不可用。")
            self.argv = command["argv"]

    def _remaining(self):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    def _http(self, body, notification):
        url = self.address
        cls = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        conn = cls(url.hostname, url.port, timeout=self._remaining())
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        try:
            # No proxies or automatic redirects. Never send credentials to a second URL.
            conn.request("POST", url.path or "/", body=body, headers=headers)
            with conn.getresponse() as response:
                if not 200 <= response.status < 300:
                    raise _Error(f"MCP 服务返回 HTTP {response.status}，请检查地址与授权。")
                if not self.version:
                    self.session = response.getheader("Mcp-Session-Id", "")
                    if self.session and not re.fullmatch(r"[!-~]{1,512}", self.session):
                        raise _Error("MCP 会话标识无效。")
                if notification:
                    return
                kind = response.headers.get_content_type()
                if kind == "text/event-stream":
                    yield from _events(response)
                elif kind == "application/json":
                    raw = response.read(MAX_BYTES + 1)
                    if len(raw) > MAX_BYTES:
                        raise _Error("MCP 响应超过 1 MiB。")
                    yield raw
                else:
                    raise _Error("MCP 服务需返回 JSON 或 SSE 事件流。")
        finally:
            conn.close()

    def _stdio(self, body, notification):
        if self.process is None:
            allowed = {"systemroot", "windir", "path", "home", "userprofile", "temp", "tmp", "lang"}
            env = {k: v for k, v in os.environ.items() if k.lower() in allowed}
            self.process = subprocess.Popen(
                self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env=env, shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        self.process.stdin.write(body + b"\n")
        self.process.stdin.flush()
        if not notification:
            yield from _lines(self.process.stdout)

    def rpc(self, method, params=None, notification=False):
        self._remaining()
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notification:
            self.seq += 1
            msg["id"] = self.seq
        transport = self._http if self.address else self._stdio
        messages = transport(_encode(msg), notification)
        try:
            for raw in messages:
                self._remaining()
                obj = _decode(raw, self.token)
                if obj.get("id") != self.seq or "method" in obj:
                    continue
                if "error" in obj:
                    raise _Error(f"MCP 服务拒绝 {method}，请检查能力和参数。")
                if not isinstance(obj.get("result"), dict):
                    raise _Error("MCP 服务未返回有效的结果对象。")
                return obj["result"]
        finally:
            messages.close()
        if not notification:
            raise _Error("MCP 服务未返回匹配的响应。")

    def run(self, params):
        info = self.rpc("initialize", {
            "protocolVersion": VERSIONS[0], "capabilities": {},
            "clientInfo": {"name": "workflow-11", "version": "1.0"},
        })
        self.version = info.get("protocolVersion")
        if self.version not in VERSIONS or "tools" not in info.get("capabilities", {}):
            raise _Error("服务协议不兼容或没有声明 MCP 工具能力。")
        self.rpc("notifications/initialized", notification=True)
        if params is not None:
            reply = self.rpc("tools/call", params)
            result = {"content": reply.get("content", []), "isError": bool(reply.get("isError"))}
            if "structuredContent" in reply:
                result["structuredContent"] = reply["structuredContent"]
            return {"result": result}

        tools, query = {}, {}
        for _ in range(8):
            page = self.rpc("tools/list", query)
            if not isinstance(page.get("tools"), list):
                raise _Error("MCP 工具清单格式无效。")
            for tool in page["tools"]:
                name, schema = tool.get("name"), tool.get("inputSchema", {})
                if not isinstance(name, str) or not name or len(name) > 128 or not isinstance(schema, dict):
                    raise _Error("MCP 工具名称或参数结构无效。")
                tools[name] = {"name": name, "description": str(tool.get("description") or "")[:1000],
                               "inputSchema": schema}
            if len(tools) > 256 or len(_encode(tools)) > MAX_BYTES:
                raise _Error("单个 MCP 服务的工具清单超过 256 项或 1 MiB。")
            if not page.get("nextCursor"):
                return {"server_name": str(info.get("serverInfo", {}).get("name", ""))[:120],
                        "tools": list(tools.values())}
            query = {"cursor": page["nextCursor"]}
        raise _Error("MCP 工具清单分页超过 8 页。")

    def close(self):
        if self.process:
            try:
                self.process.stdin.close()
            except BrokenPipeError:
                pass
            try:
                self.process.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=1)
            finally:
                self.process.stdout.close()


def _exchange(store, server, params):
    client = _Client(store, server)
    outcome = queue.Queue(maxsize=1)

    def work():
        try:
            outcome.put(client.run(params))
        except _Error as error:
            outcome.put(error)
        except TimeoutError:
            outcome.put(_Error("MCP 服务响应超时。"))
        except Exception:
            outcome.put(_Error("无法连接 MCP 服务或响应格式无效，请检查地址和传输协议。"))
        finally:
            try:
                client.close()
            except (OSError, subprocess.SubprocessError):
                pass
            _slots.release()

    if not _slots.acquire(blocking=False):
        raise _Error("MCP 连接繁忙，请稍后重试。")
    threading.Thread(target=work, daemon=True).start()
    try:
        result = outcome.get(timeout=TIMEOUT)
    except queue.Empty:
        if client.process:
            client.process.kill()
        raise _Error("MCP 服务响应超时。") from None
    if isinstance(result, _Error):
        raise result
    return result


def mcp_public(store):
    servers = []
    for server in store.read().get("mcp", []):
        row = {k: server[k] for k in ("id", "name", "transport", "url", "command", "enabled", "tools", "last_test")}
        servers.append({**row, "has_token": bool(server.get("token"))})
    commands = [{"id": key, "name": item["name"]} for key, item in _commands(store).items()]
    return {"servers": servers, "commands": commands}


def _find(state, key):
    for server in state.get("mcp", []):
        if server["id"] == key:
            return server
    raise _Error("MCP 服务不存在，请刷新列表。")


def _text(data, key, limit, required=True):
    value = data.get(key, "")
    if (not isinstance(value, str) or len(value) > limit or (required and not value.strip())
            or re.search(r"[\x00-\x1f\ud800-\udfff]", value)):
        raise _Error("请填写有效的 MCP 配置，检查服务名称、地址和令牌。")
    return value.strip()


def _flag(data, key, default):
    value = data.get(key, default)
    if type(value) is not bool:
        raise _Error("配置开关应为布尔值。")
    return value


def _save(store, state, data):
    rows = state.setdefault("mcp", [])
    old = _find(state, data["id"]) if data.get("id") else {}
    transport = data.get("transport")
    url, command = "", ""
    token = _text(data, "token", 8192, False)
    if token and not re.fullmatch(r"[!-~]+", token):
        raise _Error("访问令牌不能包含空格或不可见字符。")
    if transport == "http":
        url = _text(data, "url", 2048)
        _endpoint(url)
        if _flag(data, "clear_token", False):
            if token:
                raise _Error("请在清除和替换令牌中选择一种。")
            token = ""
        elif not token and old.get("token"):
            if old["url"] != url:
                raise _Error("修改地址后请重新输入或明确清除原令牌。")
            token = old["token"]
    elif transport == "stdio":
        command = _text(data, "command", 64)
        if command not in _commands(store):
            raise _Error("请从本机已授权的命令中选择。")
        token = ""
    else:
        raise _Error("仅支持 HTTP 或 stdio 传输。")

    if not old:
        if len(rows) >= 32:
            raise _Error("最多可添加 32 个 MCP 服务。")
        old = {"id": uuid.uuid4().hex}
        rows.append(old)
    new = {"name": _text(data, "name", 80), "url": url, "command": command, "token": token,
           "transport": transport, "enabled": _flag(data, "enabled", old.get("enabled", True))}
    if any(old.get(k) != new[k] for k in ("url", "command", "token", "transport")):
        old.update(tools=[], last_test=None)
    old.update(**new, revision=uuid.uuid4().hex)
    return old["id"]


def mcp_action(store, data):
    """Network IO occurs outside the configuration transaction. No retries of calls."""
    action = data.get("action")
    key = data.get("id")
    if action == "save":
        saved_id = store.update(lambda state: _save(store, state, data))
        return {**mcp_public(store), "saved_id": saved_id}
    if action in ("toggle", "delete"):
        def modify(state):
            server = _find(state, key)
            if action == "delete":
                state["mcp"].remove(server)
            else:
                server.update(enabled=_flag(data, "enabled", not server["enabled"]), revision=uuid.uuid4().hex)
        store.update(modify)
        return mcp_public(store)
    if action not in ("probe", "call"):
        raise _Error("未知的 MCP 操作。")

    server = _find(store.read(), key)
    if not server["enabled"]:
        raise _Error("MCP 服务已停用。")
    start = time.monotonic()
    if action == "call":
        name = _text(data, "tool", 128)
        if not any(item["name"] == name for item in server["tools"]):
            raise _Error("请先探测并选择此服务的工具。")
        args = data.get("arguments", {})
        try:
            if not isinstance(args, dict) or len(_encode(args)) > 65536:
                raise ValueError
        except (ValueError, TypeError, RecursionError):
            raise _Error("参数必须是 64 KiB 以内的有效 JSON 对象。") from None
        reply = _exchange(store, server, {"name": name, "arguments": args})
        return {**mcp_public(store), **reply, "latency_ms": round((time.monotonic() - start) * 1000)}

    failure = ""
    try:
        reply = _exchange(store, server, None)
    except _Error as error:
        failure = str(error)
        reply = {"tools": [], "server_name": ""}
    test = {"ok": not failure, "error": failure, "server_name": reply["server_name"],
            "tool_count": len(reply["tools"]), "latency_ms": round((time.monotonic() - start) * 1000)}

    def record(state):
        current = _find(state, key)
        if current["revision"] != server["revision"]:
            raise _Error("配置在探测期间已改变，请重新探测。")
        current.update(tools=reply["tools"], last_test=test)

    store.update(record)
    if failure:
        raise _Error(failure)
    return mcp_public(store)
