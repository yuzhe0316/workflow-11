"""Offline regression for frozen recheck batches and stable defect identities."""
from pathlib import Path
from unittest.mock import Mock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.whitebox.custom import (
    _collect_findings, _file_hashes, _proof_snippet, restart_review_cycle, review,
)
from workflow.whitebox.repair_edits import apply_edits, same_source


CLICK = "let n=0;\r\nconst b=document.getElementById('add');b.onclick=()=>b.textContent=++n;"


def collector_regression():
    state = {
        "id": "fixture",
        "spec": {"title": "计数器", "requirements": [{"id": "R1", "acceptance": "点击后递增"}]},
        "sources": {"markup": '<button id="add">0</button>',
                    "style": "button{color:#111}", "logic": CLICK},
        "defects": [{
            "id": "D1", "seat": "technology", "file": "logic", "title": "旧的导航问题描述",
            "key": "logic.click.missing", "requirement_id": "R1", "status": "closed",
            "fix_agent_id": "fixture/review/logic", "verify_agent_id": "fixture/review/technology",
            "verification": "已验证", "evidence": "b.onclick=()=>b.textContent=++n",
        }],
    }
    hashes = _file_hashes(state)
    state["defects"][0]["verified_sha256"] = hashes["logic"]
    different_report = [{
        "role": "technology",
        "output": {"findings": [{
            "key": "logic.click.missing", "file": "logic", "requirement_id": "R1",
            "issue": "换一种措辞报告同一个缺失点击事件",
        }]},
    }]

    # A model-generated key is not proof of identity. A different report that
    # reuses the key must be verified instead of being silently swallowed.
    _collect_findings(Mock(), state, different_report, hashes)
    assert [(item["id"], item["status"]) for item in state["defects"]] == [
        ("D1", "closed"), ("D2", "open")]

    state["defects"] = state["defects"][:1]
    defect = state["defects"][0]
    defect["verified_sha256"] = "stale"
    report = [{
        "role": "technology",
        "output": {"findings": [{
            "key": "logic.click.missing", "file": "logic", "requirement_id": "R1",
            "issue": "旧的导航问题描述",
        }]},
    }]
    _collect_findings(Mock(), state, report, hashes)
    assert len(state["defects"]) == 1 and defect["status"] == "open"
    assert defect["id"] == "D1"


def frozen_recheck_regression():
    state = {
        "id": "fixture",
        "nodes": [{"id": "review", "attempt": 1}],
        "spec": {
            "title": "计数器",
            "requirements": [{
                "id": "R1", "title": "点击按钮", "element": "add",
                "acceptance": "点击后数字递增",
            }],
        },
        "sources": {
            "markup": '<button id="add">0</button>',
            "style": "button{color:#111}",
            "logic": "let n = 0;",
        },
        "cases": [],
        "defects": [],
    }
    engine, finish = Mock(), Mock()
    calls = {"audits": 0, "verify": 0, "repair": 0, "ignored_findings": False}
    artifacts = {}

    def jobs(requests, context, *, review=False, records=False):
        rows = []
        if review and requests and requests[0][3].get("mode") == "audit":
            calls["audits"] += 1
            for role, *_ in requests:
                findings = []
                if role == "technology" and calls["audits"] == 1:
                    findings = [{
                        "key": "logic.click.missing", "file": "logic",
                        "requirement_id": "R1", "issue": "按钮没有点击事件",
                    }]
                rows.append({"role": role, "actor_id": f"fixture/review/{role}",
                             "output": {"summary": "全量审查", "findings": findings, "rechecks": []}})
            return rows
        if review and requests and requests[0][3].get("mode") == "verify":
            calls["verify"] += 1
            assert requests[0][3]["previous"][0]["id"] == "D1"
            rows.append({
                "role": "technology", "actor_id": "fixture/review/technology",
                "output": {
                    "summary": "复验完成",
                    "rechecks": [{
                        "id": "D1", "passed": True, "reason": "点击事件已补充",
                        "evidence": "b.onclick=()=>b.textContent=++n",
                    }],
                    # A disobedient model may still send findings during verification.
                    # They must be ignored until the later independent full audit.
                    "findings": [
                        {"key": "logic.click.missing", "file": "logic",
                         "requirement_id": "R1", "issue": "换一种说法重复旧问题"},
                        {"key": "logic.extra.behavior", "file": "logic",
                         "requirement_id": "R1", "issue": "复验时顺手报告的新现象"},
                    ],
                },
            })
            return rows
        for role, *_ in requests:
            calls["repair"] += 1
            rows.append({"role": role, "actor_id": f"fixture/review/{role}",
                         "summary": "已修复点击事件", "output": {"code": CLICK}})
        return rows

    def artifact(path, title, data, kind):
        artifacts[path] = data
        if any(row.get("findings") for row in data):
            calls["ignored_findings"] = True

    review(engine, state, jobs, lambda updated: None, artifact, finish)
    defect, = state["defects"]
    assert defect["id"] == "D1" and defect["status"] == "closed"
    assert calls == {"audits": 2, "verify": 1, "repair": 1, "ignored_findings": True}
    assert len(artifacts) == 3
    assert state["review"]["verdict"] == "pass" and state.get("review_hash")
    finish.assert_called_once()


