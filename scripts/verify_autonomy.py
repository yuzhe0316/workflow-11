"""离线验证人工确认与自动接手。所有运行、文件、测试均使用临时目录。"""

from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workflow.store import RunStore
from workflow.whitebox.engine import WhiteboxEngine, WhiteboxError


def expect_conflict(engine, run, action, code, **options):
    version = options.pop("expected_version", run["version"])
    try:
        engine.command(run["id"], action, expected_version=version, **options)
    except WhiteboxError as exc:
        assert (exc.status, exc.code) == (409, code), (exc.status, exc.code)
    else:
        raise AssertionError(f"{action} 应被拒绝")
    assert engine.get_run(run["id"])["version"] == run["version"]


def at_first_gate(engine):
    run = engine.create_run("自动推进验证", "离线需求看板", review_policy="strict")
    assert "auto_continue" not in run["allowed_actions"]
    expect_conflict(engine, run, "auto_continue", "action_not_allowed")
    gate = engine.command(run["id"], "run_all", run["version"])
    assert gate["status"] == "waiting_human" and gate["waiting"]["next"] == "coding", gate["error"]
    assert {"auto_continue", "approve", "cancel"} <= set(gate["allowed_actions"])
    assert engine.run_all(gate["id"])["version"] == gate["version"]
    expect_conflict(engine, gate, "run_all", "action_not_allowed")
    expect_conflict(engine, gate, "auto_continue", "version_conflict", expected_version=run["version"])
    return gate


def takeover(engine, gate):
    run_id, version = gate["id"], gate["version"]
    result = engine.command(run_id, "auto_continue", version, command_id="switch")
    assert result["review_policy"] == result["orchestration"]["router"]["review_policy"] == "auto"
    assert result["participation"] == "auto" and result["waiting"] is None
    switches = [e for e in result["events"] if e["details"].get("decision") == "auto_continue"]
    assert len(switches) == 1
    event = switches[0]
    assert event["type"] == "decision.automatic" and event["details"]["skipped_human"]
    assert event["details"]["request_id"] == "HR-" + gate["node"]
    assert event["details"]["previous_policy"] == "strict"
    assert engine.get_run(run_id, at=version)["review_policy"] == "strict"
    assert engine.get_run(run_id, at=event["seq"])["review_policy"] == "auto"
    assert engine.store.receipt(run_id, "switch")["seq"] == event["seq"]
    replay = engine.command(run_id, "auto_continue", version, command_id="switch")
    assert replay["version"] == result["version"]  # 即使运行失败，重传也不能触发重试。
    expect_conflict(engine, result, "approve", "duplicate_command", command_id="switch")
    expect_conflict(engine, result, "auto_continue", "action_not_allowed")
    return result


def main():
    with tempfile.TemporaryDirectory(prefix="heliu-autonomy-") as folder:
        engine = WhiteboxEngine(RunStore(Path(folder) / "test.sqlite3"))
        result = takeover(engine, at_first_gate(engine))
        assert result["status"] == "completed" and result["package"]["verified"], result["error"]
        assert all(c["passed"] for c in result["checks"]) and all(d["status"] == "closed" for d in result["defects"])
        assert sum(e["type"] == "human.requested" for e in result["events"]) == 1
        assert not any(e["type"] == "human.approved" for e in result["events"])
        print("[ok] 设计评审后一次接手，保留自动检查、缺陷核销、冷启动复验和独立的决策记录")

        gate = at_first_gate(engine)
        ready = engine.command(gate["id"], "approve", gate["version"], command_id="manual")
        assert ready["status"] == "ready" and ready["review_policy"] == "strict"
        assert engine.command(gate["id"], "approve", gate["version"], command_id="manual")["version"] == ready["version"]
        second = engine.run_all(gate["id"], ready["version"])
        assert second["status"] == "waiting_human" and second["waiting"]["next"] == "release", second["error"]
        expect_conflict(engine, second, "auto_continue", "duplicate_command", command_id="manual")
        result = takeover(engine, second)
        assert result["status"] == "completed" and result["package"]["verified"], result["error"]
        assert sum(e["type"] == "human.approved" for e in result["events"]) == 1
        print("[ok] 只放行本次时第二关继续等待，第二关仍可改为全自动，命令重传不重复执行")

        gate = at_first_gate(engine)
        (engine._workspace(gate) / "artifacts" / "spec.json").write_text("{}", encoding="utf8")
        blocked = takeover(engine, gate)
        assert blocked["status"] == "failed" and not blocked["package"]
        assert blocked["stage"] == "coding" and not any(a["node"] == "coding" for a in blocked["agent_runs"])
        print("[ok] 等待期间规格被更改，自动接手后停止于编码前，无交付包")


if __name__ == "__main__":
    main()
