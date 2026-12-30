"""无网络、无密钥验证按需生成，使用可重复的模型响应。"""
import io
import json
from hashlib import sha256
import tempfile
from threading import Barrier
import zipfile
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.store import RunStore
from workflow.whitebox.custom import release
from workflow.whitebox.engine import WhiteboxEngine, WhiteboxError

CLICK = "let n=0;\r\nconst b=document.getElementById('add');b.onclick=()=>b.textContent=++n;"


def proof(ticket, evidence="b.onclick=()=>b.textContent=++n"):
    return dict(id=ticket, passed=True, reason="点击后递增并回写数字", evidence=evidence)


class Scripted:
    mode = "deepseek"
    block = False

    def generate(self, role, prompt, payload, tier):
        node = payload["node"]
        result = {"summary": "计数器"}
        if node == "meeting":
            result.update(must_have=["增加"], concerns=["重复提交"])
        elif node == "spec":
            result.update(title="计数器", requirements=[dict(title="点击", acceptance="数字加一", element="add")])
        elif node == "planning":
            result.update(markup="按钮", style="背景", logic="递增", hours=dict(markup=1,style=4,logic=2))
        elif node == "coding":
            result.update(code={"markup":'<button id="add">0</button>',"style":"button{color:green}",
                                "logic":"let n = 0;"}[role])
        elif node == "e2e_test":
            result.update(cases=["R1 点击后显示 1"], probes=[
                dict(requirement_id="R1", steps=[dict(op="click", id="add")],
                     expect=dict(id="add", kind="text", contains="1")),
                dict(requirement_id="R1", steps=[dict(op="eval", id="add")],
                     expect=dict(id="add", kind="text", contains="2"))])
        elif node == "review":
            if role == "logic":
                result.update(code=CLICK if not self.block else "let n = 0;")
            else:
                result.update(findings=[dict(file="logic", issue="无点击事件")]
                              if role=="technology" and (self.block or "onclick" not in payload["sources"]["logic"]) else [],
                              rechecks=[proof(d["id"]) for d in payload["previous"]])
        return dict(model="scripted", data=result)


class Mixed(Scripted):
    """两个文件、同席两条，只有一条需要再次返修。"""
    def __init__(self):
        self.parallel = Barrier(2, timeout=5)
        self.work = []

    def generate(self, role, prompt, payload, tier):
        if payload["node"] != "review":
            return super().generate(role, prompt, payload, tier)
        sources = payload["sources"]
        result = dict(summary="混合问题", findings=[], rechecks=[])
        if role in ("logic", "style"):
            assert set(sources) == {"markup", role}
            assert all(d["file"] == role for d in payload["findings"])
            self.work.append((role, [d["id"] for d in payload["findings"]]))
            if role == "style" or "onclick" not in sources["logic"]:
                self.parallel.wait()
                result["code"] = CLICK if role == "logic" else "button{color:#222}"
            else:
                result["code"] = CLICK + "b.title='数字加一';"
        elif "onclick" not in sources["logic"]:
            if role == "product":
                result["findings"] = [dict(file="style", issue="低对比度", requirement_id="R1")]
            elif role == "technology":
                result["findings"] = [dict(file="logic", issue=v) for v in ("无点击事件", "无动作提示")]
        else:
            for item in payload["previous"]:
                ticket = item["id"]
                if ticket == "D1":
                    assert role == "product"
                    reply = dict(proof(ticket, "color:#222"), reason="文字已改为深色")
                elif ticket == "D2":
                    assert role == "technology"
                    reply = proof(ticket)
                else:
                    assert role == "technology" and ticket == "D3"
                    reply = (dict(proof(ticket, "b.title='数字加一'"), reason="已有加一提示")
                             if "b.title" in sources["logic"]
                             else dict(id=ticket, passed=False, reason="仍未说明按钮动作",
                                       evidence="b.onclick=()=>b.textContent=++n"))
                result["rechecks"].append(reply)
        return dict(model="scripted", data=result)


