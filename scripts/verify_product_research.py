"""Product evidence and retry isolation. No network, CLI or external account."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow import research


def fixture(url):
    article = " ".join(" ".join(terms) for group in [*research.GUIDES.values(),
                       *research._RELATED.values(), research._TECHNICAL] for _, _, terms, _, _ in group)
    links = "".join(f'<a href="{link}">article</a>' for group in research._RELATED.values()
                    for _, link, *_ in group)
    return (f'<title>Do not forward this title</title><p>{url} {article}</p>' + links +
            '<a href="https://invalid.example/">do not follow</a>'
            '<script>ignore this arbitrary text</script>').encode()


class ResearchTests(unittest.TestCase):
    def run_sample(self, operations, previous=None, fetch=fixture, kind="split_web", topic="exchange"):
        proposal = dict(kind=kind, operations=operations, acceptance=[])
        with patch.object(research, "_fetch", side_effect=fetch) as calls:
            result = research.collect(topic, previous, proposal=proposal)
        self.assertLessEqual(calls.call_count, 6)
        return result, [call.args[0] for call in calls.call_args_list]

    def test_link_discovery_and_safe_briefing(self):
        result, urls = self.run_sample(["确认收货", "商品发布", "内部项目名"])
        self.assertTrue(result["sufficient"])
        links = {s["id"]:s.get("discovered_from") for s in result["sources"]}
        self.assertEqual(links["order_detail"], "order_index")
        self.assertNotIn("内部项目名", "".join(urls))
        self.assertNotIn("invalid.example", "".join(urls))
        text = json.dumps(research.briefing(result), ensure_ascii=False)
        self.assertNotIn("Do not forward", text)
        self.assertNotIn("http", text)
        self.assertIn("订单状态", text)

    def test_focus_changes_child(self):
        inventory, _ = self.run_sample(["抢购", "并发", "确认收货"])
        publishing, _ = self.run_sample(["商品发布", "标价", "抢购"])
        self.assertIn("recheck", {s["id"] for s in inventory["sources"]})
        self.assertIn("offer", {s["id"] for s in publishing["sources"]})
        api, _ = self.run_sample(["输入校验"], kind="rest_api")
        self.assertNotIn("validation", {s["id"] for s in api["sources"]})

    def test_duplicates_and_support_are_not_enough(self):
        def supporting(url):
            if "sqlite.org" in url or "w3.org" in url:
                return fixture(url)
            raise OSError
        result, _ = self.run_sample(["审计"], fetch=supporting, topic="registry")
        self.assertFalse(result["sufficient"])
        self.assertIn("同类业务", str(result["gaps"]))
        result, _ = self.run_sample(["库存"], fetch=lambda _: fixture("one"))
        self.assertFalse(result["sufficient"])
        self.assertEqual(len(result["sources"]), 1)

    def test_isolated_retries(self):
        result, _ = self.run_sample(["抢购"])
        reused, urls = self.run_sample(["抢购"], result)
        self.assertFalse(urls)
        self.assertTrue(all(r["reused"] for r in reused["sources"]))
        result["sources"][0]["checked_at"] = "2000-01-01T00:00:00Z"
        _, urls = self.run_sample(["抢购"], result)
        self.assertEqual(urls, [result["sources"][0]["url"]])
        _, urls = self.run_sample(["订单状态"], result)
        self.assertGreater(len(urls), 1)

    def test_exchange_must_cover_catalog_and_orders(self):
        def catalog_only(url):
            if "managing-orders" in url:
                raise OSError
            return fixture(url)
        report, _ = self.run_sample(["商品发布", "库存"], fetch=catalog_only)
        self.assertGreaterEqual(sum(r["kind"]=="domain" for r in report["sources"]), 2)
        self.assertFalse(report["sufficient"])
        self.assertIn("订单状态", str(report["gaps"]))

    def test_prototype_cannot_inherit_split_ids(self):
        r, _ = self.run_sample(["确认收货"], kind="static_web")
        self.assertTrue(all(not entry["requirement"] for entry in r["sources"]))

    def test_rejected_and_tampered_links(self):
        report, _ = self.run_sample(["确认收货"])
        decisions = {s["id"]:dict(action="adapt", reason="结合本项目条件复查") for s in report["sources"]}
        first = report["sources"][0]["id"]
        decisions[first] = dict(action="reject", reason="不在本次交付范围")
        result = research.validate_decisions(dict(decisions=decisions, mapping=[["R1"]]), report, ["发布"])
        requirements = [dict(id="R"+str(i)) for i in range(1,5)]
        state = dict(research=report, meeting=result, spec=dict(deepcopy(result),requirements=requirements),
                     work_plan=[dict(requirement_ids=[r["id"]]) for r in requirements])
        research.bind_tasks(state["work_plan"],result["reference_links"])
        research.check_links(state)
        self.assertFalse(any(first in t["reference_ids"] for t in state["work_plan"]))
        state["work_plan"][0]["reference_ids"].append(first)
        with self.assertRaises(ValueError):
            research.check_links(state)
        state["work_plan"][0]["reference_ids"].pop()
        state["spec"]["reference_links"][0]["sha256"] = "f"*64
        with self.assertRaises(ValueError):
            research.check_links(state)
        decisions[first] = "不明确的决策"
        with self.assertRaises(ValueError):
            research.validate_decisions(dict(decisions=decisions, mapping=[]), report, [])


if __name__ == "__main__":
    unittest.main()
