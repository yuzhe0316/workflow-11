"""Run with python scripts/verify_request_ledger.py. Only simulated transports."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.local_driver import LocalDriver
from workflow.provider import AnthropicMessagesProvider, ChatCompletionsProvider, DemoProvider, ProviderError
from workflow.store import RunStore
from workflow.whitebox.engine import WhiteboxEngine
from workflow.whitebox.request_ledger import Ledger


API = ChatCompletionsProvider(endpoint="https://fixture.invalid/v1/chat/completions",
                              model="fixture", api_key="fixture-credential")
CLI = LocalDriver("fixture", "local-model")


def generate(client):
    return client.generate("product", "private prompt", {"kind": "web_project"}, "balanced")


def response(*args):
    return io.BytesIO(json.dumps({
        "choices": [{"message": {"content": '{"summary":"private answer"}'}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 5},
    }).encode())


class RequestLedgerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "runs.sqlite3"
        self.store = RunStore(self.path)
        for run_id in ("api", "cli"):
            self.store.append(dict(id=run_id, version=0, node="coding", stage="coding"), "run.created", "fixture")
        self.ledger = Ledger(self.store)
        self.enterContext(patch("workflow.local_driver.drivers", return_value={"fixture": {"argv": ["fixture"]}}))
        self.cli = self.enterContext(patch("workflow.local_driver._invoke", return_value=b'{"summary":"ok"}'))
        self.api = self.enterContext(patch("workflow.provider._open_request", side_effect=response))

    def track(self, run="api", limit=30, seat="markup", ledger=None, limits=None):
        return (ledger or self.ledger).track(run, "coding", seat, "AG-1", limit, limits)

    def test_version_receipts_are_live_only_and_never_transferred(self):
        engine = WhiteboxEngine(self.store)
        first = engine.create_run("财务", "校园财务系统，支持报销和预算管理。", variant="finance")["id"]
        with self.track(run=first):
            generate(API)
        fork = self.store.get(first)
        fork.update(id="v2", budget_parent=first, version=0)
        self.store.append(fork, "run.created", "fixture")
        with self.track(run="v2"):
            generate(CLI)
        for run, channel, tokens in ((first, "api", 8), ("v2", "cli", None)):
            with patch.object(engine.ledger, "summary", wraps=engine.ledger.summary) as summary:
                detail = engine.get_run(run)
                summary.assert_called_once()
            self.assertEqual(detail["budget"]["used"], 2)
            receipt, = detail["agent_receipts"]
            self.assertEqual((receipt["channel"], receipt["tokens"]), (channel, tokens))
            self.assertEqual((receipt["agent_id"], receipt["node_id"]), ("AG-1", "coding"))
            self.assertNotIn("agent_receipts", detail["budget"])
            self.assertNotIn("agent_receipts", self.store.get(run))
            self.assertNotIn("agent_receipts", engine.get_run(run, at=1))
        self.assertTrue(self.store.delete_run(first))
        survivor = WhiteboxEngine(RunStore(self.path)).get_run("v2")
        self.assertEqual(survivor["budget"]["used"], 2)
        self.assertEqual([r["channel"] for r in survivor["agent_receipts"]], ["cli"])

    def test_token_budget_serializes_until_receipt(self):
        limits = {"tokens": 8}
        barrier = Barrier(4, timeout=8)

        def slow_response(*args):
            time.sleep(0.12)
            return response()

        def worker(index):
            barrier.wait()
            with self.track(seat=str(index), limits=limits):
                try:
                    generate(API)
                except ProviderError as error:
                    return error.reason
                return "sent"

        self.api.side_effect = slow_response
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertCountEqual(pool.map(worker, range(4)), ["sent", *(["budget_exhausted"] * 3)])
        self.assertEqual(self.api.call_count, 1)
        book = Ledger(RunStore(self.path))
        data = book.summary("api", 30, limits)
        self.assertEqual((data["limits"], data["known_tokens"], data["remaining"]), (limits, 8, 29))
        self.assertIn("Token", data["stop_reason"])
        self.assertGreater(data["elapsed_seconds"], 0)
        self.assertEqual(book.summary("api", 30, {"tokens": 9})["stop_reason"], "")

    def test_unknown_usage_does_not_become_free(self):
        for channel, client, limits, label in (("api", API, {"usd": 1.25}, "费用"),
                                               ("cli", CLI, {"tokens": 500}, "Token")):
            with self.track(channel, limits=limits):
                generate(client)
                with self.assertRaises(ProviderError) as blocked:
                    generate(client)
                self.assertEqual(blocked.exception.reason, "budget_exhausted")
            summary = self.ledger.summary(channel, 30, limits)
            self.assertIn(label, summary["stop_reason"])
            self.assertIn("缺少", summary["stop_reason"])
            self.assertEqual(summary["used"], 1)
            self.assertEqual(self.ledger.summary(channel, 30)["stop_reason"], "")

    def test_historical_and_failed_receipts_cost_and_elapsed(self):
        self.api.side_effect = [response(), HTTPError(API.endpoint, 429, "busy", {}, None)]
        with self.track():
            generate(API)
            with self.assertRaises(ProviderError):
                generate(API)
        # Prior schema stores only ISO timestamps. A long idle gap must not
        # count, while spent time and cost from the failed request must count.
        with self.store._write_connection() as conn:
            for state, month, cost in (("succeeded", 1, 0.1), ("failed", 2, 0.2)):
                day = f"2026-0{month}-01T00:00:"
                conn.execute("UPDATE model_requests SET started_at=?,finished_at=?,estimated_cost_usd=? WHERE state=?",
                             (day + "00.000+00:00", day + "01.500+00:00", cost, state))
        book = Ledger(RunStore(self.path))
        for limits, label in (({"usd": 0.3}, "费用"), ({"seconds": 3}, "时长")):
            summary = book.summary("api", 30, limits)
            self.assertEqual((summary["elapsed_seconds"], summary["estimated_cost_usd"]), (3, 0.3))
            self.assertIn(label, summary["stop_reason"])
            with self.track(ledger=book, limits=limits), self.assertRaises(ProviderError) as blocked:
                generate(API)
            self.assertEqual(blocked.exception.reason, "budget_exhausted")
        self.assertEqual(self.api.call_count, 2)
        self.assertFalse(book.summary("api", 30, {"usd": 0.31, "seconds": 4})["stop_reason"])

    def test_invalid_limits_fail_closed(self):
        for limits in ({"tokens": -1}, {"seconds": True}, {"seconds": 1.5},
                       {"usd": float("nan")}, {"usd": 0}, {"cost": 1}):
            with self.assertRaises(ValueError), self.track(limits=limits):
                generate(API)
        self.api.assert_not_called()

    def test_last_slot_parallel_restart(self):
        for channel, client, send in (("api", API, self.api), ("cli", CLI, self.cli)):
            with self.subTest(channel=channel):
                with self.track(channel):
                    for _ in range(29):
                        generate(client)
                barrier = Barrier(4, timeout=10)

                def race(worker):
                    book = Ledger(RunStore(self.path))
                    barrier.wait()
                    with self.track(channel, seat=str(worker), ledger=book):
                        try:
                            generate(client)
                        except ProviderError as error:
                            return error.reason
                        return "sent"

                with ThreadPoolExecutor(max_workers=4) as pool:
                    outcomes = list(pool.map(race, range(4)))
                self.assertCountEqual(outcomes, ["sent", *(["budget_exhausted"] * 3)])
                book = Ledger(RunStore(self.path))
                with self.track(channel, ledger=book), self.assertRaises(ProviderError) as blocked:
                    generate(client)
                self.assertEqual(blocked.exception.reason, "budget_exhausted")
                summary = book.summary(channel, 30)
                self.assertEqual((summary[channel], summary["used"], summary["remaining"]), (30, 30, 0))
                self.assertEqual(send.call_count, 30)

    def test_retry_each_attempt_counted_and_aggregate_private(self):
        self.api.side_effect = [HTTPError(API.endpoint, 429, "busy", {}, None), response()]
        with self.track(limit=2):
            try:
                generate(API)
            except ProviderError as error:
                self.assertTrue(error.retryable)
                generate(API)
            with self.assertRaises(ProviderError) as blocked:
                generate(CLI)
        self.assertEqual(blocked.exception.reason, "budget_exhausted")
        self.cli.assert_not_called()
        receipts = []
        summary = self.ledger.summary("api", 2, receipts=receipts)
        self.assertEqual([r["state"] for r in receipts], ["failed", "succeeded"])
        for receipt in receipts:
            self.assertEqual(set(receipt), {"agent_id", "node_id", "channel", "state",
                                            "started_at", "finished_at", "tokens"})
        self.assertEqual((summary["failed"], summary["succeeded"], summary["api"]), (1, 1, 2))
        self.assertEqual((summary["known_tokens"], summary["tokens_unknown"]), (8, 1))
        with self.store._connection() as conn:
            rows = conn.execute("SELECT * FROM model_requests").fetchall()
        encoded = json.dumps([rows, summary, receipts], allow_nan=False)
        for private in ("private prompt", "fixture-credential", "private answer", API.endpoint):
            self.assertNotIn(private, encoded)
        self.assertTrue(self.store.delete_run("api"))
        self.assertEqual(self.ledger.summary("api", 2)["used"], 0)

    def test_timeout_requires_confirmation_and_never_refunds(self):
        for channel, client, send in (("api", API, self.api), ("cli", CLI, self.cli)):
            with self.subTest(channel=channel):
                send.side_effect = TimeoutError()
                with self.track(channel), self.assertRaises(ProviderError) as timeout:
                    generate(client)
                self.assertEqual(timeout.exception.reason, "receipt_pending")
                self.assertFalse(timeout.exception.retryable)
                book = Ledger(RunStore(self.path))
                self.assertEqual(book.summary(channel, 2)["pending"], 1)
                with self.track(channel, ledger=book), self.assertRaises(ProviderError) as blocked:
                    generate(client)
                self.assertEqual(blocked.exception.reason, "receipt_pending")
                self.assertEqual(send.call_count, 1)
                self.assertEqual(book.acknowledge(channel), 1)
                self.assertEqual(book.acknowledge(channel), 0)
                send.side_effect = response if channel == "api" else None
                with self.track(channel, limit=2, ledger=book):
                    generate(client)
                summary = book.summary(channel, 2)
                self.assertEqual((summary["pending"], summary["acknowledged"], summary["remaining"]), (0, 1, 0))

    def test_active_seat_cannot_be_acknowledged_or_dispatched_twice(self):
        observations = []

        def during_send(*args):
            book = Ledger(RunStore(self.path))
            observations.extend([book.summary("api", 3)["in_flight"], book.acknowledge("api")])
            receipts = []
            live, = book.summary("api", 3, receipts=receipts)["active_requests"]
            self.assertEqual(receipts[0]["state"], "in_flight")
            self.assertIsNone(receipts[0]["finished_at"])
            self.assertEqual((live["agent_id"], live["channel"]), ("AG-1", "api"))
            self.assertTrue(live["started_at"])
            self.assertEqual(book.summary("cli", 3)["active_requests"], [])
            with self.track(ledger=book):
                try:
                    generate(CLI)
                except ProviderError as error:
                    observations.append(error.reason)
            with self.track(seat="logic", ledger=book):
                generate(CLI)
            return response()

        self.api.side_effect = during_send
        with self.track():
            generate(API)
        self.assertEqual(observations, [1, 0, "receipt_pending"])
        self.assertEqual(self.cli.call_count, 1)
        self.assertEqual(self.ledger.summary("api", 3)["used"], 2)

    def test_process_dies_after_reservation(self):
        proc = subprocess.run([sys.executable, __file__, "--interrupt", str(self.path)], timeout=20)
        self.assertEqual(proc.returncode, 23)
        book = Ledger(RunStore(self.path))
        receipts = []
        self.assertEqual(book.summary("api", 30, receipts=receipts)["pending"], 1)
        self.assertEqual(receipts[0]["state"], "pending")
        self.assertIsNone(receipts[0]["finished_at"])
        with self.track(ledger=book), self.assertRaises(ProviderError) as blocked:
            generate(API)
        self.assertEqual(blocked.exception.reason, "receipt_pending")
        self.api.assert_not_called()
        self.assertEqual(book.acknowledge("api"), 1)
        receipts = []
        self.assertEqual(book.summary("api", 30, receipts=receipts)["remaining"], 29)
        self.assertEqual(receipts[0]["state"], "acknowledged")
        self.assertIn("缺少", book.summary("api", 30, {"seconds": 600})["stop_reason"])

    def test_only_actual_tracked_dispatches(self):
        with self.track(limit=0):
            DemoProvider().generate("product", "", {"kind": "brief"}, "balanced")
            with self.assertRaises(ProviderError):
                API.generate("product", "a" * 49000, {}, "balanced")
            with self.assertRaises(ProviderError):
                generate(LocalDriver("missing", "fixture"))
        generate(API)
        generate(CLI)
        self.assertEqual(self.ledger.summary("api", 1)["used"], 0)
        self.assertEqual((self.api.call_count, self.cli.call_count), (1, 1))
        anthropic = AnthropicMessagesProvider(endpoint="https://fixture.invalid/messages",
                                              model="fixture", api_key="fixture-credential")
        self.api.side_effect = [io.BytesIO(b'{"content":[{"type":"text","text":"{}"}]}')]
        with self.track(limit=1), self.assertRaises(ProviderError):
            generate(anthropic)
        self.assertEqual(self.ledger.summary("api", 1)["failed"], 1)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--interrupt"]:
        # Simulate process loss at the transport boundary without contacting a model.
        with patch("workflow.provider._open_request", side_effect=lambda *_: os._exit(23)):
            with Ledger(RunStore(sys.argv[2])).track("api", "coding", "markup", "AG-1", 30):
                generate(API)
    else:
        unittest.main()
