"""Offline version chain, using the real conversation, dispatch and package gates."""
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import os
import subprocess

from workflow.conversation import converse, read_chat
from workflow.store import RunStore
from workflow.whitebox import WhiteboxEngine, component_update, contracts, split, versions


def check_iterations(base, web, desktop=False):
    class Planner(base):
        calls = []

        def generate(self, role, prompt, payload, tier):
            seed = "会议室预约" + ("前后端分离" if web else "只要接口")
            proposal = super().generate(role, prompt, dict(payload, message=seed), tier)
            design = proposal["data"]["architecture"]
            message = payload["message"]
            if "配色" in message:
                # A stray model suggestion must not silently rename the product.
                design.update(edits=["theme", "brand"], theme="amber", brand="越界改名")
            if "统计" in message:
                design.update(edits=["analytics"], analytics="category_usage")
            if "验收条件" in message:
                design["acceptance"].append("取消后允许再次预订")
            return proposal

        def prepare_web_job(self, role, prompt, data):
            call, route, model, cached = super().prepare_web_job(role, prompt, data)
            def wrapped():
                response = call()
                if data["node"] == "meeting" and role == "product" and len(data["architecture"]["acceptance"]) == 3:
                    response["data"]["mapping"].append(["R3"])
                return response
            return wrapped, route, model, cached

    with TemporaryDirectory(prefix="heliu-preview-", ignore_cleanup_errors=True) as tmp:
        provider = Planner()
        data = Path(tmp)/"AppData/Local/Heliu/Data"
        data.mkdir(parents=True)
        engine = WhiteboxEngine(RunStore(data/"workflow.sqlite3"), provider=lambda:provider)

        def request(message, parent=None):
            payload = dict(message=message, request_limit=100)
            if parent:
                thread = read_chat(engine.store, project=parent["id"])
                payload.update(source_id=parent["id"], offset=len(thread["rows"]))
            return converse(engine, payload)

        def finish(message, parent=None):
            response = request(message, parent)
            assert "run" in response, response["answer"]
            state = engine.run_all(response["run"]["id"])
            assert state["status"] == "completed", (state["stage"], state.get("error"))
            assert state["delivery_status"] == "verified"
            assert state["package"]["cold_start"]["passed"] and state["package"]["cold_probe"]["passed"]
            if parent:
                assert state["replan"]["parent"] == state["budget_parent"] == parent["id"]
                assert state["package"]["sha256"] != parent["package"]["sha256"]
                assert state["component_update"]["status"] == "assembled", state["component_update"]
                assert state["test_summary"]["api"]["source_hash"] != parent["test_summary"]["api"]["source_hash"]
                split.verify_contract(state, split.get_profile(state))
            coding = {a["role"]: sorted(a["context"]["project_files"]) for a in state["agent_runs"]
                      if a["node"] == "coding"}
            print(message, coding, "cold OK", flush=True)
            return state, coding

        first, _ = finish("做一个会议室预约项目")
        original = engine.package_bytes(first["id"])
        before = len(provider.calls)
        assert "run" not in request("保持原样", first)
        assert len(provider.calls) == before
        parent = first
        if web:
            parent, roles = finish("只改配色为琥珀色", first)
            assert roles == {"style":["frontend/style.css"]} and parent["brand"] == first["brand"]
            assert len(parent["component_update"]["retained"]) == 4
            assert {t["id"] for t in parent["work_plan"] if t["component_scope"]["action"]=="change"} == {"T4"}
        stats, roles = finish("增加分类占用统计", parent)
        assert "U1" in {t["id"] for t in stats["work_plan"]}
        assert "backend/server.py" in roles["logic"]
        assert "test_utilization" in stats["test_summary"]["api"]["checks"]
        if web:
            assert roles["style"] == ["frontend/style.css"]
            assert all(f.startswith("frontend/") for f in roles["markup"])
            assert "frontend/style.css" not in roles["logic"]
        criteria, roles = finish("新增验收条件，取消后允许再次预订", stats)
        assert roles == {} and not criteria["component_update"]["changed"]
        assert len(criteria["spec"]["mapping"]) == 3
        diff = versions.history(engine.store, criteria["id"])["diff"]
        assert not diff["files"] and not diff["requirements"]
        assert len(diff["commitments"]) == 1 and diff["commitments"][0]["after"]["contracts"] == ["R3"]
        assert engine.package_bytes(first["id"]) == original
        for key in ("components","package"):
            damaged = deepcopy(stats)
            damaged["replan"].pop(key)
            try:
                component_update.verify(damaged, split.sources(stats))
            except contracts.EvidenceError:
                continue
            raise AssertionError("missing baseline was accepted")
        print("PASS component dispatch, no-op, changed acceptance, retest, sealed base and budget parent")
        if desktop and web:
            root = Path(__file__).resolve().parents[1]
            subprocess.run(["node", "scripts/verify_showcase.cjs"], cwd=root, check=True,
                           env=dict(os.environ, HELIU_TEST_MARKET_ROOT=tmp, HELIU_TEST_ITERATION=criteria["id"],
                                    HELIU_TEST_THEME=parent["id"]))
