"""Exercise the actual ten-stage template with no connected model or user database."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

cli = argparse.ArgumentParser()
cli.add_argument("--backend", type=Path, default=Path(__file__).resolve().parents[1])
cli.add_argument("--output", type=Path)
opts = cli.parse_args()
sys.path.insert(0, str(opts.backend.resolve()))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_preview_session import check_preview
from workflow.store import RunStore
from workflow.whitebox import WhiteboxEngine


def verify():
    with tempfile.TemporaryDirectory() as directory:
        engine = WhiteboxEngine(RunStore(Path(directory) / "local.db"))
        run = engine.create_run("知衡 · 校园财务", "做一个学校财务系统，前后端分离，支持报销、预算、数据可视化和审计。",
                                variant="finance", review_policy="strict")
        state = engine.run_all(run["id"])
        for stage in ("design_review", "review"):
            assert state["status"] == "waiting_human" and state["stage"] == stage, (state["stage"], state["error"])
            engine.command(run["id"], "approve", state["version"])
            state = engine.run_all(run["id"])
        assert state["status"] == "completed", (state["stage"], state["error"])
        assert state["progress"]["completed"] == 10 and state["package"]["verified"]
        assert state["delivery_status"] == "verified" and state["budget"]["used"] == 0
        payload, _ = engine.package_bytes(run["id"])
        check_preview(engine, state)
        assert "校园财务" in engine.report_markdown(run["id"])
        print(json.dumps({"sha256": state["package"]["sha256"], "api": state["test_summary"]["api"]["tests"],
                          "e2e": state["test_summary"]["e2e"]["tests"],
                          "cold": state["package"]["cold_start"]["tests"], "nodes": state["progress"]}))
        if opts.output:
            opts.output.write_bytes(payload)


if __name__ == "__main__":
    verify()
