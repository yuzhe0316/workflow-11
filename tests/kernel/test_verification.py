import subprocess
import sys
import unittest
from pathlib import Path

from workflow.kernel.verification import run_verification

ROOT = Path(__file__).resolve().parents[2]


class VerificationTests(unittest.TestCase):
    def test_all_eleven_checks_pass(self):
        report = run_verification()
        self.assertEqual(report["total"], 11)
        self.assertEqual(report["passed"], 11, [
            (item["id"], item["error"]) for item in report["checks"]
            if not item["passed"]
        ])
        self.assertTrue(report["ok"])
        ids = [item["id"] for item in report["checks"]]
        self.assertEqual(ids, [f"V{index:02d}" for index in range(1, 12)])

    def test_cli_entrypoint_returns_zero(self):
        script = ROOT / "workflow_runtime" / "verify_contracts.py"
        completed = subprocess.run(
            [sys.executable, str(script), "--json"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr or completed.stdout)
        self.assertIn('"passed": 11', completed.stdout)


if __name__ == "__main__":
    unittest.main()
