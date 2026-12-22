import importlib.util
import json
import pathlib
import subprocess
import tempfile
import time
import unittest
from contextlib import ExitStack
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("mlogly_controller", ROOT / "scripts/mlogly-ai-controller.py")
controller = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(controller)


class ControllerReliabilityTests(unittest.TestCase):
    def isolated(self, stack, root):
        stack.enter_context(patch.object(controller, "ROOT", root))
        stack.enter_context(patch.object(controller, "LOG", root / "controller.log"))
        stack.enter_context(patch.object(controller, "SNAPSHOT_FILE", root / "snapshot.json"))
        stack.enter_context(patch.object(controller, "OPS", root / "ops.txt"))
        stack.enter_context(patch.object(controller, "API_MIN_INTERVAL", 0))
        controller.LAST_API_CALL = 0
        controller.API_LAST_CLASS_LOG = {}
        controller.SNAPSHOT_REBOOTSTRAPPING = False
        controller.API_UNREACHABLE = False
        controller.API_FAILURES = 0
        controller.API_RETRY_AT = 0
        controller.PLAYER_UNAVAILABLE_LOGGED = False
        controller.PLAYER_RETRY_AFTER = 0
        controller.snapshot_cursor = None

    def test_persistent_workers_are_selected_round_robin(self):
        workers = [
            {"id": "surge-production", "task": "produce", "priority": 100, "state": "RUNNING"},
            {"id": "defense-perimeter", "task": "defend", "priority": 99, "state": "RUNNING"},
            {"id": "explore", "task": "scan", "priority": 98, "state": "RUNNING"},
            {"id": "runtime-auditor", "task": "audit", "priority": 60, "state": "STOPPED"},
        ]
        first, cursor = controller.select_runnable_worker(workers, 0)
        second, cursor = controller.select_runnable_worker(workers, cursor)
        third, cursor = controller.select_runnable_worker(workers, cursor)
        self.assertEqual([first["id"], second["id"], third["id"]],
                         ["surge-production", "defense-perimeter", "explore"])
        wrapped, cursor = controller.select_runnable_worker(workers, cursor)
        self.assertEqual(wrapped["id"], "surge-production")
        self.assertIsNone(controller.select_runnable_worker([], 0)[0])

    def test_worker_cycle_reports_inference_failure(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            root = pathlib.Path(td)
            self.isolated(stack, root)
            reports = []
            stack.enter_context(patch.object(controller, "infer", side_effect=TimeoutError("model timeout")))
            stack.enter_context(patch.object(controller, "report_worker",
                                              side_effect=lambda wid, status, detail: reports.append((wid, status, detail)) or True))
            with self.assertRaises(TimeoutError):
                controller.run_worker({"id": "explore", "task": "scan"}, {"players": {"players": []}})
            self.assertEqual(reports[0][0:2], ("explore", "cycle-error"))
            self.assertIn("TimeoutError", reports[0][2])

    def test_api_error_classes(self):
        self.assertEqual(controller.classify_api_error("NETWORK_ERROR"), "api_unreachable")
        self.assertEqual(controller.classify_api_error("PROVIDER_RESTARTED"), "rebootstrap")
        self.assertEqual(controller.classify_api_error("SNAPSHOT_NOT_FOUND"), "rebootstrap")
        self.assertEqual(controller.classify_api_error("PLAYER_UNAVAILABLE"), "player_backoff")
        self.assertEqual(controller.classify_api_error("INVALID_OPERATION"), "other")

    def test_resource_and_uncollected_metadata_are_not_actionable(self):
        self.assertFalse(controller.actionable_event({"type": "resources", "data": {"copper": 100}}))
        self.assertFalse(controller.actionable_event({"type": "processorNotifications", "data": {"status": "NOT_COLLECTED"}}))
        self.assertTrue(controller.actionable_event({"type": "processorNotifications", "data": {"status": "collected"}}))

    def test_gameplay_events_are_actionable(self):
        for kind in ("messages", "blockChanges", "attention", "playerChanges", "chat"):
            with self.subTest(kind=kind):
                self.assertTrue(controller.actionable_event({"type": kind, "data": {}}))

    def test_action_parser_normalizes_operation_aliases(self):
        parsed = controller.parse_model_output(
            '{"memory":"test","actions":[{"operation":"plan.save","args":{"name":"x","blocks":[]}}],"workerReports":[]}'
        )
        self.assertEqual(parsed["actions"], [{"op": "plan.save", "payload": {"name": "x", "blocks": []}}])

    def test_stale_snapshot_errors_trigger_snapfull_rebootstrap(self):
        for code in ("PROVIDER_RESTARTED", "SNAPSHOT_NOT_FOUND"):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as td, ExitStack() as stack:
                root = pathlib.Path(td)
                self.isolated(stack, root)
                calls = []
                def fake_run(args, **kwargs):
                    calls.append(args)
                    if "snapfull" in args:
                        return subprocess.CompletedProcess(args, 0, '{"snapshotId":"fresh-cursor"}\n', "")
                    response = {"status": "error", "error": {"code": code}}
                    return subprocess.CompletedProcess(args, 1, json.dumps(response) + "\n", "")
                stack.enter_context(patch.object(controller.subprocess, "run", side_effect=fake_run))
                rows = controller.tty(["raw snapshot.create {}"])
                self.assertEqual(rows[0]["error"]["code"], code)
                self.assertEqual(controller.snapshot_cursor, "fresh-cursor")
                self.assertEqual(json.loads((root / "snapshot.json").read_text())["snapshotId"], "fresh-cursor")
                self.assertEqual(len(calls), 2)
                self.assertIn("snapfull", calls[1])

    def test_connection_refused_enters_retry_backoff(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            root = pathlib.Path(td)
            self.isolated(stack, root)
            response = {"status": "error", "error": {"code": "NETWORK_ERROR", "message": "Connection refused"}}
            failed = subprocess.CompletedProcess([], 2, json.dumps(response) + "\n", "Connection refused")
            stack.enter_context(patch.object(controller.subprocess, "run", return_value=failed))
            with self.assertRaises(controller.ApiUnavailable):
                controller.tty(["raw core.ping {}"])
            self.assertEqual(controller.API_FAILURES, 1)
            self.assertFalse(controller.API_UNREACHABLE)
            self.assertGreater(controller.API_RETRY_AT, time.monotonic())

    def test_player_unavailable_is_backed_off_without_repeated_log(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            root = pathlib.Path(td)
            self.isolated(stack, root)
            response = {"status": "error", "error": {"code": "PLAYER_UNAVAILABLE", "message": "no local player"}}
            failed = subprocess.CompletedProcess([], 1, json.dumps(response) + "\n", "")
            stack.enter_context(patch.object(controller.subprocess, "run", return_value=failed))
            controller.tty(["raw build.queue.status {}"])
            controller.tty(["raw build.queue.status {}"])
            log = (root / "controller.log").read_text()
            self.assertEqual(log.count("API_CLASS PLAYER_UNAVAILABLE"), 1)
            self.assertGreater(controller.PLAYER_RETRY_AFTER, time.monotonic())


if __name__ == "__main__":
    unittest.main()
