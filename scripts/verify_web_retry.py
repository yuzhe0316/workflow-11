"""Exercise a persisted developer workflow with intercepted HTTP. No live model calls."""
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.control_store import ControlStore
from workflow.model_hub import ModelHub
from workflow.provider import DemoProvider
from workflow.store import RunStore
from workflow.whitebox.engine import WhiteboxEngine


def verify(root):
    path = root / "runs.db"
    hub = ModelHub(ControlStore(path), DemoProvider())
    service = hub.action(dict(action="save", name="fixture", url="https://api.deepseek.com",
                              model="deepseek-flash", key="unused-local-credential"))["services"][0]["id"]
    calls = []
    clipped = {"pm", "test_lead", "logic"}

    def respond(request, timeout):
        body = json.loads(request.data)
        payload = json.loads(body["messages"][-1]["content"])
        role, stage = payload["seat"], payload["node"]
        calls.append(role)
        result = {"summary": role}
        if stage == "meeting":
            result.update(must_have=["按钮"], concerns=[])
        if stage == "spec":
            result.update(title="计数", requirements=[dict(title="点击", acceptance="增加", element="add")])
        if stage == "planning":
            result.update(markup="按钮", style="配色", logic="点击", hours=dict(markup=1, style=1, logic=1))
        if stage == "design_review":
            assert "仅此一个字段" in body["messages"][0]["content"]
        if stage == "coding":
            result["code"] = {"markup": '<button id="add">增加</button>', "style": "button{color:red}",
                              "logic": "/*" + "x" * 42000 + "*/"}[role]
        cutoff = role in clipped and calls.count(role) == 1
        # Even syntactically valid JSON with a truncation signal must be rejected.
        choice = dict(message=dict(content=json.dumps(result), reasoning_content="private fixture"),
                      finish_reason="length" if cutoff else "stop")
        envelope = dict(choices=[choice], usage=dict(prompt_tokens=100, completion_tokens=body["max_tokens"] if cutoff else 20))
        return io.BytesIO(json.dumps(envelope).encode())

    def restart():
        return WhiteboxEngine(RunStore(path), provider=lambda: hub)

    with patch("workflow.provider._open_request", side_effect=respond):
        engine = restart()
        rid = engine.create_run("计数器", "计数", variant="custom", review_policy="strict",
                                service_id=service, model="deepseek-flash")["id"]
        state = engine.run_all(rid)
        assert state["stage"] == "planning" and state["status"] == "failed"
        assert "长度上限" in state["error"]
        rows = state["agent_runs"]
        assert rows[4]["usage"]["completion_tokens"] == rows[4]["usage"]["output_limit"] == 32768
        assert rows[4]["model"] == "deepseek-flash" and rows[4]["output"]["_reason"] == "output_limit"
        state = restart().run_all(rid)
        assert calls.count("pm") == 2 and calls.count("estimator") == calls.count("scheduler") == 1
        assert state["status"] == "failed" and state["stage"] == "design_review"
        hub.action(dict(action="bind", id="design_review.risk_manager", memory="变化后应重跑这个角色"))
        previous = len(calls)
        state = restart().command(rid, "retry")
        assert sorted(calls[previous:]) == ["risk_manager", "test_lead"]
        assert state["status"] == "waiting_human" and state["stage"] == "design_review"
        assert state["design_review"] == ["test_lead", "risk_manager", "reviewer"]
        assert len(state["nodes"][4]["reused_agent_ids"]) == 1
        assert "private fixture" not in json.dumps(state) and "unused-local-credential" not in json.dumps(state)
        engine.command(rid, "approve")
        state = engine.step(rid)
        assert state["stage"] == "coding" and state["status"] == "failed"
        assert not state.get("sources") and not state["package"]
        state = restart().command(rid, "retry")
        assert state["nodes"][5]["status"] == "completed"
        assert calls.count("markup") == calls.count("style") == 1 and calls.count("logic") == 2
        assert len(state["sources"]["logic"]) > 40000
        assert len(state["nodes"][5]["reused_agent_ids"]) == 2
        assert engine.step(rid)["nodes"][6]["status"] == "completed"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder))
    print("PASS truncation, role-specific resume, binding invalidation, approval, long file and static checks")