class LocalEdits(Scripted):
    def __init__(self, cycle=False):
        self.repairs = self.rechecks = 0
        self.cycle = cycle

    def generate(self, role, prompt, payload, tier):
        out = super().generate(role, prompt, payload, tier)
        data = out["data"]
        if payload["node"] == "review" and role == "logic":
            self.repairs += 1
            before, after = ("let n = 0;", CLICK) if self.repairs == 1 else (CLICK, "let n = 0;")
            data.pop("code")
            data["edits"] = [dict(before=before, after=after)]
        elif payload["node"] == "review" and role == "technology" and payload["previous"]:
            self.rechecks += 1
            if self.rechecks == 1:
                data["rechecks"] = [dict(id="D1", passed=False, reason="点击无效果",
                                          evidence=CLICK if self.cycle else "invented()")]
        return out


class Ambiguous(Scripted):
    """模拟漏答、越席、重复、无凭据、虚构凭据和字符串冒充布尔值。"""
    retry = False

    def generate(self, role, prompt, payload, tier):
        out = super().generate(role, prompt, payload, tier)
        if payload["node"] == "review" and role in ("technology", "product") and not self.retry:
            result = out["data"]
            if result["findings"]:
                result["findings"] = [dict(file="logic", issue=f"问题 {i}") for i in range(7)]
            elif "onclick" in payload["sources"]["logic"]:
                result["rechecks"] = [proof("D2")] if role == "product" else [
                    proof("D3"), proof("D3"), proof("D4", ""), proof("D5", "invented()"),
                    dict(proof("D6"), passed="true")]
                if any(d["id"] == "D7" for d in payload["previous"]):
                    result["rechecks"].append(proof("D7"))
        return out


class InvalidSyntax(Scripted):
    def generate(self, role, prompt, payload, tier):
        out = super().generate(role, prompt, payload, tier)
        if role == "logic" and payload["node"] == "coding":
            out["data"]["code"] = "let n = ;"
        elif role == "logic" and payload["node"] == "api_test":
            out["data"]["code"] = CLICK
        return out