def restart_regression():
    state = {
        "id": "fixture",
        "spec": {"title": "计数器", "requirements": [{"id": "R1", "acceptance": "点击后递增"}]},
        "sources": {"markup": '<button id="add">0</button>',
                    "style": "button{color:#111}", "logic": CLICK},
        "defects": [{"id": "D1", "status": "open"}, {"id": "D21", "status": "open"}],
    }
    engine, artifacts = Mock(), {}

    def artifact(path, title, data, kind):
        artifacts[path] = data

    restart_review_cycle(engine, state, artifact)
    assert state["defects"] == [] and state["review_cycle"]["number"] == 2
    assert [item["id"] for item in state["defect_history"]] == ["D1", "D21"]
    assert artifacts["defects-cycle-1.json"] == state["defect_history"]
    assert engine._append.call_args.args[1] == "decision.automatic"

    hashes = _file_hashes(state)
    reports = [{
        "role": "technology",
        "output": {"findings": [{
            "key": "logic.click.missing", "file": "logic", "requirement_id": "R1",
            "issue": "新周期发现点击事件缺失",
        }]},
    }]
    _collect_findings(Mock(), state, reports, hashes)
    assert state["defects"][0]["id"] == "D22"


def evidence_regression():
    source = CLICK + "\n" + "const longEvidence = '" + "x" * 400 + "';"
    long_proof = _proof_snippet(source, source)
    assert len(long_proof) == 300 and long_proof in source
    combined = "<span id=\"theme-toggle-label\">主题：浅色</span> … " + CLICK
    assert _proof_snippet(combined, source) == CLICK
    for invalid in ("invented()", "只有五个字", "<button>…</button>"):
        try:
            _proof_snippet(invalid, source)
        except ValueError:
            pass
        else:
            raise AssertionError("不可定位的证据必须被拒绝")


def edit_regression():
    original = "left\r\nmiddle\r\nright"
    # Both replacements are resolved against the original, not against
    # another replacement's output. Reversing the order is harmless.
    swaps = [dict(before="right", after="left"), dict(before="left", after="right")]
    assert apply_edits(original, swaps, 100) == "right\r\nmiddle\r\nleft"
    assert same_source(original, original.replace("\r\n", "\n"))
    assert not same_source("a b", "ab")
    for invalid in (
        [], [dict(before="missing", after="")], [dict(before="\r\n", after="\n")],
        [dict(before="id", after=""), dict(before="middle", after="x")],
        [dict(before="left", after="x", path="../foo")], [dict(before="left", after="x"*99)],
        [dict(before="l", after="x")], [dict(before="right", after=None)],
    ):
        try:
            apply_edits(original, invalid, 100)
        except ValueError:
            continue
        raise AssertionError("无效局部替换未被拦截")


if __name__ == "__main__":
    edit_regression()
    collector_regression()
    frozen_recheck_regression()
    restart_regression()
    evidence_regression()
    print("PASS: key collisions cannot hide different reports; recheck findings stay frozen until audit")
