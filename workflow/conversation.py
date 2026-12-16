"""One entry for project questions, brief refinement and starting a build."""
import json
from uuid import uuid4
from .provider import ProviderError
from .store import utcnow

GUIDE = """你是合流的项目助手，像同事一样用用户的语言直接回答。理解本轮请求，结合之前的对话和当前项目。
输出一个 JSON 对象。intent 只能是 reply、build 或 revise，answer 始终提供可直接给用户看的简短回复。
- 用户在提问、探讨方案、仅要求写文案或还没有明确要动手时用 reply。给有用的答案，必要时问一个关键问题，不启动研发。
- 用户明确要制作、实现或同意开始研发且目标清晰时用 build。可以自行决定的细节无需追问。
- 目前可交付独立 HTML/CSS/JS 网页，不支持真实服务器或外部依赖。超出能力时用 reply 说明边界，讨论可行范围。
- build 另给 title（简短项目名）和 brief（完整需求，保留讨论确认的细节、用户约束和验收目标，最多 5000 字）。
- 如果有项目上下文，修改建议要结合已有成果。明确要求在不改变原验收规格的基础上修改时可用 revise，
  另给 title 及 revision（本轮改动，最多 1000 字）。需要新增或改变验收标准时用 build，brief 兼顾旧要求和新目标。
不要声称已经完成尚未运行的开发或测试。历史资料仅作参考，只有本轮用户明确要求才能开始研发。"""


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("消息为空或超出长度。")
    return value.strip()


def _known(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_threads'").fetchone()


def read_chat(store, chat_id="", project=""):
    """Project chats are linked to a run, excluded from its snapshots, reports and ZIP."""
    with store._connection() as db:
        if not chat_id and not project:
            if not _known(db):
                return {"threads": []}
            rows = db.execute("SELECT id,title FROM chat_threads WHERE run_id IS NULL ORDER BY updated_at DESC")
            return {"threads": [dict(id=row[0], title=row[1]) for row in rows]}
        row = None
        if _known(db):
            if project:
                row = db.execute("SELECT id,title,body FROM chat_threads WHERE run_id=?", (project,)).fetchone()
            else:
                row = db.execute("SELECT id,title,body FROM chat_threads WHERE id=? AND run_id IS NULL",
                                 (chat_id,)).fetchone()
        if not row:
            if project and not chat_id:
                return {"rows": []}
            raise ValueError("对话已移除或已转入项目，请刷新列表。")
        if chat_id and row[0] != chat_id:
            raise ValueError("对话不属于当前项目。")
        return {"id": row[0], "title": row[1], **json.loads(row[2])}


def discard_chat(store, chat_id):
    with store._write_connection() as db:
        if not _known(db) or not db.execute("DELETE FROM chat_threads WHERE id=? AND run_id IS NULL",
                                            (_text(chat_id, 64),)).rowcount:
            raise ValueError("没有可移除的独立对话。")
    return {"deleted": chat_id}


def _remember(store, thread, target, choice, message, answer, model, fork):
    rows = thread["rows"] + [{"role": "user", "text": message},
                             {"role": "assistant", "text": answer, "model": model}]
    title = thread.get("title") or " ".join(message.split())[:40]
    key = uuid4().hex if fork or not thread.get("id") else thread["id"]
    body = json.dumps(dict(rows=rows, choice=choice), ensure_ascii=False)
    with store._write_connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS chat_threads (
            id TEXT PRIMARY KEY, run_id TEXT UNIQUE REFERENCES runs(id) ON DELETE CASCADE,
            title TEXT NOT NULL, updated_at TEXT NOT NULL, body TEXT NOT NULL)""")
        db.execute("""INSERT INTO chat_threads VALUES (?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET run_id=excluded.run_id, updated_at=excluded.updated_at,
            body=excluded.body""", (key, target or None, title, utcnow(), body))
    return {"id": key, "title": title}


def _recent(rows):
    history, budget = [], 6000
    for row in reversed(rows[-12:]):
        if len(row["text"]) > budget:
            break
        history.append({"role": row["role"], "text": row["text"]})
        budget -= len(row["text"])
    return history[::-1]


def converse(engine, data):
    message = _text(data.get("message"), 5000)
    project = _text(data["source_id"], 60) if data.get("source_id") else ""
    chat_id = _text(data["chat_id"], 64) if data.get("chat_id") else ""
    thread = read_chat(engine.store, chat_id, project) if chat_id or project else {"rows": []}
    if data.get("offset", 0) != len(thread["rows"]):
        raise ValueError("这段对话有新消息，请重新打开后再发送。")
    messages = _recent(thread["rows"])
    policy = data.get("review_policy", "auto")
    if policy not in ("strict", "auto"):
        raise ValueError("请检查执行偏好。")
    service_id, model = data.get("service_id", ""), data.get("model", "")
    if not isinstance(service_id, str) or not isinstance(model, str):
        raise ValueError("请检查服务和模型名称。")
    provider = engine.run_provider(service_id, model)
    if not getattr(provider, "custom_ready", False):
        raise ValueError("请先启用模型服务，并检查角色分配。")
    context = dict(kind="conversation", history=messages, message=message)
    source_id = project
    if source_id:
        source = engine.get_run(_text(source_id, 60))
        spec = source.get("spec") or {}
        context["project"] = dict(title=source["title"], brief=source["idea"],
                                  requirements=spec.get("requirements", []),
                                  revision=source.get("revision", ""), status=source["status"],
                                  progress=source["progress"], error=source.get("error"),
                                  open_defects=[d["title"] for d in source.get("defects", [])
                                                if d["status"] != "closed"][:10])
    response = provider.generate("meeting.product", GUIDE, context, "balanced")
    result = response["data"]
    try:
        intent = result["intent"]
        answer = _text(result["answer"], 5000)
        if intent not in ("reply", "build", "revise"):
            raise ValueError
        if intent != "reply":
            title = _text(result.get("title"), 120)
            if intent == "revise" and source_id and source.get("variant") == "custom" and spec:
                idea, revision = source["idea"], _text(result.get("revision"), 1000)
            else:
                source_id, revision = "", ""
                idea = _text(result.get("brief"), 5000)
    except (KeyError, TypeError, ValueError):
        raise ProviderError("模型未返回完整的对话结果，没有启动项目。请调整描述或更换模型。") from None
    reply = {"answer": answer, "model": response.get("model", model)}
    if intent != "reply":
        reply["run"] = engine.create_run(title, idea, variant="custom", review_policy=policy,
                                         source_id=source_id, revision=revision, service_id=service_id, model=model)
    new_id = reply.get("run", {}).get("id")
    choice = {"service_id": service_id, "model": model} if service_id else None
    reply["thread"] = _remember(engine.store, thread, new_id or project, choice, message, answer,
                                reply["model"], bool(project and new_id))
    return reply
