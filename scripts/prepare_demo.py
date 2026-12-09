# -*- coding: utf-8 -*-
"""一键准备课堂演示：在同一个 SQLite 库中生成四条可回查的运行，并启动工作台。

用法：
    python scripts/prepare_demo.py               # 生成数据 + 启动服务（默认 8765）
    python scripts/prepare_demo.py --prepare-only  # 只生成数据
    python scripts/prepare_demo.py --port 8788     # 换端口

数据固定在 data/demo.sqlite3，生成后也可以随时用：
    python app.py --db data/demo.sqlite3
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import WorkbenchServer  # noqa: E402
from workflow.engine import WorkflowEngine, WorkflowError  # noqa: E402
from workflow.provider import DemoProvider  # noqa: E402
from workflow.store import RunStore  # noqa: E402


class BlockingProvider(DemoProvider):
    """让 product / technology 两席明确反对并留下阻塞异议，用来演示 G1 不放行。"""

    def generate(self, role, instruction, payload, tier):
        result = super().generate(role, instruction, payload, tier)
        if payload.get("kind") == "critique" and role in ("product", "technology"):
            data = result.setdefault("data", {})
            data["stance"] = "oppose"
            claims = payload.get("claims") or []
            if claims:
                # claim_id 必须真实存在，否则引擎会判为无效输出并丢弃整份质疑。
                data["objections"] = [{
                    "type": "fact", "blocking": True,
                    "summary": f"现有证据不足以支撑该方向，暂不同意推进（{role}）。",
                    "claim_id": claims[0]["id"],
                }]
        return result


def drive(engine, run_id, stop_at=None, limit=60, resolve_blocked=False):
    """逐步推进；每步都重新读快照，避免版本过期。"""
    steps = 0
    resolved = 0
    for _ in range(limit):
        run = engine.get_run(run_id)
        if stop_at and run.get("node") == stop_at:
            break
        if run.get("status") in ("completed", "cancelled"):
            break
        if run.get("status") == "blocked":
            if not resolve_blocked or resolved >= 3:
                break
            actions = run.get("allowed_actions") or []
            action = next((a for a in ("run_auto", "delegate", "resolve_objection")
                           if a in actions), None)
            if not action:
                break
            resolved += 1
        else:
            actions = run.get("allowed_actions") or []
            if not actions:
                break
            if run.get("status") == "waiting_human":
                action = "approve" if "approve" in actions else None
            elif "advance" in actions:
                action = "advance"
            else:
                action = actions[0]
            if not action:
                break
        try:
            engine.command(run_id, action, run["version"], note="演示预置推进")
        except WorkflowError:
            break
        steps += 1
    return engine.get_run(run_id), steps


def prepare(db_path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()  # 每次重新准备，保证四条演示数据干净可复现
    store = RunStore(db_path)
    provider = DemoProvider()
    engine = WorkflowEngine(store, provider)

    print("生成演示数据（四条轨迹）…", flush=True)
    manifest = []

    # 1 正常走通：自动确认所有人工节点，推到交付阶段
    run = engine.create_run("演示1·正常走通", "为小组交付一个能回查每个决定的工作台")
    final, steps = drive(engine, run["id"])
    manifest.append({"key": "normal", "title": run["title"], "id": run["id"],
                     "node": final["node"], "status": final["status"], "steps": steps})

    # 2 门禁阻塞：质疑席持续阻塞，G1 应不放行
    blocked_engine = WorkflowEngine(store, BlockingProvider())
    run = blocked_engine.create_run("演示2·门禁阻塞", "设计一个可追溯的协作工作台")
    final, steps = drive(blocked_engine, run["id"], resolve_blocked=True)
    manifest.append({"key": "blocked", "title": run["title"], "id": run["id"],
                     "node": final["node"], "status": final["status"], "steps": steps})

    # 3 人工裁决：停在 HITL-2 价值取舍待办，留给现场点击
    run = engine.create_run("演示3·人工裁决", "设计一个范围需要取舍的协作工作台")
    final, steps = drive(engine, run["id"], stop_at="N09")
    manifest.append({"key": "manual", "title": run["title"], "id": run["id"],
                     "node": final["node"], "status": final["status"], "steps": steps})

    # 4 断点恢复：停在讨论中途，演示关闭浏览器后续跑
    run = engine.create_run("演示4·断点恢复", "设计一个支持中途恢复的协作工作台")
    final, steps = drive(engine, run["id"], stop_at="N07")
    manifest.append({"key": "resume", "title": run["title"], "id": run["id"],
                     "node": final["node"], "status": final["status"], "steps": steps})

    manifest_path = ROOT / "data" / "demo-manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"演示库：{db_path}", flush=True)
    for item in manifest:
        print(f"  {item['key']:8} {item['id']}  node={item['node']} "
              f"status={item['status']} steps={item['steps']}", flush=True)
    print(f"清单：{manifest_path}", flush=True)
    return engine, provider, manifest


def main():
    parser = argparse.ArgumentParser(description="准备第11组课堂演示数据与工作台。")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "demo.sqlite3")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()

    engine, provider, manifest = prepare(args.db)
    if args.prepare_only:
        return 0

    provider_name = getattr(provider, "mode", "demo")
    with WorkbenchServer(args.port, engine, provider_name,
                         getattr(provider, "model_tiers", {})) as server:
        print(f"工作台 http://127.0.0.1:{server.server_port}  |  模型模式 {provider_name}", flush=True)
        print("按 Ctrl+C 停止。", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
