"""Exercise the conversation entry and delivery from server-side, simulated model responses."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import argparse
import io
import json
import sys
from zipfile import ZipFile

parser = argparse.ArgumentParser()
parser.add_argument("--backend", type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument("--web", action="store_true")
parser.add_argument("--live-guides", action="store_true")
parser.add_argument("--iterations", action="store_true", help="Exercise component changes across versions")
parser.add_argument("--recovery", action="store_true", help="Inject failures and check recovery in an isolated project")
parser.add_argument("--desktop", action="store_true", help="Inspect the disposable version chain in Electron")
args = parser.parse_args()
sys.path.insert(0, str(args.backend.resolve()))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_preview_session import check_preview

from workflow import research
from workflow.architecture import route
from workflow.conversation import converse
from workflow.store import RunStore
from workflow.whitebox import WhiteboxEngine
from workflow.whitebox.split import arrange, verify_contract, get_profile
from workflow.whitebox.router import waves


class Provider:
    custom_ready = True
    mode = "compatible"
    calls = []

    def generate(self, role, prompt, payload, tier):
        msg = payload["message"]
        kind = "rest_api" if "只要接口" in msg else "split_web" if "前后端" in msg else "static_web"
        domain = "reservation" if "预约" in msg else "marketplace"
        design = dict(kind=kind, domain=domain, data="local" if kind=="static_web" else "shared",
                      roles=["申请人", "另一人"], operations=["查看", "提交", "取消"],
                      acceptance=["冲突写入只能一笔生效", "本人取消后恢复可用"],
                      reason="页面演示" + "本地即可" if kind=="static_web" else "多人操作需要事务与独占性", unmet=[])
        if "二手交易平台" in msg and kind != "static_web":
            design.update(domain="exchange", roles=["卖家","买家"], operations=["发布","下单","交付","收货"],
                          acceptance=["冲突写入只能一笔生效", "卖家交付后仅买家可确认收货"],
                          catalog=dict(title="附近市集", categories=["数码","书籍"],
                                       items=[["耳机","数码","九成新",1000],["画册","书籍","内页无涂写",500]]))
        if "图书台账" in msg and kind != "static_web":
            design.update(domain="registry", roles=["管理员","读者"], operations=["查看","新增","编辑","删除"],
                          acceptance=["只读身份不能修改", "修改后重新统计"],
                          catalog=dict(title="馆藏", categories=["文学","历史"], statuses=["可借","整理中"],
                                       unit="图书", name_label="书名", value_label="数量", value_unit="册",
                                       items=[["散文集","文学","可借",2],["地方志","历史","整理中",3]]))
        self.proposal = design
        return dict(model="fixture", data=dict(intent="build", title=msg, brief=msg, answer="开始", architecture=design))

    def prepare_web_job(self, role, prompt, data):
        def execute():
            self.calls.append((data["node"], role))
            out = dict(summary="fixture", verdict="pass")
            if data["node"] == "meeting" and role == "product":
                out.update(brand="晴空", decisions={ref["id"]:dict(action="adapt",reason=ref["proposal"]) for ref in data["references"]},
                           mapping=[["R2"], ["R3"]])
            if role == "scheduler":
                out["order"] = [t["id"] for t in data["tasks"]]
            return dict(data=out, model="fixture")
        return execute, "fixture", "fixture", False


def fixture(url):
    return b"<title>Public guide</title><p>" + url.encode() + b" " + b" ".join(
        " ".join(terms).encode() for group in research.GUIDES.values() for _, _, terms, _, _ in group) + b" commit rollback</p>"


def verify():
    provider = Provider()
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        engine = WhiteboxEngine(RunStore(work/"runs.db"), provider=lambda:provider)
        for domain, noun in [("registry", "图书台账"), ("reservation", "会议室预约"),
                             ("marketplace", "二手物品下单"), ("exchange", "二手交易平台")]:
            for variant, suffix in [("custom", "静态原型"), ("rest", "只要接口"), ("resource", "前后端分离")]:
                item = converse(engine, dict(message="做一个"+noun+suffix, offset=0))["run"]
                assert item["variant"] == variant
                if variant == "custom" or variant == "resource" and not args.web:
                    continue
                if domain=="reservation" and variant=="rest":
                    calls = len(provider.calls)
                    with patch.object(research, "_fetch", side_effect=OSError):
                        halted = engine.run_all(item["id"])
                    assert halted["stage"]=="meeting" and halted["status"]=="failed" and len(provider.calls)==calls, halted["error"]
                    engine.command(item["id"], "retry", halted["version"])
                done = engine.run_all(item["id"])
                assert done["status"]=="completed", (done["stage"],done["error"])
                assert done["delivery_status"]=="verified" and len(done["contracts"]["layers"])==5
                assert done["package"]["cold_probe"]["passed"] and done["package"]["cold_start"]["passed"]
                if domain == "exchange":
                    assert done["package"]["cold_probe"]["audit_entries"] == 6
                    assert done["package"]["cold_start"]["tests"] == 13
                    assert done["package"]["cold_probe"]["tests"] == (4 if variant=="rest" else 20)
                    assert {"B1","B2"} <= {task["id"] for task in done["work_plan"]}
                    # route() accepts the model proposal. The persisted architecture
                    # already contains a resolved research topic, not the input enum.
                    proposal = provider.proposal
                    assert not route(proposal, "需要真实支付", required=True)[0]
                    assert route(proposal, "不用接入支付\n不涉及真实支付", required=True, message="我想做一个二手交易平台"+suffix)[0] == variant
                    if variant == "rest":
                        assert not route(proposal, "我想做一个二手交易平台", required=True)[0]
                    assert not route(dict(proposal, kind="static_web", data="local"), "我想做一个二手交易平台", required=True)[0]
                assert done["orchestration"]["router"]["waves"] == waves(done["work_plan"])
                assert done["spec"]["mapping"][1]["contracts"]==["R3"] and len(done["spec"]["decisions"])>=2
                assert {r["source_id"] for r in done["spec"]["reference_links"]} == set(done["spec"]["decisions"])
                assert all('reference_ids' in task for task in done["work_plan"])
                payload, _ = engine.package_bytes(item["id"])
                check_preview(engine, done)
                with ZipFile(io.BytesIO(payload)) as z:
                    assert ("solution/frontend/index.html" in z.namelist()) == (variant=="resource")
                    assert "artifacts/research.json" in z.namelist()
                    trace = json.loads(z.read("artifacts/traceability.json"))["requirements"]
                    assert all(row["reference_ids"] == [link["source_id"] for link in done["spec"]["reference_links"]
                                                       if link["requirement"] == row["id"]] for row in trace)
                    assert "artifacts/quality.json" in z.namelist()
                    assert all("sqlite" not in name for name in z.namelist())
                    assert domain in z.read("solution/backend/server.py").decode()
                print(domain,variant,done["test_summary"]["api"]["tests"],done["test_summary"]["e2e"]["tests"],"cold OK",flush=True)
                done["test_summary"]["api"]["checks"][0]="different"
                try:
                    verify_contract(done,get_profile(done))
                except ValueError:
                    pass
                else:
                    raise AssertionError("tampered evidence")
                info = engine._load(item["id"])
                package = engine._workspace(info)/info["package"]["path"]
                package.write_bytes(b"missing")
                assert engine.get_run(item["id"])["delivery_status"]=="invalid"
        for msg in ["必须用 Java", "对接真实支付", "仅接口"]:
            assert route(dict(design_for_test(),kind="split_web"),msg,required=True)[0] is None
        try:
            waves([{"id":"A","depends_on":["B"]},{"id":"B","depends_on":["A"]}])
        except ValueError:
            pass
        else:
            raise AssertionError("cycle")


def design_for_test():
    return dict(domain="reservation", data="shared", roles=["用户"], operations=["提交"],
                acceptance=["拒绝重复提交"], reason="独立接口处理冲突", unmet=[])


if __name__ == "__main__":
    if args.recovery:
        from check_recovery import verify_recovery
        with patch.object(research, "_fetch", side_effect=fixture):
            verify_recovery(Provider, args.desktop)
    elif args.iterations:
        from check_iterations import check_iterations
        with patch.object(research, "_fetch", side_effect=fixture):
            check_iterations(Provider, args.web, args.desktop)
    elif args.live_guides:
        verify()
    else:
        with patch.object(research, "_fetch", side_effect=fixture):
            verify()
