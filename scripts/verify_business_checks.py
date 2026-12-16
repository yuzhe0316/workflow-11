"""离线反例。所有读写限定在临时的模板项目和临时交付包内。"""

from hashlib import sha256
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workflow.store import RunStore
from workflow.whitebox import business_checks, content, handlers
from workflow.whitebox.engine import WhiteboxEngine


def counterexamples(engine):
    # 四个缺陷均可通过原有按用例数计分的单测与接口测试。
    source = content.CORE_PY
    for old, new in [
        ("if len(title) > 120:", "if len(title) >= 120:"),
        ("params.append(priority)", 'params.append("low" if priority == "high" else priority)'),
        ("item.updated_at = _now()", "item.updated_at = item.created_at"),
        ("return item\n\n    def stats", "return None\n\n    def stats"),
    ]:
        assert old in source
        source = source.replace(old, new, 1)
    with patch.object(content, "CORE_PY", source):
        run = engine.create_run("业务反例", "离线需求看板", variant="cli")
        failed = engine.run_all(run["id"])
    assert failed["status"] == "failed" and failed["stage"] == "api_test", failed.get("error")
    failures = [check for check in failed["checks"] if not check["passed"] and check["key"].startswith("evidence_")]
    assert {check["key"] for check in failures} == {f"evidence_R{i}" for i in range(1, 5)}, failures
    assert all("test_api.test_r" in check["detail"] for check in failures)
    assert not failed.get("package")
    print("[ok] 120 字边界、筛选错配、时间未刷新、删除返回错误分别定位至 R1–R4")


def partial_rework(engine):
    run = engine.create_run("复验遗漏", "离线需求看板")
    runner = engine._run_tests

    def omit_case(state, pattern, label, select=None):
        if pattern == "test_rework.py" and not select:
            result = runner(state, pattern, label, "test_repeated_done_is_idempotent")
            assert result["passed"] and result["tests"] == 1
            result["tests"] = 2  # 旧逻辑看到退出码 0 且总数为 2 就会通过。
            result["output"] += "test_combined_status_and_priority_filter (test_rework.C.test) ... skipped 'omitted'\n"
            return result
        return runner(state, pattern, label, select)

    with patch.object(engine, "_run_tests", omit_case):
        failed = engine.run_all(run["id"])
    assert failed["status"] == "failed" and failed["stage"] == "review", failed.get("error")
    defects = {d["id"]: d for d in failed["defects"]}
    assert defects["DF-02"]["status"] == "closed" and defects["DF-03"]["status"] == "open"
    assert "test_combined_status_and_priority_filter" in defects["DF-03"]["verification"]["evidence"]
    assert not failed.get("package")
    print("[ok] 复验少跑一条时，只关闭证据完整的缺陷，即使总数与退出码正常也阻止发布")

    retry = engine.command(run["id"], "retry", expected_version=failed["version"])
    assert retry["status"] == "ready" and retry["stage"] == "release", retry.get("error")
    assert {d["id"] for d in retry["defects"]} == set(defects)
    assert all(d["status"] == "closed" for d in retry["defects"])
    assert not [a for a in retry["artifacts"][len(failed["artifacts"]):]
                if a["path"] in {"solution/reqboard/core.py", "solution/tests/test_rework.py"}]
    done = engine.run_all(run["id"])
    assert done["status"] == "completed" and done["package"]["verified"], done.get("error")
    cold = done["package"]["cold_start"]
    assert cold["manifest_verified"] and cold["tests"] == len(cold["cases"]) == 22
    for row in done["traceability"]["requirements"]:
        assert row["verified"] and set(row["test_cases"]) <= set(cold["cases"])
        assert len(row["checks"]) == 4 and all(c["key"] == "evidence_" + row["id"] for c in row["checks"])
        assert len(row["events"]) == 4
    print("[ok] 原地重试保留缺陷历史，无重复写入，最终 ZIP 冷启逐项核对 22 条用例及需求链")


def broken_archives(root):
    name = "solution/README.md"
    checksum = sha256(b"approved").hexdigest()
    line = f"{checksum}  {name}\n"
    for data, manifest, extra in [
        (b"changed", line, False), (b"approved", line + line, False), (b"approved", line, True)
    ]:
        archive = root / "broken.zip"
        with zipfile.ZipFile(archive, "w") as output:
            output.writestr(name, data)
            output.writestr("MANIFEST.sha256", manifest)
            if extra:
                output.writestr("solution/unlisted.txt", "unexpected")
        with patch.object(handlers.subprocess, "run", side_effect=AssertionError("校验失败后不得执行")):
            result = handlers._cold_start(archive)
        assert not result["passed"] and not result["manifest_verified"]
    assert not handlers._exit_codes_documented("## 退出码\n")
    assert handlers._exit_codes_documented(content.README_MD)
    assert not business_checks.successful_tests("test_sham (test_core.C.test_sham) ... expected failure")
    print("[ok] 拒绝清单重复、未登记文件或内容变化的 ZIP，未启动包内代码")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="heliu-business-") as directory:
        root = Path(directory)
        engine = WhiteboxEngine(RunStore(root / "test.sqlite3"))
        broken_archives(root)
        counterexamples(engine)
        partial_rework(engine)
