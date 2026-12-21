"""No model or network. Classify explicit requests and verify frozen evidence."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.architecture import route
from workflow.exchange.server import CONFIG
from workflow.whitebox import split


def example():
    return dict(kind="split_web", domain="exchange", roles=["卖家", "买家"], data="shared",
                operations=["发布", "独占下单", "收货"], acceptance=["取消后可重新下单"],
                reason="前后端分离，服务端处理并发交易", research="domain", unmet=[],
                catalog={k: copy.deepcopy(CONFIG[k]) for k in ("title", "categories", "items")})


def plan(message, brief="", proposal=None):
    return route(proposal or example(), message + "\n" + brief, required=True, message=message)


class Scope(unittest.TestCase):
    def test_suggestion_is_not_a_requirement(self):
        message = "我想做一个二手交易平台"
        variant, memo, note = plan(message, "兼顾电脑和手机浏览体验。不接入真实支付。")
        self.assertEqual((variant, note), ("resource", ""))
        self.assertEqual(memo["boundary"]["suggestions"], ["移动端适配"])
        self.assertNotIn(message, str(memo["boundary"]))
        self.assertEqual(memo["template_revision"], 2)
        self.assertEqual(memo["templates"][0]["id"], "T05")

    def test_unsupported_commitments_do_not_pass(self):
        for msg in ("二手交易平台必须有手机端", "不做手机端，但需要微信支付", "二手交易平台要在线聊天"):
            with self.subTest(msg=msg):
                self.assertIsNone(plan(msg)[0])
        self.assertIsNone(plan("我想做一个二手交易平台", proposal=dict(example(), acceptance=["适配手机"]))[0])
        self.assertEqual(plan("二手交易平台，不需要手机端，不接入真实支付")[0], "resource")

    def test_static_and_api(self):
        static = dict(example(), kind="static_web", data="local", domain="general", research="none")
        self.assertIsNone(plan("我想做一个二手交易平台", proposal=static)[0])
        self.assertEqual(plan("只做二手交易平台静态原型", proposal=static)[0], "custom")
        api = dict(example(), kind="rest_api")
        self.assertEqual(plan("二手交易平台只要接口", proposal=api)[0], "rest")

    def test_template_pin_and_fallback(self):
        _, memo, _ = plan("我想做一个二手交易平台")
        state = dict(variant="resource", architecture=memo)
        new = split.sources(state)
        del memo["template_revision"]
        old = split.sources(state)
        self.assertEqual([k for k in new if new[k] != old[k]], ["frontend/app.js"])
        self.assertNotIn("productArtwork", old["frontend/app.js"])
        self.assertIn("productArtwork(listing)", new["frontend/app.js"])
        memo["template_revision"] = 999
        with self.assertRaises(ValueError):
            split.sources(state)

    def test_incomplete_evidence_is_blocked(self):
        _, memo, _ = plan("只做二手交易平台的 API", proposal=dict(example(), kind="rest_api"))
        profile = split.get_profile(dict(variant="rest", architecture=memo))
        from workflow.whitebox.exchange_probe import CHECKS
        report = dict(passed=True, domain="exchange", audit_entries=6, tests=4, checks=list(CHECKS), restart=True)
        self.assertEqual(len(split.assertions(profile, report, True)), 4)
        for detail in (dict(domain="registry"), dict(audit_entries=5), dict(restart=False), dict(checks=["发布与校验"]*4)):
            with self.assertRaises(ValueError):
                split.assertions(profile, dict(report, **detail), True)


if __name__ == "__main__":
    unittest.main()
