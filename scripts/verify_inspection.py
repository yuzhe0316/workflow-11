"""Offline inspection tests. Local SQLite, simulated completion receipts, no project commands."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import heliu_watch  # noqa: E402
from workflow.inspection import inspect_run  # noqa: E402
from workflow.store import RunStore  # noqa: E402
from workflow.whitebox.engine import WhiteboxEngine  # noqa: E402


def completion(snapshot):
    run = deepcopy(snapshot)
    run.update(status="completed", node="WB10", review={"verdict": "pass"},
               package={"verified": True, "file_count": 2, "manifest": "f"*64+"  artifacts/test.md\n",
                        "sha256": "b"*64, "cold_start": {"passed": True}},
               test_summary={k: {"passed": True, "tests": 2, "returncode": 0}
                             for k in ("coding", "api", "e2e", "full")})
    for stage in run["nodes"]:
        if stage["status"] != "completed":
            stage.update(status="completed", checks=[{"passed": True}])
    for node, roles in {
        "design_review": ("test_lead", "risk_manager", "reviewer"),
        "coding": ("backend", "frontend", "qa"),
        "api_test": ("api_tester", "verifier"),
        "e2e_test": ("e2e_runner", "acceptance"),
        "review": ("product", "technology", "security"),
    }.items():
        for role in roles:
            run["agent_runs"].append(dict(node=node, role=role, model="mock", actor_id=node+"/"+role,
                                          finished_at="2026-01-01", status="completed"))
    return run


def verify(folder):
    engine = WhiteboxEngine(RunStore(folder / "temp.sqlite3"))
    start = engine.create_run("测试运行", "需求与验收")
    assert inspect_run(start)["status"] == "pending"
    assert inspect_run({"status": "completed", "flow": "legacy"})["status"] == "pending"
    plan = start
    for _ in range(4):
        plan = engine.step(plan["id"])
    assert plan["status"] == "ready" and plan["work_plan"]
    snapshot = deepcopy(plan)
    inspection = inspect_run(plan)
    assert snapshot == plan == engine.get_run(start["id"])
    assert all(row["passed"] is True for row in inspection["checks"][1:4])
    assert inspection["status"] == "pending"
    valid = completion(plan)
    report = inspect_run(valid)
    assert report["status"] == "passed", report
    json.dumps(report, allow_nan=False)
    for mutate in [
        lambda r: r["work_plan"][0].update(depends_on=[r["work_plan"][1]["id"]]),
        lambda r: r["work_plan"][0].update(depends_on=["missing"]),
        lambda r: r["work_plan"][0].update(requirement_ids=["unknown"]),
        lambda r: r["spec"].update(summary="不一致"),
        lambda r: r["nodes"][6].update(checks=[{"passed": False}]),
        lambda r: r["defects"].append({"status": "open"}),
        lambda r: r["agent_runs"][-1].update(actor_id=r["agent_runs"][-2]["actor_id"]),
        lambda r: r["review"].update(verdict="blocked"),
        lambda r: r["test_summary"]["full"].update(returncode=1),
        lambda r: r["package"].update(verified=False),
        lambda r: r["package"].update(manifest_sha256="a"*64),
    ]:
        case = deepcopy(valid)
        mutate(case)
        assert inspect_run(case)["status"] == "blocked", case["id"]
    assert inspect_run({**valid, "agent_runs": []})["status"] == "pending"
    assert inspect_run({**valid, "variant": "custom"})["status"] == "pending"
    custom = deepcopy(valid)
    custom.update(variant="custom", cases=[["打开"], ["空输入"]], sources={"logic": "let n = 0;"})
    custom["review_hash"] = sha256(json.dumps(custom["sources"], indent=2).encode()).hexdigest()
    custom["package"].pop("cold_start")
    for row in custom["agent_runs"]:
        row["role"] = {"backend": "markup", "frontend": "style", "qa": "logic",
                       "api_tester": "dom", "verifier": "syntax", "e2e_runner": "flows",
                       "acceptance": "edges"}.get(row["role"], row["role"])
    result = inspect_run(custom)
    assert result["status"] == "passed" and "不含浏览器实测" in result["summary"]
    custom["sources"]["logic"] = "let n = 1;"
    assert inspect_run(custom)["status"] == "blocked"
    log = folder / "output.jsonl"
    args = type("Args", (), dict(run=plan["id"], port=8765, interval=2, count=6,
                                until=None, log=log, changes_only=True))
    snapshots = iter([start, start, plan, valid])
    delays = []
    output = io.StringIO()
    with redirect_stdout(output):
        rc = heliu_watch.watch(args, fetch=lambda *_: next(snapshots), sleep=delays.append)
    assert rc == 0 and delays == [2, 2, 2]
    assert log.read_text(encoding="utf-8") == output.getvalue()
    rows = [json.loads(line) for line in output.getvalue().splitlines()]
    assert len(rows) == 3 and rows[-1]["status"] == "passed"
    assert "需求与验收" not in output.getvalue() and "agent_runs" not in output.getvalue()
    args.log = None
    args.until = "waiting_human"
    args.count = 1
    for status, expected in [("ready", 3), ("waiting_human", 4), ("failed", 2)]:
        with redirect_stdout(io.StringIO()):
            assert heliu_watch.watch(args, fetch=lambda *_: {**plan, "status": status}) == expected
    with patch.object(heliu_watch.http.client, "HTTPConnection") as http:
        conn = http.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.headers.get_content_type.return_value = "application/json"
        response.read.return_value = json.dumps(valid).encode()
        with redirect_stdout(io.StringIO()):
            assert heliu_watch.main([plan["id"], "--port", "8767"]) == 0
        http.assert_called_once_with("127.0.0.1", 8767, timeout=10)
        assert conn.request.call_args.args == ("GET", "/api/runs/" + plan["id"])
        response.status = 302
        with redirect_stderr(io.StringIO()):
            assert heliu_watch.main([plan["id"]]) == 1
        assert conn.request.call_count == 2


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp))
    print("OK: read-only inspection, evidence, failures, loop limits, changes and JSONL")
