import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

from app import WorkbenchServer
from workflow.engine import WorkflowEngine
from workflow.provider import DemoProvider
from workflow.store import RunStore


class KernelHttpTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        engine = WorkflowEngine(
            RunStore(Path(self.directory.name) / "kernel-http.sqlite3"),
            DemoProvider(),
        )
        self.server = WorkbenchServer(0, engine, "demo", {"economy": "demo"})
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()

    def request(self, method, path, payload=None):
        headers = {}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            data = response.read()
            content_type = response.headers.get("Content-Type", "")
            if "application/json" in content_type:
                data = json.loads(data)
            return response.status, data
        finally:
            connection.close()

    def test_kernel_page_and_info(self):
        status, page = self.request("GET", "/kernel")
        self.assertEqual(status, 200)
        self.assertIn("任务编排内核", page.decode("utf-8"))
        status, info = self.request("GET", "/api/kernel/info")
        self.assertEqual(status, 200)
        self.assertIn("B01", info["modules"])
        self.assertEqual(info["modes"], ["base", "enhanced", "hybrid"])

    def test_create_step_run_and_delete(self):
        status, run = self.request("POST", "/api/kernel/runs", {
            "title": "HTTP 内核运行",
            "mode": "enhanced",
        })
        self.assertEqual(status, 201)
        run_id = run["run_id"]
        self.assertEqual(run["status"], "running")
        self.assertEqual(len(run["state"]["tasks"]), 23)

        status, step = self.request(
            "POST", f"/api/kernel/runs/{run_id}/step", {})
        self.assertEqual(status, 200)
        self.assertEqual(step["state"]["tasks"]["T-D000"]["status"], "SUCCEEDED")
        self.assertGreater(step["version"], run["version"])

        status, finished = self.request(
            "POST", f"/api/kernel/runs/{run_id}/run", {"max_steps": 100})
        self.assertEqual(status, 200)
        self.assertEqual(finished["status"], "completed")

        status, replay = self.request(
            "GET", f"/api/kernel/runs/{run_id}/replay")
        self.assertEqual(status, 200)
        self.assertTrue(replay["replay"]["matches"])

        status, deleted = self.request(
            "DELETE", f"/api/kernel/runs/{run_id}")
        self.assertEqual(status, 200)
        self.assertEqual(deleted["deleted"], run_id)
        status, error = self.request("GET", f"/api/kernel/runs/{run_id}")
        self.assertEqual(status, 404)
        self.assertEqual(error["error"]["code"], "unknown_run")

    def test_roundtable_message_and_events(self):
        status, run = self.request("POST", "/api/kernel/runs", {
            "title": "HTTP 圆桌",
        })
        self.assertEqual(status, 201)
        run_id = run["run_id"]
        self.request("POST", f"/api/kernel/runs/{run_id}/step", {})
        status, message = self.request(
            "POST", f"/api/kernel/runs/{run_id}/messages",
            {"task_id": "T-D001", "content": "请补充失败原因。"},
        )
        self.assertEqual(status, 202)
        self.assertEqual(message["status"], "queued")

        status, events = self.request(
            "GET", f"/api/kernel/runs/{run_id}/events?after=0")
        self.assertEqual(status, 200)
        self.assertTrue(any(event["type"] == "message.queued"
                            for event in events["events"]))

        status, error = self.request(
            "POST", f"/api/kernel/runs/{run_id}/messages",
            {"task_id": "T-D000", "content": "迟到"},
        )
        self.assertEqual(status, 409)
        self.assertEqual(error["error"]["code"], "roundtable_closed")


if __name__ == "__main__":
    unittest.main()
