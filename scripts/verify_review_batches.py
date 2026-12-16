"""Offline WB09 regression for an existing backlog larger than one review request."""
from collections import Counter
from pathlib import Path
import sys
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.whitebox.custom import REVIEW_SEATS, review
from workflow.whitebox.engine import WhiteboxError


def verify(missing=None):
    tickets = [f"D{i}" for i in range(1, 51)]
    snippets = {key: f"const fixed{key} = true;" for key in tickets}
    state = dict(
        id="fixture", nodes=[dict(id="review", attempt=2)],
        spec=dict(title="复验", requirements=[dict(id="R1", title="添加按钮", element="add", acceptance="可点击")]),
        sources=dict(markup='<button id="add">添加</button>', style="button{color:black}",
                     logic="\n".join(snippets.values())),
        cases=[["点击添加"], ["重复点击"]],
        defects=[dict(id=key, title=f"缺陷 {key}", file="logic", requirement_id="R1",
                      status="open", seat="technology", fix_agent_id="fixture/review/logic",
                      reported_sha256="prior", verification="等待复验") for key in tickets],
    )
    assignments, reports, resolved = [], {}, []
    engine, finish = Mock(), Mock()

    def jobs(requests, context, *, review, records):
        assert review and records
        assert len({r[0] for r in requests}) == len(requests)
        rows = []
        for role, _, _, payload in requests:
            ids = [d["id"] for d in payload["previous"]]
            assert role == "technology" or not ids
            assignments.append((role, ids))
            replies = [dict(id=k, passed=True, reason="已核对源码",
                            evidence="" if k == missing else snippets[k]) for k in ids]
            rows.append(dict(role=role, actor_id=f"fixture/review/{role}", context=payload,
                             output=dict(summary="核对完成", findings=[], rechecks=replies)))
        return rows

    def artifact(path, title, data, kind):
        assert path not in reports
        reports[path] = data

    try:
        review(engine, state, jobs, None, artifact, finish)
    except WhiteboxError as exc:
        assert missing and exc.code == "review_blocked", exc
    for call in engine._append.call_args_list:
        if call.args[1] == "objection.resolved":
            resolved.append(call.args[3]["defect_id"])
    expected = [k for k in tickets if k != missing]
    assert Counter(resolved) == Counter(expected)
    assert [d["id"] for d in state["defects"] if d["status"] == "closed"] == expected
    assert ({role for role, ids in assignments} ==
            ({"technology"} if missing else set(REVIEW_SEATS)))
    assert sum(bool(ids) for role, ids in assignments) > 1
    seen = Counter(k for role, ids in assignments for k in ids)
    assert set(seen) == set(tickets) and all(seen[k] == 1 for k in expected)
    assert Counter(r["id"] for rows in reports.values() for row in rows for r in row["rechecks"]) == seen
    if missing:
        assert state["review"]["verdict"] == "blocked" and not state.get("review_hash")
        finish.assert_not_called()
    else:
        assert state["review"]["verdict"] == "pass" and state["review_hash"]
        finish.assert_called_once()


if __name__ == "__main__":
    verify()
    verify("D50")
    print("PASS 50-ticket WB09 rechecks, batch reports and missing evidence blocking")
