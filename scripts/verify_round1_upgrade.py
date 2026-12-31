"""Round 1 (1.9.5 -> 1.9.6) Acceptance Verification Suite for Heliu Platform.

Verifies all 8 P0 items from《合流平台研发升级方案》:
  A01: Single-source build metadata, stale tag block, locally verified packages only
  A02: Explicit workspace conflict selection, persisted choice, no auto-switch on restart
  A03: SHA-256 upgrade backup, mid-migration interrupt rollback, full integrity restore
  A04: Sanitized crash summary, in-place recovery preserving completed roles & pending audit
  B04: Concurrent budget enforcement (remaining=1 -> max 1 sent), shared across versions/restarts
  B05: Unsettled/pending request ID reconciliation, strict block against auto-redispatch
  C01: 7-link per-requirement traceability view (works on failed/in-progress AND completed runs)
  C02: Uncovered user requirement audit reproducing WB02 empty [] & 3-way gap classification
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import WorkbenchServer
from workflow import release_info, research, workspace_guard
from workflow.engine import WorkflowEngine
from workflow.provider import DemoProvider, ProviderError, _attempt_tracker
from workflow.store import RunStore, utcnow
from workflow.whitebox import WhiteboxEngine, stability, traceability_view
from workflow.whitebox.request_ledger import Ledger, _active, _lock


def http_json(port: int, method: str, path: str, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    headers = {"Host": f"127.0.0.1:{port}"}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        headers["Origin"] = f"http://127.0.0.1:{port}"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read().decode("utf-8")
    conn.close()
    return resp.status, json.loads(raw)


def verify_a01(port: int):
    version = release_info.read_version(ROOT)
    assert version == "1.9.6", f"expected 1.9.6, got {version}"

    # 1. Stale tag MUST block release
    for stale in ("v1.9.4-finance.2", "v1.9.5", "1.9.5"):
        try:
            release_info.validate_release_tag(version, stale)
            raise AssertionError(f"stale tag {stale} should be rejected")
        except ValueError as exc:
            assert "阻止发布" in str(exc), str(exc)

    # 2. Matching tag passes; unpublished tag hides stale release URL
    meta = release_info.build_metadata(ROOT, declared_tag=f"v{version}", published_tags=["v1.9.4-finance.2"])
    assert meta["version"] == "1.9.6"
    assert meta["about"]["version"] == "1.9.6"
    assert meta["has_release_page"] is False
    assert meta["release_url"] is None
    guide = release_info.render_download_guide(meta)
    assert "1.9.6" in guide and "v1.9.4-finance.2" not in guide

    # 3. Live /api/info and /api/health expose unified build metadata
    status, info = http_json(port, "GET", "/api/info")
    assert status == 200 and info["workspace"] is True
    assert info["build"]["version"] == "1.9.6"
    assert info["build"]["about"]["version"] == "1.9.6"
    status, health = http_json(port, "GET", "/api/health")
    assert status == 200 and health["build"]["version"] == "1.9.6"
    print("[ok] A01: 单一版本源 1.9.6、旧标签阻断发布、未发布标签隐藏旧链接")


def verify_a02():
    with tempfile.TemporaryDirectory(prefix="heliu-a02-") as tmp:
        root = Path(tmp)
        portable_db = root / "portable" / "Data" / "workflow.sqlite3"
        user_db = root / "user" / "Data" / "workflow.sqlite3"
        choice_file = root / "user" / "workspace-choice.json"

        # Seed portable DB with 2 projects, user DB with 1 project
        p_store = RunStore(portable_db)
        p_wb = WhiteboxEngine(p_store)
        p_wb.create_run(title="便携项目一", idea="测试项目一")
        p_wb.create_run(title="便携项目二", idea="测试项目二")

        u_store = RunStore(user_db)
        u_wb = WhiteboxEngine(u_store)
        u_wb.create_run(title="用户目录项目", idea="测试用户目录")

        # 1. First conflict detection lists both DBs with counts & latest timestamp
        res = workspace_guard.resolve_workspace(portable_db, user_db, choice_file)
        assert res["conflict"] is True and res["locked"] is False, res
        by_kind = {c["kind"]: c for c in res["candidates"]}
        assert by_kind["portable"]["project_count"] == 2 and by_kind["portable"]["run_count"] == 2
        assert by_kind["user"]["project_count"] == 1 and by_kind["user"]["latest_updated_at"]

        # 2. Persist explicit choice -> portable
        workspace_guard.save_workspace_choice(choice_file, portable_db, kind="portable")

        # 3. Simulate user DB gaining more runs & newer timestamp, then restart resolution
        time.sleep(0.05)
        u_wb.create_run(title="用户新增项目A", idea="后写入的项目A")
        u_wb.create_run(title="用户新增项目B", idea="后写入的项目B")
        after = workspace_guard.resolve_workspace(portable_db, user_db, choice_file)
        assert after["conflict"] is False and after["locked"] is True
        assert Path(after["selected"]).resolve() == portable_db.resolve(), after
        print("[ok] A02: 双库冲突列明项目数与更新时间，选定后重启绝不自动切库")


def verify_a03():
    with tempfile.TemporaryDirectory(prefix="heliu-a03-") as tmp:
        root = Path(tmp)
        data_dir = root / "Data"
        backup_root = root / "Backups"
        db_path = data_dir / "workflow.sqlite3"
        store = RunStore(db_path)
        wb = WhiteboxEngine(store)

        # Create parent & child version with attachment refs, budget ledger, pending request, and ZIP
        r1 = wb.create_run(title="澄账 V1", idea="校园财务报销原型", variant="finance", request_limit=10)
        r1_id = r1["id"]
        # Attach delivery ZIP and attachment refs to snapshot directly (verified archive)
        pkg_dir = data_dir / "whitebox" / r1_id / "delivery"
        pkg_dir.mkdir(parents=True, exist_ok=True)
        zip_path = pkg_dir / "chengzhang-v1.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("solution/README.md", "# 澄账交付包\n")
        zip_sha = sha256(zip_path.read_bytes()).hexdigest()

        st1 = store.get(r1_id)
        st1["attachments"] = [{"id": "att-1", "name": "报销制度.pdf", "sha256": "a" * 64}]
        st1["package"] = {
            "filename": "chengzhang-v1.zip",
            "path": "delivery/chengzhang-v1.zip",
            "sha256": zip_sha,
            "verified": True,
        }
        store.append(st1, "delivery.committed", "登记交付包与附件")

        # Insert 1 settled + 1 unsettled pending request in ledger
        with store._write_connection() as conn:
            conn.execute(
                "INSERT INTO model_requests(id,run_id,node_id,role,agent_id,channel,state,started_at,finished_at) "
                "VALUES('req-settled-1',?,'meeting','product','AG-01','api','succeeded',?,?)",
                (r1_id, utcnow(), utcnow()),
            )
            conn.execute(
                "INSERT INTO model_requests(id,run_id,node_id,role,agent_id,channel,state,started_at) "
                "VALUES('req-pending-99',?,'coding','backend','AG-02','cli','pending',?)",
                (r1_id, utcnow()),
            )

        # Create backup
        bk = workspace_guard.create_upgrade_backup(data_dir, backup_root, label="1.9.6-drill")
        assert bk["run_count"] == 1 and bk["pending_request_ids"] == ["req-pending-99"]
        assert bk["package_count"] == 1
        bk_dir = Path(bk["backup_dir"])
        manifest = json.loads((bk_dir / "backup-manifest.json").read_text(encoding="utf-8"))

        # 1. Fault-inject interrupted restore mid-way -> original workspace MUST stay intact
        try:
            workspace_guard.restore_upgrade_backup(bk_dir, data_dir, simulate_interrupt_after=1)
            raise AssertionError("expected InterruptedError")
        except InterruptedError:
            pass
        intact = workspace_guard.verify_workspace_integrity(data_dir, manifest, check_db_bytes=False)
        assert intact["passed"] is True, intact

        # 2. Simulate corrupted upgrade (wipe DB & delivery zip), then restore cleanly
        zip_path.unlink()
        db_path.write_bytes(b"corrupted")
        restored = workspace_guard.restore_upgrade_backup(bk_dir, data_dir)
        v = restored["verification"]
        assert restored["restored"] is True and v["passed"] is True, v
        assert all(v[k] for k in ("versions_ok", "budget_ok", "pending_requests_ok", "attachments_ok", "packages_ok"))
        assert sha256(zip_path.read_bytes()).hexdigest() == zip_sha
        print("[ok] A03: 升级备份、迁移中断回滚、全量恢复与版本/预算/未结请求/附件/交付包核验全部通过")


def verify_a04(port: int, server: WorkbenchServer):
    data_dir = Path(server.engine.store.path).parent
    raw_log = (
        "Traceback:\n"
        r"File C:\Users\GXR\Desktop\workflow-11\app.py line 42\n"
        "Authorization: Bearer tok_supersecret1234567890\n"
        "RuntimeError: upstream failed with sk-abcdef1234567890secret"
    )
    rec = workspace_guard.record_crash_summary(data_dir, 1, raw_log, route="/#team?run=wb-demo&node=WB06")
    assert "sk-abcdef" not in rec["summary"]
    assert "tok_supersecret" not in rec["summary"]
    assert r"C:\Users\GXR" not in rec["summary"]
    assert "[已脱敏凭据]" in rec["summary"] and "[本机路径]" in rec["summary"]

    # Simulate unexpected crash mid-node with 1 finished role and 1 interrupted role
    wb = server.whitebox
    run = wb.create_run(title="异常恢复演练", idea="模拟后端中断原地恢复", variant="finance", request_limit=10)
    rid = run["id"]
    state = wb.store.get(rid)
    node = state["nodes"][1]  # WB02 meeting
    node.update(status="running", attempt=1, agent_ids=["AG-01", "AG-02"])
    state["status"] = "running"
    state["stage"] = "meeting"
    state["node"] = "WB02"
    state["agent_runs"] = [
        {"id": "AG-01", "node": "meeting", "role": "product", "status": "completed", "summary": "产品席已完成"},
        {"id": "AG-02", "node": "meeting", "role": "architect", "status": "running", "summary": ""},
    ]
    wb.store.append(state, "node.started", "模拟中断前节点运行中")
    with wb.store._write_connection() as conn:
        conn.execute(
            "INSERT INTO model_requests(id,run_id,node_id,role,agent_id,channel,state,started_at) "
            "VALUES('req-crash-a04',?,'meeting','architect','AG-02','cli','started',?)",
            (rid, utcnow()),
        )

    # Trigger recovery (as happens on backend restart/reconnect)
    wb.recover_interrupted()
    recovered = wb.get_run(rid)
    # Completed role AG-01 is retained (not wiped or re-dispatched)
    ag1 = next(a for a in recovered["agent_runs"] if a["id"] == "AG-01")
    ag2 = next(a for a in recovered["agent_runs"] if a["id"] == "AG-02")
    assert ag1["status"] == "completed", ag1
    assert ag2["status"] == "failed", ag2
    # Pending request surfaced for reconciliation first
    assert "req-crash-a04" in (recovered.get("pause") or {}).get("pending_request_ids", []), recovered.get("pause")

    # Recovery API reports sanitized crash summary + unsettled runs + auto_redispatch=False
    status, payload = http_json(port, "GET", "/api/workspace/recovery")
    assert status == 200 and payload["auto_redispatch"] is False
    assert payload["last_crash"]["route"] == "/#team?run=wb-demo&node=WB06"
    assert any("req-crash-a04" in pr["pending_request_ids"] for pr in payload["pending_runs"]), payload
    print("[ok] A04: 异常摘要脱敏落盘、重启保留已完成角色、先对账未结请求、API 正确返回恢复信息")


def verify_b04():
    with tempfile.TemporaryDirectory(prefix="heliu-b04-") as tmp:
        db_path = Path(tmp) / "workflow.sqlite3"
        store = RunStore(db_path)
        wb = WhiteboxEngine(store)

        v1 = wb.create_run(title="预算并发 V1", idea="测试预算并发治理", variant="finance", request_limit=2)
        # Create sibling/child version v2 sharing v1's budget family
        st2 = wb.store.get(v1["id"])
        v2_id = "wb-b04-child"
        child = dict(st2, id=v2_id, title="预算并发 V2", budget_parent=v1["id"], version=0)
        store.append(child, "run.created", "新建子版本")
        wb.ledger.ensure_family(v2_id, parent_id=v1["id"], limit=2)

        # Consume 1 slot first so remaining == 1
        with wb.ledger.track(v1["id"], "meeting", "product", "AG-01", 2):
            _attempt_tracker.get()("api", lambda: {"usage": {"total_tokens": 100}})
        assert wb.ledger.summary(v1["id"], 2)["remaining"] == 1
        assert wb.ledger.summary(v2_id, 2)["remaining"] == 1

        # Fire 2 concurrent dispatches across v1 and v2 with remaining == 1
        barrier = threading.Barrier(2)
        dispatched = []
        errors = []
        lock = threading.Lock()

        def worker(target_run, role_name):
            barrier.wait()
            try:
                with wb.ledger.track(target_run, "coding", role_name, "AG-02", 2):
                    def send():
                        with lock:
                            dispatched.append((target_run, role_name))
                        time.sleep(0.05)
                        return {"usage": {"total_tokens": 50}}
                    _attempt_tracker.get()("api", send)
            except ProviderError as err:
                with lock:
                    errors.append(err.reason)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, v1["id"], "backend")
            f2 = pool.submit(worker, v2_id, "frontend")
            f1.result()
            f2.result()

        assert len(dispatched) == 1, f"expected max 1 dispatch, got {dispatched}"
        assert errors == ["budget_exhausted"], f"expected 1 budget_exhausted, got {errors}"

        # Simulate restart & model switch -> re-open Store & Ledger from disk
        store2 = RunStore(db_path)
        ledger2 = Ledger(store2)
        s1 = ledger2.summary(v1["id"], 2)
        s2 = ledger2.summary(v2_id, 2)
        assert s1["used"] == 2 and s1["remaining"] == 0 and s1["shared"] is True
        assert s2["used"] == 2 and s2["remaining"] == 0 and s2["shared"] is True
        print("[ok] B04: 剩余 1 次预算双线程跨版本并发仅发出 1 次，重启后共享账本保持一致")


def verify_b05():
    with tempfile.TemporaryDirectory(prefix="heliu-b05-") as tmp:
        db_path = Path(tmp) / "workflow.sqlite3"
        store = RunStore(db_path)
        wb = WhiteboxEngine(store)
        run = wb.create_run(title="未结请求对账", idea="测试中断后不自动重发", variant="finance", request_limit=5)
        rid = run["id"]

        # 1. Request interrupted after send before response (transport_unknown)
        try:
            with wb.ledger.track(rid, "meeting", "product", "AG-01", 5):
                def broken_send():
                    raise ProviderError("连接中断", reason="transport_unknown")
                _attempt_tracker.get()("api", broken_send)
            raise AssertionError("should raise receipt_pending")
        except ProviderError as err:
            assert err.reason == "receipt_pending", err.reason
            assert "待核对请求编号" in str(err), str(err)

        # 2. Simulate restart (fresh Ledger) -> exact pending request ID displayed, auto-dispatch blocked
        ledger2 = Ledger(RunStore(db_path))
        summary = ledger2.summary(rid, 5)
        assert summary["pending"] == 1 and len(summary["pending_request_ids"]) == 1, summary
        pending_id = summary["pending_request_ids"][0]
        assert summary["pending_requests"][0]["role"] == "product"

        called = []
        try:
            with ledger2.track(rid, "meeting", "architect", "AG-02", 5):
                _attempt_tracker.get()("api", lambda: called.append(1) or {})
            raise AssertionError("auto dispatch must be blocked while pending")
        except ProviderError as err:
            assert err.reason == "receipt_pending"
            assert pending_id in str(err), str(err)
        assert called == [], "must NEVER automatically redispatch while pending"

        # 3. Acknowledge unblocks without refunding usage
        acked = ledger2.acknowledge(rid)
        assert acked == 1
        after = ledger2.summary(rid, 5)
        assert after["pending"] == 0 and after["acknowledged"] == 1 and after["used"] == 1
        print("[ok] B05: 中断后展示精确未结请求编号、严禁自动重发、确认后不退还已消耗额度")


def verify_c01_and_c02(port: int, server: WorkbenchServer):
    wb = server.whitebox

    # --- C02 Part 1: Reproduce WB02 empty mapping [] & 3-way gap classification ---
    fake_report = {
        "plan": {"channel": "split_web"},
        "sources": [{"id": "S1", "requirement": "R1", "sha256": "1" * 64}],
    }
    acceptance = [
        "取消预约后原号源必须立即可被其他用户重新预约",
        "页面整体要尽量美观好用一些",
        "刷新后仍只显示本人预约",
    ]
    data_with_empty = {
        "decisions": {"S1": {"action": "adopt", "reason": "采纳标准预约状态机与号源回滚机制。"}},
        "mapping": [[], [], ["R1"]],
    }
    try:
        research.validate_decisions(data_with_empty, fake_report, acceptance)
        raise AssertionError("expected CoverageGapError for empty mapping []")
    except research.CoverageGapError as err:
        audit = err.audit
        by_stmt = {item["statement"]: item for item in audit["items"]}
        assert by_stmt[acceptance[0]]["category"] == "missing_implementation", by_stmt[acceptance[0]]
        assert by_stmt[acceptance[0]]["category_label"] == "缺少实现"
        assert by_stmt[acceptance[1]]["category"] == "ambiguous_phrasing", by_stmt[acceptance[1]]
        assert by_stmt[acceptance[1]]["category_label"] == "表述有歧义"
        assert acceptance[0] in str(err) and acceptance[1] in str(err)

    # --- C01 & C02 Part 2: Failed Xuesong-style run exposes 7-link trace + missing links + missing_verification ---
    run = wb.create_run(
        title="雪松预约故障复现",
        idea="医院门诊预约系统，要求只能取消自己的预约，刷新后仍只显示本人预约。",
        variant="web",
    )
    rid = run["id"]
    state = wb.store.get(rid)
    state["status"] = "failed"
    state["stage"] = "coding"
    state["node"] = "WB06"
    state["architecture"] = {
        "acceptance": [
            "只能取消自己的预约",
            "刷新后仍只显示本人预约",
            "页面整体要尽量美观好用一些",
        ]
    }
    state["spec"] = {
        "requirements": [
            {"id": "R1", "title": "本人预约与权限隔离", "acceptance": "只能取消自己的预约，刷新后仍只显示本人预约"},
            {"id": "R2", "title": "取消释放号源", "acceptance": "取消预约后原号源立即可被重新预约"},
        ],
        "mapping": [
            {"expectation": "只能取消自己的预约", "contracts": ["R1"]},
            {"expectation": "刷新后仍只显示本人预约", "contracts": ["R1"]},
            {"expectation": "页面整体要尽量美观好用一些", "contracts": []},
        ],
    }
    state["work_plan"] = [
        {"id": "T1", "title": "预约与取消接口", "role": "backend", "path": "backend/server.py", "requirement_ids": ["R1"]},
    ]
    state["artifacts"] = [
        {"id": "A1", "node": "coding", "kind": "code", "path": "solution/backend/server.py", "sha256": "b" * 64},
    ]
    wb.store.append(state, "node.failed", "模拟编码后未执行测试即失败")

    # GET /api/runs/{id}/traceability MUST return 200 (NOT 409) on failed run!
    status, trace = http_json(port, "GET", f"/api/runs/{rid}/traceability")
    assert status == 200, (status, trace)
    r1_row = next(r for r in trace["requirements"] if r["id"] == "R1")
    chain = r1_row["chain"]
    assert set(chain.keys()) == {"user_quote", "clause", "tasks", "sources", "tests", "evidence", "package"}
    assert "只能取消自己的预约" in chain["user_quote"]["quotes"]
    assert "刷新后仍只显示本人预约" in chain["user_quote"]["quotes"]
    assert chain["clause"]["present"] is True
    assert chain["tasks"]["present"] is True
    assert chain["sources"]["present"] is True
    assert chain["tests"]["present"] is False
    assert chain["evidence"]["present"] is False
    assert chain["package"]["present"] is False
    assert set(["测试", "证据", "最终包摘要"]).issubset(set(r1_row["missing_links"])), r1_row["missing_links"]

    # Coverage audit distinguishes missing_verification (R1 has code/tasks but no tests) & ambiguous_phrasing
    cov = trace["coverage_audit"]
    cov_by_stmt = {item["statement"]: item for item in cov["items"]}
    assert cov_by_stmt["只能取消自己的预约"]["category"] == "missing_verification", cov_by_stmt["只能取消自己的预约"]
    assert cov_by_stmt["刷新后仍只显示本人预约"]["category"] == "missing_verification"
    assert cov_by_stmt["页面整体要尽量美观好用一些"]["category"] == "ambiguous_phrasing"
    assert cov["counts"]["missing_verification"] == 2
    assert cov["counts"]["ambiguous_phrasing"] == 1

    # --- C01 Part 3: Complete whitebox run closes all 7 links AND keeps legacy verified==4 ---
    done_run = wb.create_run(title="完整链路验真", idea="任务看板与本地清单工具", variant="cli")
    done_run = wb.run_all(done_run["id"])
    assert done_run["status"] == "completed", done_run.get("error")
    status, full_trace = http_json(port, "GET", f"/api/runs/{done_run['id']}/traceability")
    assert status == 200 and full_trace["summary"]["verified"] == 4
    live_rows = full_trace["requirement_trace"]["requirements"]
    assert len(live_rows) == 4 and all(r["complete"] and r["missing_links"] == [] for r in live_rows), live_rows
    print("[ok] C01 & C02: 失败与完成运行均输出 7 环逐条追踪与缺失标记，准确区分缺少实现/缺少验证/表述有歧义")


    # --- Workspace HTTP endpoints check (A02 + A03) ---
    status, ws_st = http_json(port, "GET", "/api/workspace/status")
    assert status == 200 and ws_st["active_db"], ws_st
    status, bk_res = http_json(port, "POST", "/api/workspace/backup", {"label": "http-drill"})
    assert status == 201 and Path(bk_res["backup_dir"]).is_dir(), bk_res
    status, bk_list = http_json(port, "GET", "/api/workspace/backups")
    assert status == 200 and len(bk_list["backups"]) >= 1, bk_list
    status, denied = http_json(port, "POST", "/api/workspace/restore", {"backup_dir": str(ROOT)})
    assert status == 403 and denied["error"]["code"] == "invalid_backup_dir", (status, denied)
    print("[ok] HTTP 工作区接口：status / backup / backups / restore 路径防护全部通过")


def main():
    with tempfile.TemporaryDirectory(prefix="heliu-round1-") as tmp:
        db_path = Path(tmp) / "Data" / "workflow.sqlite3"
        engine = WorkflowEngine(RunStore(db_path), DemoProvider())
        server = WorkbenchServer(0, engine, "demo", DemoProvider.model_tiers, offline=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_port
            verify_a01(port)
            verify_a02()
            verify_a03()
            verify_a04(port, server)
            verify_b04()
            verify_b05()
            verify_c01_and_c02(port, server)
        finally:
            server.shutdown()
            server.server_close()
    print("\nALL ROUND 1 (1.9.6) ACCEPTANCE CHECKS PASSED (8/8: A01, A02, A03, A04, B04, B05, C01, C02)")


if __name__ == "__main__":
    main()
