"""python scripts/verify_journal.py 在临时 SQLite 库验证协作记录和 Markdown 导出。"""
from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workflow.engine import WorkflowEngine
from workflow.journal import Journal
from workflow.provider import DemoProvider
from workflow.store import RunStore
from workflow.whitebox.engine import WhiteboxEngine


def rejected(function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError("无效的协作操作被接受")


def files(data):
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        assert bundle.testzip() is None
        assert set(bundle.namelist()) == {
            "proposal.md", "prd.md", "spec.md", "tasks.md", "test.md", "evidence.md", "journal.md"
        }
        return {name: bundle.read(name).decode("utf-8") for name in bundle.namelist()}


def verify(path):
    store = RunStore(path)
    engine = WhiteboxEngine(store)
    run = engine.create_run("项目记录", "为研发团队生成需求看板")
    journal = Journal(path)
    assert not journal.public(run)["entries"]
    assert "暂无记录" in files(journal.archive(run))["test.md"]
    for _ in range(4):
        run = engine.step(run["id"])
    assert run["work_plan"]
    saved = engine.get_run(run["id"])
    second = engine.create_run("第二版", "", source_id=run["id"], revision="保留原方案")
    assert journal.public(second)["evidence"]["sourceId"] == run["id"]
    details = journal.action(run, {"action": "add", "kind": "question", "node": "planning",
                                   "text": "发给@pm @pm @测试：谁负责验收？ a@example.com",
                                   "author": "伪造模型", "isAgent": True})
    question = details["entries"][0]
    assert details["openQuestions"] == 1 and question["mentions"] == ["pm", "测试"]
    assert question["author"] == "本地成员" and not question["isAgent"]
    assert details["evidence"]["files"][0]["sha256"]
    assert any(c["passed"] for c in details["evidence"]["checks"])
    assert any(c["node"] == "planning" for c in details["evidence"]["changes"])
    assert len(details["nodes"]) == 10
    qid = question["id"]
    assert qid == details["entryId"]
    reply = {"action": "reply", "parentId": qid, "node": "review", "text": "测试角色"}
    rejected(journal.action, second, reply)
    rejected(journal.action, run, {"action": "add", "text": "无效", "node": "BAD"})
    rejected(journal.action, run, {"action": "add", "text": " "})
    rejected(journal.action, run, {"action": "add", "kind": "reply", "text": "无主回复"})
    rejected(journal.action, run, {"action": "add", "kind": "agent", "text": "冒充"})
    rejected(journal.action, {**run, "replay": True}, reply)
    answer = Journal(path).action(run, reply)["entries"][-1]
    assert answer["node"] == "planning" and answer["parentId"] == qid
    agent = journal.add_agent(run, text="另请核对验收条件", author="测试席 · 本地测试",
                              node="planning", parent_id=qid)["entries"][-1]
    assert agent["isAgent"] and agent["kind"] == "reply" and agent["parentId"] == qid
    resolved = journal.action(run, {"action": "resolve", "id": qid})
    assert resolved["openQuestions"] == 0 and resolved["entryId"] == qid
    rejected(journal.action, run, reply)
    assert journal.action(run, {"action": "reopen", "id": qid})["openQuestions"] == 1
    journal.action(run, {"action": "add", "kind": "decision", "text": "使用独立测试"})
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: journal.action(run, {"action": "add", "text": f"记录 {i}"}), range(8)))
    for i, result in enumerate(results):
        saved_entry = next(e for e in result["entries"] if e["id"] == result["entryId"])
        assert saved_entry["text"] == f"记录 {i}"
    assert len(Journal(path).public(run)["entries"]) == 12
    assert journal.public(second)["entries"] == []
    assert saved == engine.get_run(run["id"]) == run
    data = files(journal.archive(run))
    assert "使用独立测试" in data["journal.md"] and "测试席" in data["journal.md"]
    assert run["spec"]["requirements"][0]["title"] in data["prd.md"]
    assert run["work_plan"][0]["id"] in data["tasks.md"]
    assert run["artifacts"][0]["sha256"] in data["evidence.md"]
    custom = {**run, "variant": "custom", "cases": [["新增任务"], ["空白提交"]]}
    result = files(journal.archive(custom))["test.md"]
    assert "手动验收" in result and "空白提交" in result
    tested = {**run, "test_summary": {"coding": {"tests": 7, "returncode": 1, "passed": False}}}
    failed = files(journal.archive(tested))["test.md"]
    assert '"returncode": 1' in failed and '"passed": false' in failed
    before, after = run["artifacts"][:2]
    changed = {**run, "artifacts": [before, {**after, "path": before["path"]}]}
    assert any("SHA-256" in e["detail"] for e in journal.public(changed)["evidence"]["changes"])
    assert store.delete_run(run["id"]) and not journal.public(run)["entries"]
    rejected(journal.action, run, {"action": "add", "text": "迟到的消息"})
    old = WorkflowEngine(store, DemoProvider())
    legacy = old.create_run("六阶段", "课程项目")
    legacy = old.command(legacy["id"], "advance", legacy["version"])
    details = journal.action(legacy, {"action": "add", "text": "阅读简报", "node": "N01"})
    assert details["evidence"]["checks"] and not details["evidence"]["files"][0]["path"]
    assert "模拟交付" in files(journal.archive(legacy))["test.md"]
    journal.discard(legacy["id"])
    assert not journal.public(legacy)["entries"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder) / "workflow.sqlite3")
    print("OK: journal entries, questions, identity, project isolation, evidence and Markdown archive")
