"""白盒 10 节点流水线的端到端验证脚本。

不做单元测试发现，避免改变既有 `python -m unittest discover -s tests` 的数量；
直接启动一个临时工作台，走真实 HTTP 接口验证创建、推进、节点检视、报告与 ZIP。

运行：
    python scripts/verify_whitebox.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import WorkbenchServer  # noqa: E402
from workflow.engine import WorkflowEngine  # noqa: E402
from workflow.provider import DemoProvider  # noqa: E402
from workflow.store import RunStore  # noqa: E402
from workflow.whitebox.engine import WhiteboxError  # noqa: E402


def request(base, method, path, payload=None):
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = Request(base + path, data=body, headers=headers, method=method)
    with urlopen(req, timeout=120) as response:
        content = response.read()
        content_type = response.headers.get("Content-Type", "")
        if "application/json" in content_type:
            return response.status, json.loads(content)
        return response.status, content


def main():
    with tempfile.TemporaryDirectory(prefix="wb-http-") as folder:
        store = RunStore(Path(folder) / "workflow.sqlite3")
        engine = WorkflowEngine(store, DemoProvider())
        server = WorkbenchServer(0, engine, "demo", DemoProvider.model_tiers)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            status, payload = request(base, "POST", "/api/runs", {
                "title": "白盒 HTTP 验证",
                "idea": "做一个离线需求看板，支持录入、筛选、状态流转和统计",
                "input_mode": "own",
                "flow": "whitebox",
            })
            run = payload["run"] if isinstance(payload, dict) and "run" in payload else payload
            assert status == 201, status
            assert run["id"].startswith("wb-"), run["id"]
            assert len(run["phases"]) == 10, len(run["phases"])
            print(f"[ok] 创建白盒运行 {run['id']}，10 节点轨迹已生成")

            status, listing = request(base, "GET", "/api/runs")
            assert status == 200
            assert any(item["id"] == run["id"] and item.get("flow") == "whitebox"
                       for item in listing["runs"])
            print("[ok] 运行列表包含白盒运行与 flow 标记")

            status, stepped = request(base, "POST", f"/api/runs/{run['id']}/actions", {
                "action": "step",
                "expected_version": run["version"],
            })
            assert status == 200
            assert stepped["status"] == "ready", stepped["status"]
            assert stepped["progress"]["completed"] == 1
            assert stepped["stage"] == "meeting" and stepped["node"] == "WB02", stepped["stage"]
            assert "step" in stepped["allowed_actions"]
            print("[ok] 逐节点推进后保持可继续状态：1/10，下一节点 WB02")

            status, run = request(base, "POST", f"/api/runs/{run['id']}/actions", {
                "action": "run_all",
                "expected_version": stepped["version"],
            })
            assert status == 200
            assert run["status"] == "completed", run["status"]
            assert run["progress"]["completed"] == 10
            execution = [a for a in run["agent_runs"] if a["layer"] == "execution"]
            assert {a["actor_id"] for a in execution} == {run["executor_id"]}
            assert all(a["finished_at"] <= b["started_at"] for a,b in zip(execution, execution[1:]))
            for phase in run["phases"][3:]:
                reviews = [a for a in run["agent_runs"] if a["node"] == phase["id"] and a["layer"] == "review"]
                if phase["id"] in ("design_review", "review"):
                    assert len({a["actor_id"] for a in reviews}) == 3
                    assert max(a["started_at"] for a in reviews[:3]) <= min(a["finished_at"] for a in reviews[:3])
                    fixes = [r for r in run["agent_runs"] if r["node"] == phase["id"] and r["role"].startswith("fixer_")]
                    assert phase["agent_count"] == 4 + len(fixes)
                    if phase["id"] == "review":
                        assert len({r["actor_id"] for r in fixes}) == len(run["defects"])
                        assert max(r["started_at"] for r in fixes) <= min(r["finished_at"] for r in fixes)
                        assert all(r["output"]["patch_sha256"] for r in fixes)
                elif phase["id"] in ("planning", "coding", "api_test", "e2e_test"):
                    team = [r for r in run["agent_runs"] if r["node"] == phase["id"] and r["layer"] == "team"]
                    assert len({r["actor_id"] for r in team}) >= 2
                    assert max(r["started_at"] for r in team) <= min(r["finished_at"] for r in team)
                    if phase["id"].endswith("_test"):
                        assert all(r["output"]["result"]["tests"] > 0 for r in team)
                else:
                    assert phase["agent_count"] == 1 and not reviews
            assert any(a["path"] == "solution/index.html" for a in run["artifacts"])
            print(f"[ok] 一键推进完成：10/10 节点，{len(run['agent_runs'])} 个 Agent 记录")

            orchestration = run.get("orchestration") or {}
            router = orchestration.get("router") or {}
            blocks = orchestration.get("blocks") or []
            assert "多席编排" in router.get("strategy", ""), router
            assert len(blocks) == 4, len(blocks)
            assert all(block.get("status") == "completed" and block.get("lead_agent_id")
                       for block in blocks), blocks
            print(f"[ok] 两阶段执行： {len(blocks)} 个区块全部完成交接")

            status, fork = request(base, "POST", "/api/runs", {
                "flow": "whitebox", "source_id": run["id"], "variant": "cli", "idea": "忽略",
            })
            assert status == 201 and fork["node"] == "WB04" and not fork["agent_runs"]
            assert fork["spec"] == run["spec"] and fork["idea"] == run["idea"]
            status, fork = request(base, "POST", f"/api/runs/{fork['id']}/actions", {
                "action": "run_all", "expected_version": fork["version"],
            })
            assert fork["status"] == "completed", fork.get("error")
            assert fork["spec_hash"] == run["spec_hash"] and fork["package"]["verified"]
            assert not any(a["path"] == "solution/index.html" for a in fork["artifacts"])
            print("[ok] 复用设计规格，从 WB04 独立生成 CLI 版本")
            defects = run.get("defects") or []
            # 模板 README 已说明退出码，产品席应放行，不能虚报 DF-01。
            assert {d["id"] for d in defects} == {"DF-02", "DF-03"}, defects
            product = next(r for r in run["review"]["opinions"] if r["seat"] == "product")
            assert product["verdict"] == "pass" and not product["findings"]
            assert all(d["fix_agent_id"] == f"{run['id']}/review/fixer_{d['id'].lower().replace('-', '_')}" and
                       d["verify_agent_id"] == f"{run['id']}/review/{d['seat']}" for d in defects)
            assert all(defect.get("status") == "closed" for defect in defects), defects
            assert all(defect.get("fix_agent_id") and defect.get("verify_agent_id")
                       and defect["fix_agent_id"] != defect["verify_agent_id"]
                       for defect in defects), defects
            print(f"[ok] 混合缺陷逐条核销：{len(defects)} 条，返修与核销分步记录")

            checks = run.get("checks") or []
            assert checks and all(check.get("passed") for check in checks), checks
            print(f"[ok] 节点检查全通过：{len(checks)} 项，每个节点可交付可验证")

            status, detail = request(base, "GET", f"/api/runs/{run['id']}/nodes/coding")
            assert status == 200
            assert len(detail["agents"]) >= 3
            assert detail["prompts"] and detail["prompts"][0]["prompt"]
            assert any(item["kind"] == "code" for item in detail["artifacts"])
            assert any("06-coding-report" in item["filename"] for item in detail["artifacts"])
            assert all(check["passed"] for check in detail["checks"])
            print(f"[ok] 节点检视：{len(detail['agents'])} 次操作、"
                  f"{len(detail['artifacts'])} 份产物、{len(detail['checks'])} 项检查")

            for phase in run["phases"]:
                status, node_detail = request(
                    base, "GET", f"/api/runs/{run['id']}/nodes/{phase['id']}")
                assert status == 200, phase["id"]
                assert len(node_detail["agents"]) >= 2, phase["id"]
                assert node_detail["artifacts"] and node_detail["checks"], phase["id"]
                assert all(check["passed"] for check in node_detail["checks"]), phase["id"]
            print("[ok] 10 个节点均有执行记录、落盘产物与通过的检查")

            status, trace = request(base, "GET", f"/api/runs/{run['id']}/traceability")
            assert status == 200, trace
            summary = trace.get("summary") or {}
            assert summary.get("requirements") == 4, summary
            assert summary.get("verified") == summary.get("requirements"), summary
            assert all(row.get("tasks") and row.get("tests") and row.get("checks")
                       and row.get("artifacts") and row.get("events")
                       for row in trace.get("requirements") or []), trace
            print(f"[ok] 追溯矩阵：{summary['verified']}/{summary['requirements']} 条需求闭合，"
                  f"任务/测试/检查/产物/事件均可回查")

            status, receipt = request(base, "GET", f"/api/runs/{run['id']}/receipt")
            assert status == 200, receipt
            assert receipt.get("template") == "whitebox-10", receipt
            assert receipt["checks"]["passed"] == receipt["checks"]["total"], receipt
            assert receipt["defects"]["closed"] == receipt["defects"]["total"], receipt
            assert receipt["traceability"]["verified"] == 4, receipt
            print("[ok] 交付回执：门禁、缺陷、检查与追溯汇总一致")

            package = run.get("package") or {}
            persistence = (package.get("cold_start") or {}).get("persistence") or {}
            assert persistence.get("passed") and persistence.get("commands", 0) >= 4, persistence
            print(f"[ok] 冷启动跨进程持久化：{persistence['commands']} 次 CLI 调用后数据仍在")

            probe = {
                "id": run["id"],
                "nodes": [{"id": "coding", "artifact_ids": []}],
                "artifacts": [],
            }
            try:
                server.whitebox._write_file(
                    probe, "coding", "code", "../escape.py", "越界探针", "x")
                raise AssertionError("越界写入应当被拒绝")
            except WhiteboxError as error:
                assert error.code == "write_scope", error.code
            print("[ok] DiffGate 拒绝 ../ 越界写入")

            status, report = request(base, "GET", f"/api/runs/{run['id']}/implementation")
            assert status == 200 and "白盒交付报告" in report["markdown"]
            print("[ok] 实施报告接口可用")

            status, archive = request(base, "GET", f"/api/runs/{run['id']}/package")
            assert status == 200 and archive[:2] == b"PK", archive[:2]
            print(f"[ok] ZIP 交付包可下载：{len(archive)} 字节")

            status, strict = request(base, "POST", "/api/runs", {
                "title": "严格审核验证",
                "idea": "验证严肃场景的关键节点人工放行",
                "input_mode": "own",
                "flow": "whitebox",
                "review_policy": "strict",
            })
            strict = strict["run"] if isinstance(strict, dict) and "run" in strict else strict
            assert status == 201 and strict["review_policy"] == "strict", strict
            status, strict = request(base, "POST", f"/api/runs/{strict['id']}/actions", {
                "action": "run_all", "expected_version": strict["version"],
            })
            assert strict["status"] == "waiting_human", strict["status"]
            assert strict["waiting"]["next"] == "coding", strict["waiting"]
            print("[ok] 严格模式：设计评审后停在编码前人工关卡")
            status, strict = request(base, "POST", f"/api/runs/{strict['id']}/actions", {
                "action": "approve", "expected_version": strict["version"],
                "note": "确认测试计划与风险矩阵",
            })
            assert strict["status"] == "ready", strict["status"]
            status, strict = request(base, "POST", f"/api/runs/{strict['id']}/actions", {
                "action": "run_all", "expected_version": strict["version"],
            })
            assert strict["status"] == "waiting_human", strict["status"]
            assert strict["waiting"]["next"] == "release", strict["waiting"]
            status, strict = request(base, "POST", f"/api/runs/{strict['id']}/actions", {
                "action": "approve", "expected_version": strict["version"],
                "note": "确认缺陷核销与回归结果",
            })
            status, strict = request(base, "POST", f"/api/runs/{strict['id']}/actions", {
                "action": "run_all", "expected_version": strict["version"],
            })
            assert strict["status"] == "completed", strict["status"]
            print("[ok] 严格模式：两道人工关卡放行后完成封存复验")

            status, created = request(base, "POST", "/api/runs", {
                "title": "旧流程兼容验证",
                "idea": "验证旧六阶段流程不受白盒改造影响",
                "input_mode": "own",
            })
            legacy = created["run"] if isinstance(created, dict) and "run" in created else created
            assert status == 201 and not legacy["id"].startswith("wb-")
            assert legacy["stage"] == "S0" and legacy["node"] == "N01"
            print(f"[ok] 旧流程仍按 S0/N01 创建：{legacy['id']}")

            status, deleted = request(base, "DELETE", f"/api/runs/{run['id']}")
            assert status == 200 and deleted["deleted"] == run["id"]
            print("[ok] 白盒运行可删除")
        finally:
            server.shutdown()
            server.server_close()
    print("白盒流水线 HTTP 验证全部通过。")


if __name__ == "__main__":
    main()
