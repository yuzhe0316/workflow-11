"""Isolated local regression checks. No paid model requests."""
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workflow.conversation import converse, discard_chat, read_chat
from workflow.control_store import ControlStore
from workflow.model_hub import ModelHub
from workflow.provider import DemoProvider, ProviderError
from workflow.store import RunStore
from workflow.whitebox.engine import WhiteboxEngine, WhiteboxError


def rejected(callback):
    try:
        callback()
    except (ValueError, ProviderError, WhiteboxError):
        return
    raise AssertionError("Expected rejection")


def verify(folder):
    db = Path(folder) / "test.db"
    store = RunStore(db)
    hub = ModelHub(ControlStore(db), DemoProvider())
    engine = WhiteboxEngine(store, provider=lambda: hub)
    assert not read_chat(store)["threads"]
    rejected(lambda: converse(engine, {"message": "你好"}))
    url = "https://example.invalid/v1"
    key = "fixture-not-a-secret"
    api = hub.action(dict(action="save", url=url, key=key, name="A", model="flash"))["services"][0]
    service = api["id"]
    other = hub.action(dict(action="save", url=url, key=key, name="B", model="review"))["services"][1]
    hub.action(dict(action="bind", id="review.technology", service=other["id"]))

    calls = []
    reference = dict(name="验收.md", kind="text", text="参考段落" * 3000)

    def fixture(request, timeout):
        assert request.get_header("Authorization") == "Bearer " + key
        if request.get_method() == "GET":
            assert request.full_url == url + "/models"
            return io.BytesIO(json.dumps(dict(data=[{"id": v} for v in ["flash", "pro", "flash", key, None]])).encode())
        body = json.loads(request.data)
        calls.append(body["model"])
        context = json.loads(body["messages"][-1]["content"])
        if context.get("message") == "先讨论":
            assert context["references"] == [reference]
        else:
            assert "references" not in context and "参考段落" not in str(context)
        reply = dict(answer="建议先做首页", intent="reply")
        if context.get("message") == "制作":
            assert len(context["history"]) == 2
            reply.update(intent="build", title="计数器", brief="按钮计数")
        if context.get("message") == "无效":
            reply["intent"] = "unknown"
        payload = dict(model=body["model"], choices=[dict(message=dict(content=json.dumps(reply)))])
        return io.BytesIO(json.dumps(payload).encode())

    with patch("workflow.model_hub._open_request", fixture), patch("workflow.provider._open_request", fixture):
        assert hub.action(dict(action="list_models",id=service))["models"] == ["flash", "pro"]
        rejected(lambda: hub.action(dict(action="list_models",id=service,url="https://other.invalid/v1")))
        rejected(lambda: ModelHub(hub.store, DemoProvider(), offline=True).for_run(service, "pro"))
        assert not calls
        request = dict(service_id=service,model="pro",message="先讨论")
        for invalid in ([dict(reference, name="../file")], [dict(reference,text="x"*12001)],
                        [dict(reference,kind="image")], [reference]*7, [None], "bad"):
            rejected(lambda: converse(engine, dict(request, attachments=invalid)))
        assert not calls
        first = converse(engine,dict(request, attachments=[reference]))
        chat_id = first["thread"]["id"]
        assert read_chat(store)["threads"][0]["id"] == chat_id and not engine.list_runs()
        rejected(lambda: converse(engine, dict(request,chat_id=chat_id,offset=0)))
        assert len(calls) == 1
        rejected(lambda: converse(engine, dict(request,message="无效")))
        assert not engine.list_runs()
        built = converse(engine, dict(request,chat_id=chat_id,offset=2,message="制作"))
        run = built["run"]
        assert run["variant"] == "custom" and run["model"] == "pro"
        assert run["service_id"] == service and not read_chat(store)["threads"]
        saved = read_chat(store, project=run["id"])
        assert len(saved["rows"]) == 4 and key not in json.dumps(saved)
        assert saved["rows"][0]["attachments"] == [{"name":"验收.md","kind":"text"}]
        assert "参考段落" not in str(saved) and "参考段落" not in str(run)
        rejected(lambda: discard_chat(store,chat_id))
        assert hub.public()["default"] == "" and hub.public()["services"][0]["model"] == "flash"
        scoped = engine.run_provider(service,"pro")
        scoped.generate("technology","test",dict(kind="web_project", node="review"),"balanced")
        scoped.generate("markup","test",dict(kind="web_project", node="coding"),"balanced")
        assert calls == ["pro","pro","pro","review","pro"]
        hub.action(dict(action="toggle",id=service,enabled=False))
        rejected(lambda: scoped.generate("markup","test",dict(kind="web_project",node="coding"),"balanced"))
        rejected(lambda: converse(engine, request))
        engine.delete_run(run["id"])
        assert not read_chat(store, project=run["id"])["rows"]
        assert not read_chat(store)["threads"]
        assert len(calls) == 5
    print("OK: route scoping, role priority, discovery, credential separation, chat persistence and deletion")


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        verify(root)
