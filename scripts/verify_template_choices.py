"""Exercise template selection against deterministic proposals, with no external calls."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.architecture import route
from workflow.project_templates import options


def proposal(kind, domain=None, **changes):
    domain = domain or ("general" if kind == "static_web" else "exchange")
    value = dict(kind=kind, domain=domain, data="local" if kind == "static_web" else "shared",
                 operations=["浏览"], roles=["用户"], acceptance=["条目可见"],
                 reason="按访问方式划分职责", unmet=[])
    if domain == "exchange":
        value["catalog"] = dict(title="闲置市集", categories=["书籍", "数码"],
                                items=[["画册", "书籍", "无涂画", 2500], ["键盘", "数码", "白色", 7000]])
    if domain == "registry":
        value["catalog"] = dict(title="馆藏", categories=["文学", "历史"], statuses=["可借", "整理中"],
                                unit="图书", name_label="书名", value_label="数量", value_unit="册",
                                items=[["散文集", "文学", "可借", 2], ["地方志", "历史", "整理中", 3]])
    value.update(changes)
    return value


def choose(message, kind, *, previous=None, brief="", **fields):
    return route(proposal(kind, **fields), message + "\n" + brief, message=message,
                 required=True, previous=previous)


class Choices(unittest.TestCase):
    def check_choice(self, result, variant, key):
        chosen, memo, note = result
        self.assertEqual((chosen, note), (variant, ""))
        selection = memo["selection"]
        self.assertEqual(selection["selected"], memo["templates"][0]["id"])
        self.assertEqual(selection["selected"], key)
        self.assertTrue(selection["reason"])
        allowed = {row["id"]: row["name"] for row in options(False) if row["scope"] != "component"}
        others = selection["alternatives"]
        self.assertEqual(len({row["id"] for row in others}), 2)
        for row in others:
            self.assertNotEqual(row["id"], key)
            self.assertEqual(allowed[row["id"]], row["name"])
            self.assertTrue(row["reason"])

    def test_same_business_different_outputs(self):
        self.check_choice(choose("只做二手交易平台静态原型", "static_web"), "custom", "T01")
        self.check_choice(choose("只做二手交易平台的静态网页", "static_web"), "custom", "T01")
        self.check_choice(choose("二手交易平台只要交互原型", "static_web"), "custom", "T02")
        self.check_choice(choose("只做二手交易平台的 REST API", "rest_api"), "rest", "T06")
        self.check_choice(choose("我想做一个二手交易平台", "split_web"), "resource", "T05")

    def test_mismatches(self):
        for text, kind in [
                ("二手交易平台", "rest_api"), ("只做交易平台交互原型", "split_web"),
                ("二手交易平台不要原型", "static_web"), ("只做二手交易平台的静态网页", "split_web"),
                ("只做原型", "rest_api"), ("仅前端", "split_web"), ("不需要后端", "split_web"),
                ("只做订单 API", "static_web"), ("只做订单 API", "split_web"),
                ("只交付接口，但还要前端", "rest_api"), ("前后端分离", "rest_api"),
                ("二手交易平台必须接入真实支付", "split_web")]:
            with self.subTest(text=text, kind=kind):
                chosen, memo, note = choose(text, kind)
                self.assertIsNone(chosen)
                self.assertTrue(note)
                self.assertNotIn("selection", memo)

    def test_user_text_takes_precedence(self):
        self.check_choice(choose("只做静态页面，不需要后端接口", "static_web"), "custom", "T01")
        self.check_choice(choose("我想做二手交易平台，不接入真实支付", "split_web",
                                 brief="仅做接口"), "resource", "T05")
        self.check_choice(choose("只做二手交易平台的前端", "static_web",
                                 brief="需要后端接口与 SQLite"), "custom", "T01")
        self.check_choice(choose("不要只做 API，需要前后端分离", "split_web"), "resource", "T05")
        self.check_choice(choose("二手交易平台只展示我参与的订单", "split_web"), "resource", "T05")
        self.check_choice(choose("全栈工程师的个人介绍页面", "static_web"), "custom", "T01")
        self.check_choice(choose("二手交易平台，不要全栈，只做 API", "rest_api"), "rest", "T06")

    def test_existing_version(self):
        previous = dict(variant="rest", architecture=proposal("rest_api"))
        result = choose("只改品牌名", "rest_api", previous=previous, brand="闲时")
        self.check_choice(result, "rest", "T06")
        self.assertEqual([row["id"] for row in result[1]["templates"]], ["T06", "T12"])
        self.assertIsNone(choose("只改品牌名", "split_web", previous=previous, brand="闲时")[0])
        self.check_choice(choose("改成前后端分离", "split_web", previous=previous), "resource", "T05")

    def test_other_domains_and_accessories(self):
        self.check_choice(choose("开一个会议室预约网站", "split_web", domain="reservation"), "resource", "T05")
        self.check_choice(choose("预约接口", "rest_api", domain="reservation"), "rest", "T06")
        result = choose("做图书台账", "split_web", domain="registry")
        self.check_choice(result, "resource", "T04")
        self.assertEqual([row["id"] for row in result[1]["templates"]], ["T04", "T10"])
        self.check_choice(choose("计算器", "static_web"), "custom", "T02")


if __name__ == "__main__":
    unittest.main()
