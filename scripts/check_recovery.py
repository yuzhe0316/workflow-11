"""Fault injection on real engine state, using only a disposable project and local model fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from collections import Counter
from copy import deepcopy
import os
from hashlib import sha256
import subprocess

from workflow.conversation import converse
from workflow.provider import ProviderError
from workflow.store import RunStore
from workflow.whitebox.engine import WhiteboxEngine, WhiteboxError
from workflow.whitebox import versions, split


def verify_recovery(base, desktop):
    class Faults(base):
        calls = []
        failures = []

        def prepare_web_job(self, role, prompt, data):
            call, key, model, cached = super().prepare_web_job(role, prompt, data)
            def run():
                if data["node"] == "planning" and role == "scheduler" and self.failures:
                    self.calls.append(("planning", role))
                    code = self.failures.pop(0)
                    raise ProviderError("故障注入 "+code, reason=code)
                return call()
            return run, sha256((key + prompt).encode()).hexdigest(), model, cached

    with TemporaryDirectory(prefix="heliu-preview-", ignore_cleanup_errors=True) as tmp:
        data = Path(tmp)/"AppData/Local/Heliu/Data"
        data.mkdir(parents=True)
        provider = Faults()

        def restart():
            return WhiteboxEngine(RunStore(data/"workflow.sqlite3"), provider=lambda:provider)

        engine = restart()
        seed = converse(engine, dict(message="会议室预约，只要接口", request_limit=100))["run"]
        with patch.object(split, "check_project", side_effect=ValueError("模拟接口检查中断")), \
                patch("workflow.whitebox.engine.LOGGER.exception"):
            interrupted = engine.run_all(seed["id"])
        assert interrupted["status"] == "failed" and interrupted["stage"] == "api_test"
        engine = restart()
        with patch.object(split, "backend_revision", wraps=split.backend_revision) as detect:
            good = engine.command(seed["id"], "run_all")
            detect.assert_called_once()
        assert good["delivery_status"] == "verified"
        print("PASS run_all rechecked backend revision after API interruption", flush=True)
        master = engine.package_bytes(good["id"])

        def fork(parent):
            provider.calls.clear()
            provider.failures = ["timeout","output_limit","timeout"]
            run = engine.create_run("会议室预约 · 迭代", "复核预约冲突", variant=good["variant"],
                                    architecture=deepcopy(good["architecture"]), previous_id=parent["id"])
            result = engine.run_all(run["id"])
            assert result["status"]=="failed" and result["stage"]=="planning", result.get("error")
            assert not result.get("pause") and result["lineage"]["head"]==run["id"]
            return run["id"]

        def reject(rid, note):
            before = len(provider.calls)
            try:
                engine.command(rid, "retry", note=note)
            except WhiteboxError:
                assert len(provider.calls)==before
                return
            raise AssertionError("unexpected redispatch")

        rid = fork(good)
        engine = restart()
        stopped = engine.command(rid, "retry")
        node = stopped["nodes"][3]
        assert len(node["reused_agent_ids"])==2, node
        assert Counter(role for stage,role in provider.calls if stage=="planning")==dict(pm=1,scheduler=2,estimator=1)
        assert stopped["pause"]["reason"]=="stalled", stopped.get("pause")
        assert stopped["lineage"]["head"]==good["id"],stopped["events"][-1]
        assert engine.get_run(good["id"])["version_protection"]["failed"]==rid
        reject(rid,"")
        engine = restart()
        final = engine.command(rid,"retry",note="已检查模型服务并调整输出长度")
        assert final["pause"]["reason"]=="retry_limit" and "retry" not in final["allowed_actions"]
        assert final["budget_parent"]==good["id"] and engine.package_bytes(good["id"])==master
        reject(rid,"再次尝试新的证据")
        if desktop:
            subprocess.run(["node","scripts/verify_showcase.cjs"],cwd=Path(__file__).resolve().parents[1],check=True,
                           env=dict(os.environ, HELIU_TEST_MARKET_ROOT=tmp, HELIU_TEST_RECOVERY=good["id"]))
        print("PASS alternating failures, isolated retry, restart, hard stop, verified default",flush=True)

        # Reject a superseded role even when an older success has matching inputs.
        prior = next(a for a in stopped["agent_runs"] if a["node"]=="planning" and a["role"]=="pm")
        task = dict(prior, context={k:v for k,v in prior["context"].items() if k!="spec_hash"})
        newer = dict(prior, id="newer", status="failed")
        sample = dict(stopped, agent_runs=[prior,newer])
        assert split._reusable(sample,node,task) is None
        assert split._reusable(stopped,node,dict(task,route_signature="other")) is None

        rid2 = fork(final)
        provider.failures.clear()
        fixed = engine.command(rid2, "retry")
        assert fixed["status"]=="ready" and fixed["lineage"]["head"]==rid2
        assert len(fixed["nodes"][3]["reused_agent_ids"])==2
        print("PASS one failed seat recovered without moving shortcut",flush=True)
        rid3 = fork(good)
        newer = fork(good)
        engine.command(rid3,"retry")
        assert versions.index(engine.store,rid3)[rid3]["head"]==newer
        path = engine._workspace(good)/good["package"]["path"]
        path.write_bytes(b"damaged fixture")
        failed = engine.command(newer,"retry")
        assert failed["pause"]["reason"]=="stalled" and failed["lineage"]["head"]==newer
        print("PASS later branch preserved and changed archive rejected",flush=True)
