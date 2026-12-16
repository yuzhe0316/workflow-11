"""临时数据库 + 演示模型，通过真实本机 HTTP 验证合流 CLI。"""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch
import zipfile

import heliu

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import WorkbenchServer  # noqa: E402
from workflow.engine import WorkflowEngine  # noqa: E402
from workflow.provider import DemoProvider  # noqa: E402
from workflow.store import RunStore  # noqa: E402


def verify(folder):
    engine = WorkflowEngine(RunStore(folder / "cli.sqlite3"), DemoProvider())
    server = WorkbenchServer(0, engine, "demo", DemoProvider.model_tiers, offline=True)
    worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    worker.start()

    def cli(*command, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            actual = heliu.main(["--port", str(server.server_port), *command])
        assert actual == code, (command, actual, out.getvalue(), err.getvalue())
        return json.loads((out if actual == 0 else err).getvalue())

    try:
        white = server.whitebox.create_run("命令行演示", "做一个本地需求看板。", input_mode="own")
        run = white["id"]
        legacy = engine.create_run("六阶段", "设计一个课程看板。")["id"]
        assert {item["id"] for item in cli("projects")["runs"]} == {run, legacy}
        assert "planning.pm" in {r["id"] for r in cli("roles")["roles"]}
        assert not cli("mcp")["servers"]
        assert not cli("tasks", run)["tasks"]
        assert cli("step", run)["preview"]
        assert cli("status", run)["version"] == white["version"]
        cli("step", run, "--confirm", code=1)
        cli("step", run, "--confirm", "--version", "-1", code=1)
        assert cli("status", run)["version"] == white["version"]
        version = white["version"]
        for i in range(4):
            request_id = f"verify-{i}"
            result = cli("step", run, "--confirm", "--version", str(version), "--command-id", request_id)
            assert result["command_id"] == request_id
            assert result["expected_version"] == version
            version = result["run"]["version"]
        stale = cli("step", run, "--confirm", "--version", str(white["version"]), code=1)
        assert str(version) in stale["error"]
        assert len(cli("tasks", run)["tasks"]) == 6
        agents = cli("agents", run, "--node", "WB04")["agents"]
        assert {"pm", "scheduler", "estimator"} <= {agent["role"] for agent in agents}
        assert all(agent["node"] == "planning" and "prompt" not in agent for agent in agents)
        assert agents == cli("agents", run, "--node", "planning")["agents"]

        question = cli("ask", run, "@排期 先验收哪一项？", "--node", "WB04")["entryId"]
        cli("wait", legacy, question, code=1)
        cli("wait", run, question, "--timeout", "1", code=3)
        with patch("sys.stdin", io.StringIO("先看关键路径。")):
            reply = cli("reply", run, question, "-")["entryId"]
        result = cli("wait", run, question)
        assert result["question"]["node"] == "planning" and result["replies"][0]["id"] == reply
        assert result["replies"][0]["text"] == "先看关键路径。"
        assert cli("resolve", run, question)["openQuestions"] == 0
        cli("reply", run, question, "已关闭", code=1)
        assert cli("reopen", run, question)["openQuestions"] == 1
        assert not cli("journal", legacy)["entries"]
        assert cli("journal", run)["evidence"]["checks"]
        assert cli("status", run)["version"] == version
        path = folder / "演示.zip"
        assert cli("export", run, str(path))["size"] == path.stat().st_size
        cli("export", run, str(path), code=1)
        with zipfile.ZipFile(path) as archive:
            assert "先看关键路径。" in archive.read("journal.md").decode()
            assert len(archive.namelist()) == 7

        assert cli("step", legacy)["action"] == "advance"
        old_version = str(cli("status", legacy)["version"])
        cli("step", legacy, "--version", old_version, "--confirm")
        assert cli("agents", legacy, "--node", "N01")["agents"]
        cli("status", "../settings/models", code=1)
        print("OK: isolated CLI, role and MCP lists, whitebox and legacy receipts, guarded steps, Q&A and ZIP")
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="heliu-cli-") as tmp:
        verify(Path(tmp))