with tempfile.TemporaryDirectory() as folder:
    provider = Scripted()
    engine = WhiteboxEngine(RunStore(Path(folder)/"test.db"),provider=lambda:provider)
    run = engine.create_run("计数器", "做一个计数器", variant="custom")
    result = engine.run_all(run["id"])
    assert result["status"] == "completed", (result["node"],result["error"])
    assert result["plan"]["critical_path"] == ["markup","style"]
    defect, = result["defects"]
    assert defect["status"] == "closed" and defect["verification"] and defect["fix_attempts"] == 1
    assert defect["fix_agent_id"] == f"{run['id']}/review/logic"
    assert defect["verify_agent_id"] == f"{run['id']}/review/technology"
    assert defect["evidence"] in CLICK and defect["verified_sha256"] == sha256(CLICK.encode()).hexdigest()
    with zipfile.ZipFile(io.BytesIO(engine.package_bytes(run["id"])[0])) as archive:
        rules = "artifacts/UI-DESIGN.md"
        assert archive.namelist().count(rules) == 1
        digest = sha256(archive.read(rules)).hexdigest()
        assert digest + "  " + rules in archive.read("MANIFEST.sha256").decode().splitlines()
        assert any(a["path"] == rules and a["sha256"] == digest for a in result["artifacts"])
        assert b"onclick" in archive.read("solution/app.js")
        assert b'reqboard' not in archive.read("solution/index.html")
        assert json.loads(archive.read("artifacts/defects.json")) == [defect]
        matrix = json.loads(archive.read("artifacts/traceability.json"))
        assert matrix["summary"]["browser_verified"] == 0
        assert matrix["summary"]["rejected_probes"] == 2
        assert matrix["summary"]["browser_probes"] == 1
        assert matrix["requirements"][0]["probe_numbers"] == [1]
        assert matrix["requirements"][0]["manual_cases"][0] == "R1 点击后显示 1"
        probe, = json.loads(archive.read("artifacts/browser-checks.json"))["probes"]
        assert probe["steps"] == [{"op": "click", "id": "add"}]
        assert len(matrix["requirements"][0]["checks"]) == 2
        assert matrix["requirements"][0]["browser_verified"] is False
        assert sha256(archive.read("solution/app.js")).hexdigest() == defect["verified_sha256"]
    for invalid in (dict(defect, verified_sha256="stale"), dict(defect, verify_agent_id=defect["fix_agent_id"]),
                    dict(defect, evidence="not in the code")):
        try:
            release(engine, dict(result, defects=[invalid]), None, None)
        except WhiteboxError as exc:
            assert exc.code == "review_blocked"
        else:
            raise AssertionError("发布未拦截失效证据")
    provider.block = True
    fork = engine.create_run("迭代", "", variant="custom", source_id=run["id"], revision="修改样式")
    fork = engine.run_all(fork["id"])
    assert fork["status"]=="failed" and fork["stage"]=="review" and not fork["package"], fork["error"]
    assert len(fork["defects"]) == 1 and fork["defects"][0]["fix_attempts"] == 1
    assert "未改变源码" in fork["error"]
    assert not any(a["context"].get("mode") == "verify" for a in fork["agent_runs"])
    assert fork["defects"][0]["status"] == "open"

    provider = LocalEdits()
    partial = engine.run_all(engine.create_run("局部替换", "", variant="custom", source_id=run["id"])["id"])
    assert partial["status"] == "completed", partial["error"]
    assert provider.repairs == 1 and provider.rechecks == 2
    assert partial["sources"]["logic"] == CLICK
    provider = LocalEdits(cycle=True)
    cycle = engine.run_all(engine.create_run("拒绝循环", "", variant="custom", source_id=run["id"])["id"])
    assert cycle["status"] == "failed" and "已经检查过" in cycle["error"], cycle["error"]
    assert cycle["sources"]["logic"] == CLICK and not cycle["package"]
    assert provider.repairs == 2 and provider.rechecks == 1

    provider = Mixed()
    mixed = engine.run_all(engine.create_run("多问题", "", variant="custom", source_id=run["id"])["id"])
    assert mixed["status"] == "completed", mixed["error"]
    assert sorted(provider.work) == [("logic", ["D2", "D3"]), ("logic", ["D3"]), ("style", ["D1"])]
    assert [d["fix_attempts"] for d in mixed["defects"]] == [1, 1, 2]
    assert len({d["verified_sha256"] for d in mixed["defects"]}) == 2
    assert all(d["status"] == "closed" and d["requirement_id"] == "R1" for d in mixed["defects"])
    assert not any(a["node"] == "review" and a["path"] == "solution/index.html" for a in mixed["artifacts"])

    provider = Ambiguous()
    blocked = engine.run_all(engine.create_run("不完整复验", "", variant="custom", source_id=run["id"])["id"])
    assert blocked["status"] == "failed" and blocked["stage"] == "review" and not blocked["package"]
    assert [d["status"] for d in blocked["defects"]] == ["open"]*6 + ["closed"]
    assert [a["role"] for a in blocked["agent_runs"] if a["node"] == "review"][-2:] == ["technology", "technology"]
    assert all(d["fix_attempts"] == 1 for d in blocked["defects"])
    assert json.loads((engine.root/blocked["id"]/"artifacts/defects.json").read_text(encoding="utf8")) == blocked["defects"]
    provider.retry = True
    try:
        engine.command(blocked["id"], "retry", note="R100 style 不存在的需求")
    except WhiteboxError as exc:
        assert exc.code == "invalid_observation"
    else:
        raise AssertionError("invalid requirement accepted")
    resumed = engine.command(blocked["id"], "retry", note="复测时按钮递增，请检查当前文件")
    assert resumed["review_observation"]["note"].startswith("复测")
    retried = engine.run_all(blocked["id"])
    assert retried["status"] == "completed", retried["error"]
    assert [d["id"] for d in retried["defects"]] == [d["id"] for d in blocked["defects"]]
    assert all(d["fix_attempts"] == 1 and d["status"] == "closed" for d in retried["defects"])

    provider = InvalidSyntax()
    static = engine.run_all(engine.create_run("语法返修", "", variant="custom", source_id=run["id"])["id"])
    assert static["status"] == "completed", static["error"]
    with zipfile.ZipFile(io.BytesIO(engine.package_bytes(static["id"])[0])) as archive:
        assert any("issue" in item for item in json.loads(archive.read("artifacts/static-before-repair.json")))
        assert not any("issue" in item for item in json.loads(archive.read("artifacts/static.json")))
    print("OK: targeted parallel repair, per-ID evidence, partial closure, bounded rejection, retry, syntax and ZIP")

