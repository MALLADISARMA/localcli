"""Tests for Phase 4 history recording, commands, and metrics."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from localci.commands.history import history_command
from localci.commands.metrics import metrics_command
from localci.history.recorder import build_execution_record, sanitize_text
from localci.history.storage import FILENAME, load_history, save_history
from localci.utils.exceptions import LocalCIError


def _run(run_id: str, status: str = "success", duration: float = 1.0,
         passed: int = 1, failed: int = 0, skipped: int = 0) -> dict:
    return {
        "run_id": run_id,
        "timestamp": "2026-01-01T00:00:00+00:00",
        "project": "test",
        "project_path": "/tmp/test",
        "language": "Python",
        "status": status,
        "duration_seconds": duration,
        "total_stages": passed + failed + skipped,
        "successful_stages": passed,
        "failed_stages": failed,
        "skipped_stages": skipped,
        "stages": [],
    }


class HistoryStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)

    def test_missing_and_creating_history(self):
        self.assertEqual(load_history(self.directory), {"version": 1, "runs": []})
        save_history(self.directory, {"version": 1, "runs": [_run("one")]})
        self.assertTrue((self.directory / FILENAME).exists())

    def test_preserves_and_rejects_duplicates(self):
        save_history(self.directory, {"version": 1, "runs": [_run("one")]})
        loaded = load_history(self.directory)
        loaded["runs"].append(_run("two"))
        save_history(self.directory, loaded)
        self.assertEqual([run["run_id"] for run in load_history(self.directory)["runs"]],
                         ["one", "two"])
        with self.assertRaises(LocalCIError):
            save_history(self.directory, {"version": 1, "runs": [_run("one"), _run("one")]})

    def test_corrupted_and_invalid_history(self):
        path = self.directory / FILENAME
        path.write_text("{bad", encoding="utf-8")
        with self.assertRaises(LocalCIError):
            load_history(self.directory)
        path.write_text(json.dumps({"version": 1, "runs": {}}), encoding="utf-8")
        with self.assertRaises(LocalCIError):
            load_history(self.directory)


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)

    def test_success_partial_skipped_and_timeout_records(self):
        configuration = {"project": "demo"}
        for summary, expected in (
            ({"total": 1, "passed": 1, "failed": 0, "skipped": 0,
              "overall_status": "SUCCESS", "duration_seconds": 1.2,
              "stages": [{"name": "Build", "status": "PASSED", "command": ["python", "build.py"],
                          "start_time": "2026-01-01T00:00:00+00:00",
                          "end_time": "2026-01-01T00:00:01+00:00",
                          "duration": 1.0, "exit_code": 0, "error": None}]}, "success"),
            ({"total": 2, "passed": 1, "failed": 1, "skipped": 0,
              "overall_status": "PARTIAL", "duration_seconds": 2.0,
              "stages": [{"name": "Fail", "status": "FAILED", "command": ["bad"],
                          "duration": 1.0, "exit_code": None,
                          "error": "Command timed out after 30 seconds."}]}, "partial"),
            ({"total": 1, "passed": 0, "failed": 0, "skipped": 1,
              "overall_status": "SKIPPED", "duration_seconds": 0.0,
              "stages": [{"name": "Skip", "status": "SKIPPED", "command": ["skip"],
                          "duration": 0.0, "exit_code": None, "error": "Skipped"}]}, "skipped"),
        ):
            record = build_execution_record(configuration, summary, self.directory)
            self.assertEqual(record["status"], expected)
            self.assertEqual(record["project"], "demo")
            self.assertTrue(record["run_id"])
            self.assertTrue(record["timestamp"].endswith("+00:00"))
        timeout = build_execution_record(configuration, {
            "total": 1, "passed": 0, "failed": 1, "skipped": 0,
            "overall_status": "FAILED", "duration_seconds": 1.0,
            "stages": [{"name": "Test", "status": "FAILED", "command": ["test"],
                        "duration": 1.0, "exit_code": None,
                        "error": "Command timed out after 30 seconds."}],
        }, self.directory)
        self.assertIn("timed out", timeout["stages"][0]["error"])

    def test_secret_masking(self):
        text = sanitize_text("PASSWORD=hunter2 TOKEN=abc Authorization: Bearer secret123 --api-key=xyz")
        self.assertNotIn("hunter2", text)
        self.assertNotIn("abc", text)
        self.assertNotIn("secret123", text)
        self.assertNotIn("xyz", text)
        self.assertIn("[REDACTED]", text)


class HistoryMetricsCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)

    def _history(self):
        save_history(self.directory, {"version": 1, "runs": [
            _run("success-one", "success", 1.0, 2, 0, 0),
            _run("failed-one", "failed", 3.0, 0, 2, 0),
            _run("partial-one", "partial", 2.0, 1, 1, 0),
            _run("skipped-one", "skipped", 0.0, 0, 0, 2),
        ]})

    def test_history_filters_limit_and_details(self):
        self._history()
        with patch("pathlib.Path.cwd", return_value=self.directory):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(history_command(limit=2), 0)
            self.assertIn("skipped-one", output.getvalue())

            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(history_command(status="failed"), 0)
            self.assertIn("failed-one", output.getvalue())

            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(history_command(run_id="failed-one"), 0)
            self.assertIn("failed-one", output.getvalue())

            with self.assertRaises(LocalCIError):
                history_command(run_id="unknown")
            with self.assertRaises(LocalCIError):
                history_command(limit=-1)

    def test_metrics_counts_rates_and_last(self):
        self._history()
        with patch("pathlib.Path.cwd", return_value=self.directory):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(metrics_command(), 0)
            text = output.getvalue()
            self.assertIn("Total Runs: 4", text)
            self.assertIn("Successful Runs: 1", text)
            self.assertIn("Failed Runs: 1", text)
            self.assertIn("Partial Runs: 1", text)
            self.assertIn("Skipped Runs: 1", text)
            self.assertIn("Success Rate: 25.00%", text)
            self.assertIn("Failure Rate: 25.00%", text)

            output = io.StringIO()
            with redirect_stdout(output):
                metrics_command(last=2)
            self.assertIn("Total Runs: 2", output.getvalue())
            with self.assertRaises(LocalCIError):
                metrics_command(last=0)


if __name__ == "__main__":
    unittest.main()
