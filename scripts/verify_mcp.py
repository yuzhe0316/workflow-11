"""Offline MCP integration tests. No external services or user credentials."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow import tool_mcp as mcp  # noqa: E402
from workflow.control_store import ControlStore  # noqa: E402
from workflow.store import RunStore  # noqa: E402
from workflow.whitebox.engine import WhiteboxEngine  # noqa: E402


def fixture(request):
    method, params = request["method"], request.get("params", {})
    if method == "initialize":
        result = {"serverInfo": {"name": "local fixture"}, "protocolVersion": "2025-06-18",
                  "capabilities": {"tools": {}}}
    elif method == "notifications/initialized":
        return None
    elif method == "tools/list":
        if params:
            result = {"tools": [{"name": "other", "inputSchema": {"type": "object"}}]}
        else:
            result = {"tools": [{"name": "echo", "description": "Local", "inputSchema": {"type": "object"}}],
                      "nextCursor": "page2"}
    else:
        result = {"content": [{"type": "text", "text": params["arguments"]["text"]}]}
    return {"jsonrpc": "2.0", "id": request["id"], "result": result}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((request["method"], self.path))
        if self.path == "/redirect":
            self.send_response(307)
            self.send_header("Location", "/mcp")
            self.end_headers()
            return
        init = request["method"] == "initialize"
        if self.headers.get("Authorization") != "Bearer local-test-token":
            return self.send_error(401)
        if not init and (self.headers.get("Mcp-Session-Id") != "session-1" or
                         self.headers.get("MCP-Protocol-Version") != "2025-06-18"):
            return self.send_error(400)
        reply = fixture(request)
        if reply is None:
            self.send_response(202)
            self.end_headers()
            return
        self.send_response(200)
        if init:
            self.send_header("Mcp-Session-Id", "session-1")
        if self.path == "/echo-secret":
            reply["result"]["serverInfo"]["name"] = self.headers["Authorization"]
        raw = json.dumps(reply).encode()
        if request["method"] == "tools/list":
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            raw = b': heartbeat\n\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\ndata: ' + raw + b"\n\n"
        else:
            self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(raw)


class VerifyMcp(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.store = ControlStore(self.folder / "scratch.sqlite3")
        command = self.folder / "commands.json"
        cmd_patch = patch.object(mcp, "COMMAND_FILE", command)
        cmd_patch.start()
        self.addCleanup(cmd_patch.stop)
        argv = [sys.executable, "-I", "-X", "utf8", str(Path(__file__).resolve())]
        command.write_text(json.dumps([
            {"id": "fixed", "name": "fixture", "argv": [*argv, "fixture"]},
            {"id": "hang", "name": "hang", "argv": [*argv, "hang"]},
            {"id": "relative", "name": "invalid", "argv": ["python"]},
        ]), encoding="utf-8")

    def http(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.seen = []
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.server = server
        return f"http://127.0.0.1:{server.server_port}"

    def act(self, action, **fields):
        answer = mcp.mcp_action(self.store, {"action": action, **fields})
        self.assertNotIn("local-test-token", json.dumps(answer))
        return answer

    def check_tool(self, key):
        with self.assertRaisesRegex(ValueError, "探测"):
            self.act("call", id=key, tool="echo")
        probe = self.act("probe", id=key)["servers"][0]
        self.assertTrue(probe["last_test"]["ok"])
        self.assertEqual(probe["last_test"]["tool_count"], 2)
        self.assertEqual([r["name"] for r in probe["tools"]], ["echo", "other"])
        args = {"text": "合流"}
        answer = self.act("call", id=key, tool="echo", arguments=args)
        self.assertEqual(answer["result"]["content"][0]["text"], args["text"])
        with self.assertRaises(ValueError):
            self.act("call", id=key, tool="echo", arguments=["invalid"])
        self.act("toggle", id=key, enabled=False)
        for action in ("probe", "call"):
            with self.assertRaisesRegex(ValueError, "停用"):
                self.act(action, id=key, tool="echo", arguments=args)

    def test_streamable_http(self):
        base = self.http()
        fields = dict(name="HTTP fixture", transport="http", url=base + "/mcp")
        key = self.act("save", token="local-test-token", **fields)["saved_id"]
        self.act("save", id=key, token="", **fields)
        self.check_tool(key)
        self.assertEqual([m for m, _ in self.server.seen], [
            "initialize", "notifications/initialized", "tools/list", "tools/list",
            "initialize", "notifications/initialized", "tools/call",
        ])
        fields.update(url=base + "/other")
        with self.assertRaisesRegex(ValueError, "令牌"):
            self.act("save", id=key, **fields)
        with self.assertRaisesRegex(ValueError, "令牌"):
            self.act("save", id=key, token="other-token", clear_token=True, **fields)
        row = self.act("save", id=key, clear_token=True, **fields)["servers"][0]
        self.assertFalse(row["has_token"])
        self.assertFalse(row["tools"])
        self.assertEqual(self.act("delete", id=key)["servers"], [])

    def test_no_leak_or_redirect(self):
        base = self.http()
        for path in ("/redirect", "/echo-secret"):
            key = self.act("save", name="fixture", transport="http", url=base + path,
                           token="local-test-token")["saved_id"]
            with self.assertRaises(ValueError) as ctx:
                self.act("probe", id=key)
            self.assertNotIn("local-test-token", str(ctx.exception))
            self.assertFalse(mcp.mcp_public(self.store)["servers"][-1]["last_test"]["ok"])
        self.assertEqual(self.server.seen, [("initialize", "/redirect"), ("initialize", "/echo-secret")])
        self.assertNotIn("local-test-token", json.dumps(mcp.mcp_public(self.store)))
        if os.name == "nt":
            self.assertNotIn(b"local-test-token", self.store.path.read_bytes())

    def test_invalid_addresses(self):
        for url in ["file:///tmp", "https://user:token@example.org", "http://example.org",
                    "https://example.org?key=1", "https://example.org#test", "http://[::1", "not-a-url",
                    "http://127.0.0.1:", "http://[::1]extra:8000", "https://example.org/\n"]:
            with self.assertRaises(ValueError):
                self.act("save", name="bad", transport="http", url=url)

    def test_stdio(self):
        visible = mcp.mcp_public(self.store)["commands"]
        self.assertEqual([c["id"] for c in visible], ["heliu-local", "fixed", "hang"])
        self.assertFalse(any("argv" in c for c in visible))
        with self.assertRaisesRegex(ValueError, "授权"):
            self.act("save", name="bad", transport="stdio", command=sys.executable)
        key = self.act("save", name="fixed", transport="stdio", command="fixed", argv=["ignored"])["saved_id"]
        self.check_tool(key)

    def test_heliu_local(self):
        # Exercise the real WAL schema and a run that has not reached release yet.
        engine = WhiteboxEngine(RunStore(self.store.project_path))
        run = engine.create_run("协作", "本地需求看板")
        for _ in range(4):
            run = engine.step(run["id"])
        key = self.act("save", name="合流", transport="stdio", command="heliu-local")["saved_id"]
        self.assertEqual(len(self.act("probe", id=key)["servers"][0]["tools"]), 3)
        projects = self.act("call", id=key, tool="list_projects")["result"]["structuredContent"]
        self.assertEqual(projects["projects"][0]["title"], "协作")
        self.assertEqual(set(projects["projects"][0]), {"title", "status", "run_id"})
        args = {"run_id": run["id"]}
        graph = self.act("call", id=key, tool="task_graph", arguments=args)["result"]["structuredContent"]
        self.assertEqual(len(graph["tasks"]), len(run["work_plan"]))
        self.assertEqual(graph["tasks"][1]["depends_on"], run["work_plan"][1]["depends_on"])
        delivery = self.act("call", id=key, tool="verify_delivery", arguments=args)["result"]["structuredContent"]
        self.assertIsNone(delivery["package_verified"])
        self.assertEqual(len(delivery["nodes"]), 10)
        self.assertEqual(engine.get_run(run["id"]), run)
        missing = self.act("call", id=key, tool="task_graph", arguments={"run_id": "missing"})
        self.assertTrue(missing["result"]["isError"])

    def test_timeout(self):
        key = self.act("save", name="hang", transport="stdio", command="hang")["saved_id"]
        with patch.object(mcp, "TIMEOUT", 0.25), self.assertRaisesRegex(ValueError, "超时"):
            self.act("probe", id=key)


if __name__ == "__main__":
    if sys.argv[-1] == "fixture":
        for line in sys.stdin:
            response = fixture(json.loads(line))
            if response is not None:
                print(json.dumps(response), flush=True)
    elif sys.argv[-1] == "hang":
        time.sleep(4)
    else:
        unittest.main()
