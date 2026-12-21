"""Offline evidence, arbitration, budget, restart and route guard regressions."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verify_custom import CLICK, Scripted
from workflow.architecture import route
from workflow.provider import _request_attempt, ProviderError
from workflow.store import RunStore
from workflow.whitebox import WhiteboxEngine, WhiteboxError, convergence

EDGE = "--edge" in sys.argv
if EDGE:
    sys.argv.remove("--edge")


def counter():
    probe = dict(requirement_id="R1", steps=[dict(op="click", id="add")],
                 expect=dict(id="add", kind="text", contains="1"))
    state = dict(variant="custom", sources=dict(logic=CLICK, style="button{color:blue}",
                 markup='<button id="add">0</button>'), browser_plan=dict(probes=[probe]),
                 spec=dict(title="计数器", requirements=[dict(id="R1", element="add", acceptance="数字加一")]),
                 convergence={"policy": convergence.policy(50)})
    issue = dict(file="logic", category="implementation", requirement_id="R1", issue="点击后未显示 1",
                 steps="点击增加", expected="1", actual="0", evidence="b.onclick", probe=deepcopy(probe))
    return state, dict(role="technology", output=dict(findings=[issue]))


class Controller(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "test.db"
        self.provider = Scripted()
        self.engine = self.restart()

    def restart(self):
        return WhiteboxEngine(RunStore(self.path), provider=lambda: self.provider)

    def create(self, **kwargs):
        return self.engine.create_run("计数器", "点击", variant="custom", **kwargs)["id"]

    def test_run_budget(self):
        calls = []
        def send(*args):
            def counted():
                calls.append(args[0])
                return Scripted().generate(*args)
            return _request_attempt("cli", counted)
        self.provider.generate = send
        rid = self.create(request_limit=1)
        e = self.engine
        run = e.run_all(rid)
        self.assertEqual(run['resolution'], 'paused')
        self.assertEqual(len(calls), 1)
        self.assertEqual(run['budget']['used'], 1)
        with self.assertRaises(WhiteboxError):
            self.restart().command(rid, 'retry')
        newer = e.command(rid, 'set_budget', note='25', limits={'seconds': 500})
        self.assertEqual(newer['budget']['remaining'], 24)
        self.assertEqual(self.restart().get_run(rid)['budget']['limits'], {'seconds': 500})
        self.assertEqual(e.get_run(rid, at=run['version'])['budget']['limit'], 1)

    def test_receipt(self):
        def timeout(*_):
            def send():
                raise ProviderError("timeout", reason="transport_unknown")
            return _request_attempt("api", send)
        self.provider.generate = timeout
        rid = self.create()
        run = self.engine.run_all(rid)
        self.assertEqual(run['pause']['reason'], 'receipt_pending')
        e = self.restart()
        self.assertNotIn('retry', e.get_run(rid)['allowed_actions'])
        result = e.command(rid, 'acknowledge_pending', command_id='acked')
        self.assertIn('retry', result['allowed_actions'])
        self.assertGreater(result['budget']['used'], 0)
        self.assertEqual(e.command(rid, 'acknowledge_pending', command_id='acked')['version'], result['version'])

    def test_repeat_and_restart(self):
        self.provider.generate = lambda *_: (_ for _ in ()).throw(ValueError("同一个错误"))
        rid = self.create()
        self.engine.run_all(rid)
        second = self.engine.command(rid,'retry')
        self.assertEqual(second['resolution'], 'decision')
        with self.assertRaises(WhiteboxError):
            self.restart().run_all(rid)
        with self.assertRaises(WhiteboxError):
            self.restart().command(rid, 'retry')
        state = self.engine._load(self.create())
        state["status"] = state["nodes"][0]["status"] = "running"
        self.engine._append(state, "node.started", "模拟重启")
        e = self.restart()
        e.recover_interrupted()
        self.assertEqual(e.get_run(state["id"])["status"],"failed")

    def test_dispute_and_regression(self):
        state=dict(sources=dict(logic="a=1;",style="b{}",markup="<b/>"),spec={"requirements":[{"id":"R1"}]},
                   convergence={"policy":convergence.policy(50)})
        reports=[dict(role="technology", output=dict(findings=[{"file":"logic","issue":"未给证据"}]))]
        calls = []
        def missing(*args, **kwargs):
            calls.append(1)
            return [{"findings":[]}]
        for _ in range(2):
            with self.assertRaises(WhiteboxError):
                convergence.screen(state,missing,reports)
        self.assertEqual(len(calls),1)
        original = deepcopy(state["sources"])
        def repair(candidate,*args,**kwargs):
            candidate["sources"]["logic"] = "a=2;"
            return ["logic"], []
        with patch("workflow.whitebox.custom.repair",side_effect=repair), patch.object(
                convergence,"measure",side_effect=[dict(passed=['A'],failures=[]),dict(passed=['B','C'],failures=['A'])]):
            with self.assertRaises(WhiteboxError):
                convergence.revise(state,missing,[{"id":"D1"}], set(), self.fail)
        self.assertEqual(state["sources"],original)
        self.assertEqual(state["convergence"]["history"][-2]["decision"],"rollback")

    def test_architecture(self):
        plan = dict(kind="static_web",domain="general",data="local",roles=["教师"],operations=["查看"],
                    reason="仅展示年度支出趋势",acceptance=["图表可筛选"],unmet=[])
        self.assertEqual(route(plan,"学校财务图表",required=True)[0],"custom")
        self.assertIsNone(route(plan,"必须前后端分离",required=True)[0])
        plan.update(kind="split_web", domain="campus_expense",data="shared",reason="持久化审批和审计")
        self.assertEqual(route(plan,"需要报销审批",required=True)[0],"finance")
        self.assertIsNone(route(plan,"对接真实支付",required=True)[0])
        self.assertIsNone(route(dict(plan,domain="general"),"其他业务",required=True)[0])

    def test_disproof_scoped_to_exact_probe_and_candidate(self):
        state, report = counter()
        proof = dict(passed=["case-1"], failures=[], manifest="digest")
        with patch.object(convergence, "measure", return_value=proof) as measure:
            for role in ("technology","product"):
                row = dict(report, role=role)
                convergence.screen(state, self.fail, [row])
                self.assertEqual(row["output"]["findings"], [])
                self.assertTrue(report["output"]["findings"])
            self.assertEqual(measure.call_count, 1)
            with self.assertRaises(WhiteboxError):
                convergence.before_audit(state)
            state["sources"]["logic"] += " // changed"
            measure.return_value = dict(proof, passed=[], failures=["未显示 1"])
            convergence.before_audit(state)
            convergence.screen(state, self.fail, [report])
            self.assertTrue(report["output"]["findings"])
            self.assertEqual(measure.call_count, 2)
            report["output"]["findings"][0]["probe"]["steps"][0]["id"] = "other"
            with self.assertRaises(WhiteboxError):
                convergence.screen(state, self.fail, [report])
            self.assertEqual(measure.call_count, 2)

    def test_no_progress_never_writes_and_uses_independent_strategy(self):
        state, _ = counter()
        initial = deepcopy(state["sources"])
        seats = []
        def jobs(requests, context, **kwargs):
            seats.append(requests[0][0])
            return [dict(strategy="改用独立的点击事件监听")]
        def repair(candidate, jobs, tickets, **kwargs):
            self.assertEqual(candidate["sources"], initial)
            candidate["sources"]["logic"] += " // " + tickets[0]["strategy"]
            return ["logic"], []
        with patch("workflow.whitebox.custom.repair", side_effect=repair), patch.object(
                convergence, "measure", return_value=dict(passed=["layout-1280"],failures=["未显示 1"])):
            with self.assertRaises(WhiteboxError):
                convergence.revise(state,jobs,[dict(id="D1",seat="technology")],set(),self.fail)
        self.assertEqual(state["sources"], initial)
        self.assertEqual(seats, ["product"])
        self.assertEqual(state["convergence"]["attempts"], {"D1":2})
        self.assertEqual(state["convergence"]["best"]["hash"], convergence.key(initial))

    @unittest.skipUnless(EDGE, "运行 --edge 验证真实反证")
    def test_real_browser_disproves_only_when_click_works(self):
        state, raw = counter()
        report = deepcopy(raw)
        convergence.screen(state, self.fail, [report])
        self.assertEqual(report["output"]["findings"], [])
        self.assertEqual(state["convergence"]["history"][-1]["decision"], "disproved")
        state["sources"]["logic"] = "/* b.onclick */"
        convergence.screen(state, self.fail, [raw])
        self.assertEqual(len(raw["output"]["findings"]), 1)


if __name__ == "__main__":
    unittest.main()
