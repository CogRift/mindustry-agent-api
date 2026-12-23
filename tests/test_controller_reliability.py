import importlib.util
import io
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

    def test_model_operation_enum_excludes_hallucinated_and_chat_operations(self):
        allowed = controller.OUTPUT_SCHEMA["properties"]["actions"]["items"]["properties"]["op"]["enum"]
        self.assertIn("world.query.blocksInRadius", allowed)
        self.assertNotIn("resources.all", allowed)
        self.assertNotIn("worker.find", allowed)
        self.assertNotIn("worker.runnable", allowed)
        self.assertNotIn("world.query.blocksInRadiusNext", allowed)
        self.assertNotIn("chat.send", allowed)
        self.assertNotIn("worker.register", allowed)
        self.assertNotIn("worker.pause", allowed)
        self.assertNotIn("worker.list", allowed)

    def test_radius_scan_automatically_consumes_pages_and_counts_ore(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            self.isolated(stack, pathlib.Path(td))
            responses = [
                [{"status": "ok", "payload": {"blocks": [
                    {"x": 1, "y": 2, "oreItem": "copper"},
                    {"x": 2, "y": 3, "oreItem": "sand"},
                ], "total": 3, "cursor": "cursor-1", "hasMore": True}}],
                [{"status": "ok", "payload": {"blocks": [
                    {"x": 4, "y": 5, "oreItem": "copper"},
                ], "total": 3, "cursor": "cursor-1", "hasMore": False}}],
            ]
            calls = []
            def fake_tty(lines, health_probe=False):
                calls.append(lines[0])
                return responses.pop(0)
            stack.enter_context(patch.object(controller, "tty", side_effect=fake_tty))
            result = controller.execute_actions([
                {"op": "world.query.blocksInRadius", "payload": {"x": 1, "y": 2, "radius": 20}}
            ], "test")
            self.assertEqual(len(calls), 2)
            self.assertIn("world.query.blocksInRadiusNext", calls[1])
            self.assertEqual(result[0]["scan"]["pages"], 2)
            self.assertEqual(result[0]["scan"]["read"], 3)
            self.assertFalse(result[0]["scan"]["hasMore"])
            self.assertEqual(result[0]["scan"]["oreCounts"], {"copper": 2, "sand": 1})

    def test_radius_scan_consumes_all_thirteen_pages_for_1257_blocks(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            self.isolated(stack, pathlib.Path(td))
            pages = []
            for page_index in range(13):
                count = 57 if page_index == 12 else 100
                rows = [{"x": page_index * 100 + i, "y": 1, "oreItem": "copper"} for i in range(count)]
                pages.append({"status": "ok", "payload": {
                    "blocks": rows, "total": 1257,
                    "cursor": f"cursor-{page_index + 1}" if page_index < 12 else None,
                    "hasMore": page_index < 12,
                }})
            calls = []
            def fake_tty(lines, health_probe=False):
                calls.append(lines[0])
                if len(calls) == 1:
                    return [pages.pop(0)]
                return [pages.pop(0)]
            stack.enter_context(patch.object(controller, "tty", side_effect=fake_tty))
            result = controller.execute_actions([
                {"op": "world.query.blocksInRadius", "payload": {"x": 1, "y": 2, "radius": 20}}
            ], "test")
            scan = result[0]["scan"]
            self.assertEqual(len(calls), 13)
            self.assertEqual(scan["pages"], 13)
            self.assertEqual(scan["read"], 1257)
            self.assertEqual(scan["total"], 1257)
            self.assertFalse(scan["hasMore"])
            self.assertEqual(scan["oreCounts"], {"copper": 1257})
            self.assertIn("WORLD_SCAN_COMPLETE", (pathlib.Path(td) / "controller.log").read_text())

    def test_http_400_retries_with_smaller_context_without_changing_model_settings(self):
        captured = []
        response = {"message": {"content": json.dumps({"memory": "retry ok", "actions": [], "workerReports": []})}}
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(response).encode()
        def fake_urlopen(request, timeout):
            captured.append(json.loads(request.data.decode()))
            if len(captured) == 1:
                raise controller.urllib.error.HTTPError("http://ollama/api/chat", 400, "context too long", {}, io.BytesIO(b'{"error":"context length exceeded"}'))
            return FakeResponse()
        context = {
            "goal": "audit " + "g" * 5000,
            "activeWorker": {"id": "defense-perimeter", "task": "defense turret perimeter " + "t" * 1000},
            "players": {"players": [{"id": i, "name": "player" + str(i)} for i in range(20)]},
            "events": [{"priority": "LOW", "type": "noise", "data": {"value": "n" * 500}} for _ in range(30)],
            "workerFindings": [{"status": "cycle-error", "detail": "d" * 500} for _ in range(30)],
            "resources": {"items": {"copper": 100}},
            "coreLocations": [{"x": i, "y": i} for i in range(50)],
        }
        with patch.object(controller.urllib.request, "urlopen", side_effect=fake_urlopen):
            answer = controller.infer(context, "system prompt " + "s" * 1500)
        self.assertEqual(answer["memory"], "retry ok")
        self.assertEqual(len(captured), 2)
        first_user = captured[0]["messages"][1]["content"]
        second_user = captured[1]["messages"][1]["content"]
        self.assertLess(len(second_user), len(first_user))
        for request in captured:
            self.assertEqual(request["model"], controller.MODEL)
            self.assertIs(request["think"], False)
            self.assertEqual(request["options"], {"num_predict": 256, "temperature": 0.1})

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

    def test_chat_batch_normalization_and_deduplication(self):
        memory = {"recentChat": [], "pendingChat": []}
        batch = {"type": "chatBatch", "data": {"messages": [
            {"id": "m1", "sequence": 1, "playerName": "Alice", "text": "help"},
            {"id": "m2", "sequence": 2, "playerName": "Bob", "text": "build"},
        ]}}
        envelope = {"priority": "normal", "sequence": 12, "event": batch["data"] | {"type": "chatBatch"}}
        added = controller.append_chat_messages(memory, [envelope])
        self.assertEqual(len(added), 2)
        self.assertEqual(len(controller.append_chat_messages(memory, [envelope])), 0)
        self.assertEqual([x["id"] for x in memory["pendingChat"]], ["m1", "m2"])

    def test_model_inference_explicitly_disables_thinking(self):
        captured = {}
        response = {"message": {"content": json.dumps({"memory": "ok", "actions": [], "workerReports": []})}}
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(response).encode()
        def fake_urlopen(request, timeout):
            captured.update(json.loads(request.data.decode()))
            return FakeResponse()
        with patch.object(controller.urllib.request, "urlopen", side_effect=fake_urlopen):
            controller.infer({"goal": "test"})
        self.assertIs(captured.get("think"), False)

    def test_invalid_json_uses_one_compact_retry_without_changing_generation_parameters(self):
        captured = []
        responses = [
            {"message": {"content": '{"memory":"truncated","actions":[{'}},
            {"message": {"content": json.dumps({"memory": "scan sector", "actions": [{"op": "world.query.blocksInRadius", "payload": {"x": 10, "y": 20, "radius": 20}}], "workerReports": [{"id": "explore", "status": "scanning", "detail": "sector"}]})}},
        ]
        class FakeResponse:
            def __init__(self, value): self.value = value
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(self.value).encode()
        def fake_urlopen(request, timeout):
            captured.append(json.loads(request.data.decode()))
            return FakeResponse(responses.pop(0))
        context = {"goal": "scan", "activeWorker": {"id": "explore", "task": "scan a sector"}, "coreLocations": [{"x": 10, "y": 20}]}
        with patch.object(controller.urllib.request, "urlopen", side_effect=fake_urlopen):
            answer = controller.infer(context)
        self.assertEqual(len(captured), 2)
        for request in captured:
            self.assertIs(request.get("think"), False)
            self.assertEqual(request["options"], {"num_predict": 256, "temperature": 0.1})
        self.assertEqual(answer["actions"][0]["op"], "world.query.blocksInRadius")
        self.assertEqual(captured[1]["format"]["properties"]["actions"]["maxItems"], 1)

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
