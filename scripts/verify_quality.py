"""离线反例验证，覆盖产物改动、历史预览、重新放行和归档。"""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.store import RunStore
from workflow.whitebox import quality
from workflow.whitebox.engine import WhiteboxEngine, WhiteboxError


def blocked(check, state):
    try:
        check(state)
    except quality.EvidenceError:
        return
    raise AssertionError("错误输入被放行")


def verify(engine):
    run = engine.create_run("交接验证", "离线需求看板", review_policy="strict")
    rid = run["id"]
    root = engine.root / rid
    before = engine.run_all(rid)
    assert before["waiting"]["next"] == "coding"
    invalid = deepcopy(before)
    for task in invalid["plan"]["tasks"]:
        task["requirement_ids"] = ["R1"]
    invalid["work_plan"] = invalid["plan"]["tasks"]
    blocked(quality.check_plan, invalid)
    invalid = deepcopy(before)
    invalid["plan"]["tasks"][0]["depends_on"] = [invalid["plan"]["tasks"][-1]["id"]]
    invalid["work_plan"] = invalid["plan"]["tasks"]
    blocked(quality.check_plan, invalid)

    plan = root / "artifacts/plan.json"
    original = plan.read_bytes()
    plan.write_bytes(original + b" ")
    failed = engine.command(rid, "auto_continue", before["version"], command_id="transfer")
    assert failed["status"] == "failed" and "plan.json" in failed["error"], failed.get("error")
    assert not (root / "solution").exists() and not failed.get("package")
    assert not failed["nodes"][5]["proof"]["passed"]
    plan.write_bytes(original)
    run = engine.command(rid, "retry", failed["version"])
    assert run["stage"] == "api_test" and run["status"] == "ready", run.get("error")
    assert run["nodes"][5]["proof"]["attempt"] == 2
    code = root / "solution/reqboard/core.py"
    source = code.read_bytes()
    key = next(a["id"] for a in run["artifacts"] if a["path"] == "solution/reqboard/core.py")
    code.write_bytes(source + b"# changed")
    assert engine.artifact_detail(rid, key)["unavailable"]
    with patch.object(engine, "_run_tests", side_effect=AssertionError("不得执行变更后的代码")) as runner:
        failed = engine.run_all(rid)
        assert failed["status"] == "failed" and "core.py" in failed["error"]
        runner.assert_not_called()
    code.write_bytes(source)
    extra = root / "solution/extra.txt"
    extra.write_text("not tracked", encoding="utf8")
    failed = engine.run_all(rid)
    assert failed["status"] == "failed" and "extra.txt" in failed["error"]
    extra.unlink()
    delivered = engine.run_all(rid)
    assert delivered["status"] == "completed", delivered["error"]
    assert all(n["proof"]["passed"] for n in delivered["nodes"])
    assert source != code.read_bytes()
    assert engine.artifact_detail(rid, key)["content"].encode("utf8") == source
    bad = deepcopy(delivered)
    bad["defects"][0]["verify_agent_id"] = bad["defects"][0]["fix_agent_id"]
    blocked(quality.check_closures, bad)
    bad = deepcopy(delivered)
    bad["defects"][0]["verification"] = {}
    blocked(quality.check_closures, bad)
    data, _ = engine.package_bytes(rid)
    with ZipFile(BytesIO(data)) as archive:
        assert not any(".versions" in name for name in archive.namelist())
        audit = json.loads(archive.read("artifacts/quality.json"))
        assert len(audit["stages"]) == 9 and all(s["proof"]["passed"] for s in audit["stages"])
        assert len(audit["defects"]) == 2
        assert any("跳过人工" in d["title"] for d in audit["decisions"])
    (root / delivered["package"]["path"]).write_bytes(data + b"changed")
    try:
        engine.package_bytes(rid)
    except WhiteboxError as error:
        assert error.code == "package_changed"
    else:
        raise AssertionError("下载了与封存记录不一致的交付包")
    print("OK: coverage, DAG, input integrity, isolated retry, historical version, closure and sealed ZIP")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="heliu-quality-") as folder:
        verify(WhiteboxEngine(RunStore(Path(folder) / "run.db")))
