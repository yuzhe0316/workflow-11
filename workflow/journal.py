"""本地项目协作记录和只读交付档案。留言与编排引擎的事件、版本分开保存。"""

from contextlib import closing, contextmanager
import hashlib
import html
import io
import json
import re
import sqlite3
from uuid import uuid4
import zipfile

from .store import utcnow


_MENTION = re.compile(r"(?<![a-zA-Z0-9_@.])@([\w][\w-]{0,47})(?![\w-])")
_KINDS = {"note": "笔记", "decision": "决策", "question": "提问", "reply": "回复"}


def _text(value, limit, title):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ValueError(f"{title}不能为空，最多 {limit} 字。")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{title}包含无效字符。") from None
    return value.strip()


def _nodes(run):
    if run.get("flow") != "whitebox":
        # 旧工作流的 phases 是阶段，不是产物与门禁引用的实际节点。
        from .engine import NODE_LABELS
        return [{"id": key, "label": name} for key, name in NODE_LABELS.items()]
    return [{"id": p["id"], "label": p.get("label") or p.get("title") or p["id"]}
            for p in run.get("phases") or run.get("nodes") or []]


class Journal:
    """共享 RunStore 的 SQLite 文件，项目删除时协作记录随之清除。"""

    def __init__(self, db_path):
        self.db_path = db_path
        with self._connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS journal_entries (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT NOT NULL UNIQUE,
                    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    kind TEXT NOT NULL, node TEXT NOT NULL, text TEXT NOT NULL,
                    parent_id TEXT NOT NULL, created_at TEXT NOT NULL,
                    author TEXT NOT NULL, is_agent INTEGER NOT NULL,
                    resolved INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS journal_run_seq ON journal_entries(run_id, seq);
            """)

    @contextmanager
    def _connection(self):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.row_factory = sqlite3.Row
            yield db

    def discard(self, run_id):
        with self._connection() as db:
            db.execute("DELETE FROM journal_entries WHERE run_id=?", (run_id,))

    def public(self, run):
        with self._connection() as db:
            rows = db.execute("SELECT * FROM journal_entries WHERE run_id=? ORDER BY seq",
                              (run["id"],)).fetchall()
        entries = [{
            "id": r["id"], "kind": r["kind"], "node": r["node"], "text": r["text"],
            "mentions": list(dict.fromkeys(_MENTION.findall(r["text"]))),
            "parentId": r["parent_id"], "createdAt": r["created_at"],
            "author": r["author"], "isAgent": bool(r["is_agent"]), "resolved": bool(r["resolved"]),
        } for r in rows]
        return {
            "entries": entries, "nodes": _nodes(run), "evidence": _evidence(run),
            "openQuestions": sum(e["kind"] == "question" and not e["resolved"] for e in entries),
        }

    def action(self, run, data):
        if not isinstance(data, dict):
            raise ValueError("请提供协作记录。")
        return self._write(run, data, "本地成员", False)

    def add_agent(self, run, *, text, node, author, parent_id=""):
        # 仅由服务端在模型实际返回后调用，浏览器的 action 不能指定身份。
        data = {"action": "reply" if parent_id else "add", "kind": "note", "text": text,
                "node": node, "parentId": parent_id}
        return self._write(run, data, _text(author, 180, "角色名称"), True)

    def _write(self, run, data, author, is_agent):
        if run.get("replay"):
            raise ValueError("历史回放只读，请回到当前运行。")
        run_id = run["id"]
        action = data.get("action")
        if action not in ("add", "reply", "resolve", "reopen"):
            raise ValueError("未知的协作操作。")
        with self._connection() as db:
            # 检查问题状态和写回复共用同一事务，防止结帖后并发插入回复。
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone():
                raise ValueError("该项目已不存在。")
            parent_id = ""
            node = data.get("node", "")
            if action != "add":
                parent_id = _text(data.get("parentId" if action == "reply" else "id"), 64, "提问编号")
                question = db.execute(
                    "SELECT node,resolved FROM journal_entries WHERE run_id=? AND id=? AND kind='question'",
                    (run_id, parent_id),
                ).fetchone()
                if not question:
                    raise ValueError("当前项目中找不到这条提问。")
                if action == "reply" and question["resolved"]:
                    raise ValueError("提问已经解决，请先重新打开。")
                node = question["node"]
            if action in ("resolve", "reopen"):
                entry_id = parent_id
                db.execute("UPDATE journal_entries SET resolved=? WHERE run_id=? AND id=?",
                           (action == "resolve", run_id, parent_id))
            else:
                kind = "reply" if action == "reply" else data.get("kind", "note")
                if kind not in ("note", "decision", "question", "reply") or (kind == "reply" and not parent_id):
                    raise ValueError("请选择笔记、决策或提问。")
                if node != "" and node not in [n["id"] for n in _nodes(run)]:
                    raise ValueError("该节点不属于当前项目。")
                text = _text(data.get("text"), 12000 if is_agent else 4000, "内容")
                entry_id = uuid4().hex
                db.execute("""
                    INSERT INTO journal_entries
                        (id,run_id,kind,node,text,parent_id,created_at,author,is_agent)
                    VALUES (?,?,?,?,?,?,?,?,?)
                """, (entry_id, run_id, kind, node, text, parent_id, utcnow(), author, is_agent))
        return {**self.public(run), "entryId": entry_id}

    def archive(self, run):
        """从同一运行快照生成七份可读文档，不访问用户路径或导出模型请求上下文。"""
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, body in _documents(run, self.public(run)).items():
                archive.writestr(name, body.encode("utf-8"))
        return buffer.getvalue()


def _string(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _evidence(run):
    checks = [{"node": c.get("node", ""), "name": c.get("label") or c.get("key") or "",
               "passed": c.get("passed") is True, "detail": _string(c.get("detail"))}
              for c in run.get("checks") or []]
    for gate in run.get("gates") or []:
        for item in gate.get("checks") or []:
            checks.append({"node": gate.get("node", ""), "name": item.get("label", ""),
                           "passed": item.get("passed") is True, "detail": _string(item.get("evidence"))})

    files, changes, last_hash = [], [], {}
    for item in run.get("artifacts") or []:
        path = item.get("path") or ""
        node = item.get("node") or ""
        digest, size = item.get("sha256") or "", item.get("size")
        if not path and "content" in item:
            # 旧版内联产物的摘要对应规范化 JSON，不把它伪装成磁盘文件。
            raw = json.dumps(item["content"], ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
            digest, size = hashlib.sha256(raw).hexdigest(), len(raw)
        if path and digest:
            previous = last_hash.get(path)
            if previous and previous != digest:
                changes.append({"node": node, "title": f"更新 {path}", "at": item.get("created_at", ""),
                                "detail": f"SHA-256　{previous[:12]} → {digest[:12]}"})
            last_hash[path] = digest
        files.append({"node": node, "path": path, "title": item.get("title") or item.get("id") or "",
                      "sha256": digest, "size": size})

    codes = {p.get("code"): p["id"] for p in run.get("phases") or [] if p.get("code")}
    source_id = run.get("source_id") or ""
    revision = run.get("revision") or ""
    for event in run.get("events") or []:
        kind = event.get("type", "")
        if not kind.startswith(("run.", "human.", "decision.", "objection.", "delivery.")) and kind not in (
            "node.completed", "node.failed", "node.blocked", "discussion.reopened", "step.interrupted"
        ):
            continue
        meta = event.get("details") or {}
        before = meta.get("before")
        node = meta.get("node_id") or (before.get("node") if isinstance(before, dict) else None) or event.get("node", "")
        if kind == "run.forked":
            source_id = source_id or meta.get("parent_run_id") or ""
            revision = revision or meta.get("fork_reason") or ""
        detail = next((_string(meta[k]) for k in ("summary", "reason", "note", "handoff", "acceptance",
                                                  "decision", "fork_reason") if meta.get(k)), "")
        changes.append({"node": codes.get(node, node), "title": event.get("title") or kind,
                        "detail": detail, "at": event.get("timestamp") or ""})
    changes.sort(key=lambda c: c["at"])
    return {"checks": checks, "files": files, "changes": changes, "sourceId": source_id, "revision": revision}


def _inline(value):
    # 用户和模型文本只能作为正文，不能向档案注入 HTML、标题、外链或图片。
    s = html.escape(" ".join(_string(value).split()), quote=False)
    return re.sub(r"([\\`*_\[\]#|~])", r"\\\1", s)


def _bullets(values):
    items = [f"- {_inline(v)}" for v in values if v]
    return "\n".join(items) or "暂无记录。"


def _raw(value):
    if not value:
        return "暂无记录。"
    data = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
    return "\n".join("    " + line for line in data.splitlines())


def _documents(run, journal):
    """只取各阶段对外的方案、条件和结果。文档中的固定文件名不受运行内容影响。"""
    evidence = journal["evidence"]
    labels = {p["id"]: p["label"] for p in journal["nodes"]}
    legacy = run.get("flow") != "whitebox"
    inline = {a["kind"]: a["content"] for a in run.get("artifacts") or []
              if "content" in a and "kind" in a}
    spec = run.get("spec") or inline.get("baseline") or inline.get("specification") or {}
    intake = run.get("intake") or inline.get("brief_baseline") or inline.get("brief") or {}
    meeting = run.get("meeting") or {}
    proposals = run.get("proposals") if legacy and run.get("proposal_release") else meeting.get("proposals")
    plan = run.get("plan") or {}
    package = run.get("package") or {}
    agents = run.get("agent_runs") or []

    def document(heading, *sections):
        rows = [f"# {heading}", _inline(run.get("title")),
                _inline(f"运行 {run['id']} · 版本 {run.get('version', '—')} · 状态 {run.get('status', '—')}")]
        for title, body in sections:
            rows.extend((f"## {title}", body or "暂无记录。"))
        return "\n\n".join(rows) + "\n"

    proposal = document("项目提案",
                        ("原始需求", _raw(run.get("idea"))),
                        ("来源运行", _inline(evidence["sourceId"])),
                        ("迭代目标", _raw(evidence["revision"])),
                        ("各方方案", _raw(proposals)),
                        ("共识与取舍", _raw(meeting.get("decisions") or run.get("decisions"))))

    requirements = []
    for row in spec.get("requirements") or []:
        requirements.append("\n\n".join([
            f"### {_inline(row.get('id'))}　{_inline(row.get('title'))}",
            _inline(row.get("description")),
            "验收条件　" + (_inline(row.get("acceptance")) or "未记录"),
        ]))
    prd = document("产品需求",
                   ("目标", _inline(intake.get("goal") or intake.get("summary") or run.get("idea"))),
                   ("约束与假设", _bullets((intake.get("constraints") or []) + (intake.get("assumptions") or []))),
                   ("需求与验收", "\n\n".join(requirements)))
    specification = document("规格与设计",
                             ("冻结规格 SHA-256", _inline(run.get("spec_hash"))),
                             ("规格快照", _raw(spec)), ("建设方案", _raw(inline.get("plan"))),
                             ("设计评审", _raw(run.get("design_review"))))

    def operation(item):
        return " · ".join(_string(item.get(k)) for k in ("node", "id", "label", "model", "status", "summary")
                          if item.get(k))

    tasks = document("任务与编排",
                     ("关键路径", _inline(" → ".join(plan.get("critical_path") or []))),
                     ("预计总工时", _inline(plan.get("total_hours"))),
                     ("编排分工", _bullets(operation(a) for a in agents if a.get("node") == "planning")),
                     ("任务与依赖", _raw(run.get("work_plan") or plan.get("tasks"))))
    if legacy:
        scope = "旧版原型记录的是模拟交付与验收。"
    elif run.get("variant") == "custom":
        scope = "按需网页使用静态检查与模型审阅。浏览器行为需要手动验收。"
    else:
        scope = "命令行用例与交付复验以实际执行记录为准。"
    suites = {stage: {k: row[k] for k in ("label", "pattern", "passed", "tests", "returncode") if k in row}
              for stage, row in (run.get("test_summary") or {}).items() if isinstance(row, dict)}
    tests = document("测试与审查", ("验证范围", scope),
                     ("验收清单", _raw(run.get("cases") or inline.get("implementation_test"))),
                     ("自动化测试结果", _raw(suites)),
                     ("逐项检查", _bullets(
                         f"{'通过' if c['passed'] else '未通过'} · {c['node']} · {c['name']}　{c['detail']}"
                         for c in evidence["checks"])),
                     ("审查结果", _raw(run.get("review") or inline.get("implementation_review"))),
                     ("交付复验", _raw(package.get("cold_start"))))
    proof = document("执行证据",
                     ("运行变更", _bullets(f"{c['at']} · {c['node']} · {c['title']}　{c['detail']}"
                                             for c in evidence["changes"])),
                     ("执行者记录", _bullets(operation(a) for a in agents)),
                     ("产物登记", _bullets(
                         f"{f['node']} · {f['title']} · {f['path'] or '内联 JSON'} · {f['size']} B · SHA-256 {f['sha256']}"
                         for f in evidence["files"])),
                     ("交付包 SHA-256", _inline(package.get("sha256"))),
                     ("追溯摘要", _raw((run.get("traceability") or {}).get("summary"))))
    entries = journal["entries"]
    ids = {e["id"]: i for i, e in enumerate(entries, 1)}
    timeline = []
    for e in entries:
        note = _KINDS[e["kind"]]
        if e["kind"] == "question":
            note += "（已解决）" if e["resolved"] else "（待解决）"
        if e["parentId"]:
            note += f" 第 {ids[e['parentId']]} 条提问"
        author = ("Agent · " if e["isAgent"] else "") + e["author"]
        where = labels.get(e["node"], e["node"] or "项目")
        timeline.append(f"### {ids[e['id']]}　{note} · {_inline(where)}\n\n"
                        f"{_inline(author)} · {_inline(e['createdAt'])}\n\n{_raw(e['text'])}")
    notes = document("协作记录", (f"待解决问题 {journal['openQuestions']} 项", "\n\n".join(timeline)))
    return {"proposal.md": proposal, "prd.md": prd, "spec.md": specification, "tasks.md": tasks,
            "test.md": tests, "evidence.md": proof, "journal.md": notes}
