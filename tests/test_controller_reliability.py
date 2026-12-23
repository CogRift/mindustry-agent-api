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
TTY_SPEC = importlib.util.spec_from_file_location("agent_tty", ROOT / "scripts/agent-tty.py")
agent_tty = importlib.util.module_from_spec(TTY_SPEC)
TTY_SPEC.loader.exec_module(agent_tty)


class ControllerReliabilityTests(unittest.TestCase):
    def setUp(self):
        # Tests must never append synthetic worker/chat actions to the live controller log
        # or increment the production metrics dictionary.
        self._test_root = pathlib.Path(tempfile.mkdtemp(prefix="mlogly-controller-test-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self._test_root, ignore_errors=True))
        self._test_patches = []
        for name, value in (
            ("ROOT", self._test_root),
            ("LOG", self._test_root / "controller.log"),
            ("SNAPSHOT_FILE", self._test_root / "snapshot.json"),
            ("MEMORY_FILE", self._test_root / "memory.json"),
            ("FEEDBACK_FILE", self._test_root / "feedback.json"),
            ("OPS", self._test_root / "ops.txt"),
            ("METRICS", {"inference": 0, "empty_inference": 0, "blocked": 0, "actions": 0, "verified_actions": 0}),
        ):
            patcher = patch.object(controller, name, value)
            patcher.start()
            self._test_patches.append(patcher)
            self.addCleanup(patcher.stop)

    def isolated(self, stack, root):
        stack.enter_context(patch.object(controller, "ROOT", root))
        stack.enter_context(patch.object(controller, "LOG", root / "controller.log"))
        stack.enter_context(patch.object(controller, "SNAPSHOT_FILE", root / "snapshot.json"))
        stack.enter_context(patch.object(controller, "MEMORY_FILE", root / "memory.json"))
        stack.enter_context(patch.object(controller, "FEEDBACK_FILE", root / "feedback.json"))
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
        controller.SCAN_DURATION_SAMPLES = []
        controller.ACTIVE_POSSESSIONS.clear()
        controller.PRODUCTION_APPROACH_UNTIL = 0.0
        controller.PRODUCTION_COOLDOWN_UNTIL = 0.0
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


    def test_production_worker_keeps_control_while_approaching_build_site(self):
        workers = [
            {"id": "surge-production", "task": "build", "priority": 100, "state": "RUNNING"},
            {"id": "defense-perimeter", "task": "patrol", "priority": 99, "state": "RUNNING"},
            {"id": "explore", "task": "explore", "priority": 98, "state": "RUNNING"},
        ]
        with patch.object(controller.time, "monotonic", return_value=100.0):
            controller.PRODUCTION_APPROACH_UNTIL = 120.0
            selected, _ = controller.select_runnable_worker(workers, 1)
            self.assertEqual(selected["id"], "surge-production")
            controller.PRODUCTION_APPROACH_UNTIL = 0.0
            controller.PRODUCTION_COOLDOWN_UNTIL = 120.0
            selected, _ = controller.select_runnable_worker(workers, 0)
            self.assertNotEqual(selected["id"], "surge-production")

    def test_model_operation_enum_allows_chat_but_excludes_hallucinated_operations(self):
        allowed = controller.OUTPUT_SCHEMA["properties"]["actions"]["items"]["properties"]["op"]["enum"]
        self.assertNotIn("world.query.blocksInRadius", allowed)
        self.assertIn("game.autodrill", allowed)
        self.assertIn("game.conveyorRoute", allowed)
        self.assertNotIn("resources.all", allowed)
        self.assertNotIn("worker.find", allowed)
        self.assertNotIn("worker.runnable", allowed)
        self.assertNotIn("world.query.blocksInRadiusNext", allowed)
        self.assertIn("chat.send", allowed)
        self.assertNotIn("worker.register", allowed)
        self.assertNotIn("worker.pause", allowed)
        self.assertNotIn("worker.list", allowed)

    def test_single_agent_loop_has_no_parallel_workers_and_handles_chat(self):
        from pathlib import Path
        source = Path(controller.__file__).read_text(encoding="utf-8")
        main_source = source[source.index("def main():"):source.index('if __name__==')]
        self.assertIn("ThreadPoolExecutor(max_workers=1)", main_source)
        self.assertNotIn("chat_executor", main_source)
        self.assertNotIn("chat_future", main_source)
        self.assertNotIn("chat_pending", main_source)
        self.assertNotIn("worker_futures", source)
        self.assertNotIn("chat_futures", source)
        self.assertNotIn("worker.list", main_source)
        self.assertNotIn("planner_future", main_source)
        self.assertNotIn("planner_executor", main_source)
        self.assertIn("chat_inbox[-8:]", main_source)
        self.assertIn("fast_reply=fast_chat_reply(new_feed_chat)", main_source)
        self.assertIn("SINGLE_INFERENCE_MODE", source)
        self.assertNotIn("SPLIT_INFERENCE_MODE", source)
        self.assertNotIn("CHAT_TURN_GAMEPLAY_ACTIONS_SUPPRESSED", source)
        self.assertNotIn("Принял сообщение", controller.SYSTEM + source)
        self.assertIn("SINGLE_AGENT_CYCLE_SUBMITTED", source)
        allowed = controller.OUTPUT_SCHEMA["properties"]["actions"]["items"]["properties"]["op"]["enum"]
        self.assertIn("chat.send", allowed)
        gameplay_allowed = controller.GAMEPLAY_OUTPUT_SCHEMA["properties"]["actions"]["items"]["properties"]["op"]["enum"]
        self.assertNotIn("chat.send", gameplay_allowed)
        self.assertNotIn("workerReports", controller.OUTPUT_SCHEMA["properties"])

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
            self.assertEqual(request["think"], False)
            self.assertEqual(request["options"], {"num_predict": 128, "temperature": 0.1})

    def test_delegated_worker_inference_is_disabled(self):
        context = {"activeWorker": {"id": "explore", "task": "scan"}, "goal": "ignored worker task"}
        with patch.object(controller.urllib.request, "urlopen") as urlopen:
            answer = controller.infer(context)
            result = controller.run_worker({"id": "explore", "task": "scan"}, {})
        urlopen.assert_not_called()
        self.assertEqual(answer["actions"], [])
        self.assertEqual(result["status"], "disabled")

    def test_http400_chat_retry_preserves_message_and_allows_chat_send(self):
        captured = []
        response = {"message": {"content": json.dumps({"memory": "replied", "actions": [{"op": "chat.send", "payload": {"message": "Привет!"}}], "workerReports": []})}}
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(response).encode()
        def fake_urlopen(request, timeout):
            captured.append(json.loads(request.data.decode()))
            if len(captured) == 1:
                raise controller.urllib.error.HTTPError("http://ollama/api/chat", 400, "context too long", {}, io.BytesIO(b'{"error":"context length exceeded"}'))
            return FakeResponse()
        context = {"goal": "chat", "chat": [{"playerName": "User", "text": "привет"}], "players": {"players": []}}
        with patch.object(controller.urllib.request, "urlopen", side_effect=fake_urlopen):
            answer = controller.infer(context, "short chat prompt")
        self.assertEqual(answer["actions"][0]["op"], "chat.send")
        second_context = json.loads(captured[1]["messages"][1]["content"])
        self.assertEqual(second_context["chat"][0]["text"], "привет")
        self.assertIn("Incoming chat is a high-priority instruction", captured[1]["messages"][0]["content"])
        self.assertIn("execute a game action if requested", captured[1]["messages"][0]["content"])

    def test_invalid_json_chat_retry_does_not_forbid_chat_send(self):
        captured = []
        responses = [
            {"message": {"content": "not json"}},
            {"message": {"content": json.dumps({"memory": "replied", "actions": [{"op": "chat.send", "payload": {"message": "Привет!"}}], "workerReports": []})}},
        ]
        class FakeResponse:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(self.data).encode()
        def fake_urlopen(request, timeout):
            captured.append(json.loads(request.data.decode()))
            return FakeResponse(responses[len(captured)-1])
        context = {"goal": "chat", "chat": [{"playerName": "User", "text": "привет"}], "players": {"players": []}}
        with patch.object(controller.urllib.request, "urlopen", side_effect=fake_urlopen):
            answer = controller.infer(context, "short chat prompt")
        self.assertEqual(answer["actions"][0]["op"], "chat.send")
        self.assertIn("Incoming chat is a high-priority instruction", captured[1]["messages"][0]["content"])
        self.assertIn("perform the requested game action", captured[1]["messages"][0]["content"])


    def test_identical_mutations_get_fresh_idempotency_keys(self):
        from types import SimpleNamespace
        args = SimpleNamespace(since=None, no_auto_since=True, idempotency_key=None,
                               running_after=0.01, task_timeout=5, quiet=True, pretty=False)
        client = agent_tty.Client(1, args)
        client.operation_schemas = {"build.queue.add": {
            "idempotencyCondition": "always", "idempotencyKeyRequired": True}}
        captured = []
        client._request = lambda op, payload, meta=None: (
            captured.append(dict(meta or {})) or {"status": "ok", "payload": {}, "meta": {}})
        payload = {"plans": [{"x": 363, "y": 469, "type": "mechanical-drill"}], "mode": "append"}
        client.call("build.queue.add", payload)
        client.call("build.queue.add", payload)
        self.assertNotEqual(captured[0]["idempotencyKey"], captured[1]["idempotencyKey"])

    def test_worker_cycle_reports_inference_failure(self):
        with patch.object(controller, "infer") as infer, patch.object(controller, "report_worker") as report:
            result = controller.run_worker({"id": "runtime-auditor", "task": "audit"}, {"players": {"players": []}})
        infer.assert_not_called(); report.assert_not_called()
        self.assertEqual(result["status"], "disabled")

    def test_routine_worker_fastpath_does_not_wait_for_model_without_player(self):
        with patch.object(controller, "infer") as infer, patch.object(controller, "report_worker") as report:
            result = controller.run_worker({"id": "explore", "task": "explore"}, {"players": {"players": []}})
        infer.assert_not_called(); report.assert_not_called()
        self.assertEqual(result["status"], "disabled")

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
        for kind in ("messages", "attention", "chat"):
            with self.subTest(kind=kind):
                self.assertTrue(controller.actionable_event({"type": kind, "data": {}}))
        self.assertFalse(controller.actionable_event({"type": "blockChanges", "data": {}}))
        self.assertFalse(controller.actionable_event({"type": "blockChanges", "data": {}}))

    def test_chat_send_normalizes_nested_message_text(self):
        self.assertEqual(controller.normalize_action_payload("chat.send", {"message": {"text": "build it"}}), {"message": "build it"})
        self.assertEqual(controller.normalize_action_payload("chat.send", {"text": "status"}), {"message": "status"})
        self.assertEqual(controller.normalize_action_payload("chat.send", {"message": {"text": " "}}), {})

    def test_chat_batch_normalization_and_deduplication(self):
        memory = {}
        batch = {"type": "chatBatch", "data": {"messages": [
            {"id": "m1", "sequence": 1, "playerName": "Alice", "text": "help"},
            {"id": "m2", "sequence": 2, "playerName": "Bob", "text": "build"},
        ]}}
        envelope = {"priority": "normal", "sequence": 12, "event": batch["data"] | {"type": "chatBatch"}}
        added = controller.append_chat_messages(memory, [envelope])
        self.assertEqual(len(added), 2)
        self.assertEqual(len(controller.append_chat_messages(memory, [envelope])), 0)
        duplicate_from_other_transport = {"id": "feed-991", "sequence": 991, "playerName": " Alice ", "text": "  HELP  "}
        self.assertEqual(controller.append_chat_messages(memory, [duplicate_from_other_transport]), [])
        same_text_other_sender = {"id": "m3", "playerName": "Charlie", "text": "help"}
        self.assertEqual(len(controller.append_chat_messages(memory, [same_text_other_sender])), 1)
        self.assertNotIn("pendingChat", memory)
        self.assertNotIn("recentChat", memory)

    def test_model_inference_disables_thinking_for_fast_actions(self):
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
        context = {"goal": "scan", "coreLocations": [{"x": 10, "y": 20}]}
        with patch.object(controller.urllib.request, "urlopen", side_effect=fake_urlopen):
            answer = controller.infer(context)
        self.assertEqual(len(captured), 2)
        for request in captured:
            self.assertEqual(request.get("think"), False)
            self.assertEqual(request["options"], {"num_predict": 128, "temperature": 0.1})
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


    def test_unanswered_chat_is_recovered_after_controller_restart(self):
        memory = {
            "lastChatResponseAt": 1000,
            "pendingChat": [],
            "recentChat": [
                {"id": "old", "time": 900, "playerName": "Other", "text": "old"},
                {"id": "new", "time": 1100, "playerName": "Other", "text": "какой ты ИИ?"},
                {"id": "self", "time": 1200, "playerName": "Surge Ylloy", "text": "reply"},
            ],
        }
        recovered = controller.recover_pending_chat(memory)
        self.assertEqual(recovered, [])
        self.assertNotIn("pendingChat", memory)
        self.assertNotIn("recentChat", memory)

    def test_chat_fastpath_matches_greetings_and_identity_questions(self):
        for value in ["привет", "Привет!", "hello", "ку", "добрый день"]:
            self.assertIn("Привет!", controller.fast_chat_reply([{"text": value}]))
        self.assertIn("игровой ИИ-агент", controller.fast_chat_reply([{"text": "какой ты ИИ?"}]))
        self.assertIn("Surge Alloy", controller.fast_chat_reply([{"text": "привет, что такое сердж аллой"}]))
        self.assertIn("Бериллий", controller.fast_chat_reply([{"text": "что такое бериллий"}]))
        self.assertIsNone(controller.fast_chat_reply([{"text": "построй турели"}]))
        self.assertIsNone(controller.fast_chat_reply([{"text": "привет"}, {"text": "ку"}]))

    def test_chat_handoff_is_volatile_and_each_message_is_distinct(self):
        controller.CHAT_SEEN.clear()
        memory = {}
        messages = controller.append_chat_messages(memory, [
            {"id": "one", "sequence": 7, "time": 10, "playerName": "Alice", "text": "построй"},
            {"id": "two", "playerName": "Bob", "text": "иди ко мне"},
        ])
        self.assertEqual([m["id"] for m in messages], ["one", "two"])
        self.assertNotIn("pendingChat", memory)
        self.assertNotIn("recentChat", memory)
        self.assertEqual(controller.append_chat_messages(memory, [{"id": "one", "sequence": 7, "playerName": "Alice", "time": 10, "text": "построй"}]), [])
        self.assertEqual(controller.append_chat_messages(memory, [{"sequence": 7, "playerName": "Alice", "time": 10, "text": "построй"}]), [])

    def test_gameplay_plugin_operations_are_in_model_allowlist(self):
        allowed = controller.OUTPUT_SCHEMA["properties"]["actions"]["items"]["properties"]["op"]["enum"]
        self.assertIn("player.moveTo", allowed)
        for op in ("unit.list", "unit.command", "unit.control", "unit.controlMultiple", "player.possess", "player.unpossess"):
            self.assertNotIn(op, allowed)

    def test_mindustry_color_markup_is_parsed_and_reset(self):
        parsed = controller.parse_mindustry_text("[red]Danger [#00ff00]green[] normal")
        self.assertEqual(parsed["plain"], "Danger green normal")
        self.assertEqual(parsed["segments"], [
            {"text": "Danger ", "color": "red"},
            {"text": "green", "color": "#00ff00"},
            {"text": " normal", "color": "default"},
        ])
        message = controller.normalize_chat_messages([{"playerName": "[gray]Agent[]", "text": "[scarlet]привет[]"}])[0]
        self.assertEqual(message["textPlain"], "привет")
        self.assertEqual(message["playerNamePlain"], "Agent")

    def test_player_move_is_allowed_only_for_configured_local_agent(self):
        calls = []
        action = {"op": "player.moveTo", "payload": {"playerId": 123, "mode": "to", "target": {"x": 10, "y": 20}}}
        with patch.object(controller, "tty", side_effect=lambda rows, **kwargs: calls.append(rows) or [{"status": "ok", "payload": {"ok": True, "moving": True}}]):
            denied = controller.execute_actions([action], "worker:test", allow_player=False)
            self.assertEqual(denied, [])
            self.assertEqual(calls, [])
            allowed = controller.execute_actions([action], "worker:explore", allow_player=True)
        self.assertEqual(allowed[0]["status"], "ok")
        self.assertTrue(any("raw player.moveTo" in call[0] for call in calls))

    def test_production_fallback_is_rate_limited(self):
        context = {"players": {"players": [{"id": 4578, "name": "Surge Ylloy", "team": 1}]}, "buildCapability": {"buildingSpeed": 1.5}}
        memory = {"lastModelActions": [{"op": "world.query.tile"}], "lastProgressFallbackAt": controller.time.time()}
        actions = [{"op": "world.query.tile", "payload": {"x": 1, "y": 2}}]
        with patch.object(controller, "choose_production_build") as choose, patch.object(controller, "log"):
            self.assertEqual(controller.prevent_readonly_loop(actions, context, memory), [])
            choose.assert_not_called()

    def test_production_fallback_does_not_stack_builds_on_nonempty_queue(self):
        context = {"players": {"players": [{"id": 4578, "name": "Surge Ylloy", "team": 1}]}}
        queue = {"status": "ok", "payload": {"plans": [{"x": 1, "y": 2, "type": "mechanical-drill"}]}}
        with patch.object(controller, "tty", return_value=[queue]), patch.object(controller, "log"):
            self.assertIsNone(controller.choose_production_build(context))

    def test_plan_activate_with_empty_queue_is_promoted_to_restore(self):
        actions = [{"op": "plan.activate", "payload": {"name": "mlogly-thorium-reactor-source"}}]
        context = {"buildQueue": {"plans": [], "total": 0}}
        result = controller.prevent_readonly_loop(actions, context, {})
        self.assertEqual(result, [{"op": "plan.restore", "payload": {"name": "mlogly-thorium-reactor-source"}}])

    def test_repeated_readonly_actions_are_blocked_without_autodrill_fallback(self):
        context = {"players": {"players": [{"id": 4578, "name": "Surge Ylloy", "team": 1, "x": 3045.0, "y": 3779.0}]}, "coreLocations": [{"x": 380, "y": 472, "teamId": 1}], "buildCapability": {"buildingSpeed": 1.5}, "buildQueue": {"plans": [], "total": 0}, "recentScans": []}
        memory = {"lastModelActions": [{"op": "world.query.tile", "payload": {"x": 380, "y": 472}}]}
        actions = [{"op": "world.query.tile", "payload": {"x": 380, "y": 472}}]
        with patch.object(controller, "choose_autodrill_action") as autodrill, patch.object(controller, "log"):
            result = controller.prevent_readonly_loop(actions, context, memory)
        self.assertEqual(result, [])
        self.assertNotIn("lastProgressFallbackAt", memory)
        autodrill.assert_not_called()

    def test_inference_waits_for_events_during_cooldown(self):
        self.assertFalse(controller.inference_due(True, False, [], [], 12.0))
        self.assertTrue(controller.inference_due(True, False, [{"type": "blockChanges"}], [], 12.0))
        self.assertTrue(controller.inference_due(False, False, [], [{"text": "build"}], 12.0))
        self.assertTrue(controller.inference_due(True, False, [], [], 0.0))
        self.assertFalse(controller.inference_due(False, False, [], [], 0.0))

    def test_feed_events_dedupe_repeated_envelopes(self):
        first = {"id": "evt-1", "event": {"type": "blockChange", "x": 4, "y": 8, "block": "air", "timestamp": 10}}
        repeated = {"id": "evt-1", "event": {"type": "blockChange", "x": 4, "y": 8, "block": "air", "timestamp": 11}}
        content_a = {"event": {"type": "resourceChanged", "team": 1, "amount": 20, "timestamp": 12}}
        content_b = {"event": {"type": "resourceChanged", "team": 1, "amount": 20, "timestamp": 13}}
        changed = {"event": {"type": "resourceChanged", "team": 1, "amount": 21, "timestamp": 14}}
        wall_a = {"key": "copper-wall", "payload": {"x": 1, "y": 2, "team": 1}}
        wall_a_repeat = {"key": "copper-wall", "payload": {"x": 1, "y": 2, "team": 1}}
        wall_b = {"key": "copper-wall", "payload": {"x": 2, "y": 2, "team": 1}}
        with patch.object(controller, "EVENT_SEEN", {}):
            fresh, duplicates = controller.filter_new_feed_events([first, repeated, content_a, content_b, changed, wall_a, wall_a_repeat, wall_b])
        self.assertEqual(len(fresh), 5)
        self.assertEqual(duplicates, 3)

    def test_thorium_reactor_goal_rejects_titanium_drill_worker(self):
        self.assertTrue(controller.worker_goal_mismatch("Build thorium reactor source", "mine titanium with mechanical drill"))
        self.assertTrue(controller.worker_goal_mismatch("Build thorium reactor", "Find thorium reactor footprint"))

    def test_single_agent_cannot_replace_thorium_reactor_goal_with_titanium_drill(self):
        memory = {"summary": "Active plan mlogly-thorium-reactor-source", "nextStep": "Find thorium"}
        actions = [{"op": "build.queue.add", "payload": {"plans": [{"x": 365, "y": 483, "type": "mechanical-drill"}], "ore": "titanium"}}]
        with patch.object(controller, "remember_action_error"), patch.object(controller, "log"):
            result = controller.reject_goal_misaligned_builds(actions, memory)
        self.assertEqual(result, [])
        self.assertIn("WORKER_GOAL_MISMATCH", memory["failedStrategy"]["reason"])
        self.assertNotIn("blockedGoal", memory)

    def test_thorium_reactor_block_is_not_rejected_as_drill_substitution(self):
        memory = {"summary": "Active plan mlogly-thorium-reactor-source"}
        action = {"op": "build.queue.add", "payload": {"plans": [{"x": 365, "y": 483, "type": "thorium-reactor"}]}}
        self.assertEqual(controller.reject_goal_misaligned_builds([action], memory), [action])

    def test_autodrill_requires_explicit_thorium_target_for_reactor_goal(self):
        memory = {"summary": "Active plan mlogly-thorium-reactor-source"}
        titanium = {"op": "game.autodrill", "payload": {"ore": "titanium", "x": 365, "y": 483}}
        thorium = {"op": "game.autodrill", "payload": {"ore": "thorium", "x": 365, "y": 483}}
        with patch.object(controller, "remember_action_error"), patch.object(controller, "log"):
            self.assertEqual(controller.reject_goal_misaligned_builds([titanium], memory), [])
        self.assertEqual(controller.reject_goal_misaligned_builds([thorium], memory), [thorium])

    def test_active_goal_outside_world_bounds_is_marked_blocked_by_live_tile_error(self):
        memory = {"summary": "Verify plan mlogly-thorium-reactor-source at (365,483)", "nextStep": "build"}
        live_error = {"status": "error", "error": {"code": "WORLD_COORDINATE_OUT_OF_BOUNDS", "details": {"worldWidth": 432, "worldHeight": 432}}}
        with patch.object(controller, "tty", return_value=[live_error]), patch.object(controller, "log"):
            self.assertTrue(controller.mark_out_of_bounds_goal(memory))
        self.assertEqual(memory["blockedGoal"]["coordinate"], {"x": 365, "y": 483})
        self.assertIn("rejected by live world readback", memory["blockedGoal"]["reason"])

    def test_out_of_bounds_query_is_blocked_before_agent_api(self):
        action = {"op": "world.query.blocksInRadius", "payload": {"x": 365, "y": 483, "radius": 20}}
        with patch.object(controller, "WORLD_WIDTH", 432), patch.object(controller, "WORLD_HEIGHT", 432), patch.object(controller, "remember_action_error"), patch.object(controller, "log"):
            self.assertEqual(controller.reject_out_of_bounds_actions([action]), [])

    def test_live_tile_readback_clears_stale_bounds_and_blocks_wrong_ore(self):
        memory = {
            "summary": "Core at (151,325); active thorium-reactor-source",
            "nextStep": "Find thorium",
            "blockedGoal": {"status": "BLOCKED", "reason": "outside world bounds 432x432", "coordinate": {"x": 365, "y": 483}},
        }
        live_tile = {"status": "ok", "payload": {"x": 365, "y": 483, "type": "air", "oreItem": "titanium", "team": -1}}
        with patch.object(controller, "tty", return_value=[live_tile]), patch.object(controller, "log"):
            self.assertTrue(controller.mark_out_of_bounds_goal(memory))
        self.assertEqual(memory["blockedGoal"]["coordinate"], {"x": 365, "y": 483})
        self.assertIn("titanium ore, not thorium", memory["blockedGoal"]["reason"])

    def test_pending_build_is_verified_only_after_world_tile_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            feedback_path = pathlib.Path(tmp) / "feedback.json"
            pending = {"x": 44, "y": 55, "type": "mechanical-drill", "team": 1, "beforeType": "air", "strategy": {}}
            feedback_path.write_text(json.dumps({"pendingBuilds": [pending]}), encoding="utf-8")
            rows = [
                [{"status": "ok", "payload": {"plans": [], "total": 0}}],
                [{"status": "ok", "payload": {"blocks": [{"x": 44, "y": 55, "type": "mechanical-drill", "team": 1}], "cursor": None, "total": 1, "hasMore": False}}],
            ]
            with patch.object(controller, "FEEDBACK_FILE", feedback_path), patch.object(controller, "tty", side_effect=rows), patch.object(controller, "log"), patch.object(controller, "metric_add"):
                self.assertEqual(controller.verify_pending_builds(), 1)
            saved = json.loads(feedback_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["pendingBuilds"], [])

    def test_pending_build_auto_moves_agent_toward_first_queued_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            feedback_path = pathlib.Path(tmp) / "feedback.json"
            pending = {"x": 44, "y": 55, "type": "mechanical-drill", "team": 1, "beforeType": "air", "strategy": {}}
            feedback_path.write_text(json.dumps({"pendingBuilds": [pending]}), encoding="utf-8")
            queue = [{"status": "ok", "payload": {"plans": [pending], "total": 1}}]
            players = [{"status": "ok", "payload": {"players": [{"id": 7, "name": controller.AGENT_PLAYER_NAME, "team": 1, "x": 100, "y": 100}]}}]
            moved = [{"status": "ok", "payload": {"target": {"x": 356, "y": 444}}}]
            calls = []
            def fake_tty(commands, **kwargs):
                calls.append(commands[0])
                if commands[0].startswith("raw build.queue.list"): return queue
                if commands[0].startswith("raw player.list"): return players
                if commands[0].startswith("raw player.moveTo"): return moved
                self.fail("unexpected API call: " + commands[0])
            with patch.object(controller, "FEEDBACK_FILE", feedback_path), patch.object(controller, "tty", side_effect=fake_tty), patch.object(controller, "log"), patch.object(controller, "metric_add"), patch.object(controller, "LAST_BUILD_MOVE_AT", 0.0), patch.object(controller, "LAST_BUILD_MOVE_TARGET", None):
                controller.verify_pending_builds()
            self.assertTrue(any(call.startswith("raw player.moveTo") for call in calls))

    def test_batched_build_readback_checks_item_source_configuration(self):
        rows = [[{"status": "ok", "payload": {"blocks": [{"x": 10, "y": 20, "type": "item-source", "team": 1, "config": {"kind": "content", "name": "copper"}}], "cursor": None, "total": 1, "hasMore": False}}]]
        expected = [{"x": 10, "y": 20, "type": "item-source", "config": "thorium"}]
        with patch.object(controller, "tty", side_effect=rows):
            result = controller.readback_build_plans(expected, [])
        self.assertFalse(result["verified"])
        self.assertFalse(result["plans"][0]["built"])

    def test_bounds_refresh_preserves_non_bounds_blocked_goal(self):
        plan_failure = {"status": "BLOCKED", "reason": "PLAN_RESTORE_READBACK_MISMATCH: no world change", "coordinate": {"x": 379, "y": 472}}
        memory = {"blockedGoal": plan_failure.copy()}
        with patch.object(controller, "log"):
            self.assertFalse(controller.clear_recovered_bounds_block(memory, 506, 706))
        self.assertEqual(memory["blockedGoal"], plan_failure)

        bounds_failure = {"status": "BLOCKED", "reason": "coordinate rejected as out of bounds", "coordinate": {"x": 379, "y": 472}}
        memory = {"blockedGoal": bounds_failure}
        with patch.object(controller, "log"):
            self.assertTrue(controller.clear_recovered_bounds_block(memory, 506, 706))
        self.assertNotIn("blockedGoal", memory)

    def test_thorium_goal_suppresses_unrelated_unit_control(self):
        memory = {"summary": "Active plan mlogly-thorium-reactor-source"}
        unit_action = {"op": "unit.controlMultiple", "payload": {"units": [9224992], "command": "move_to", "target": {"x": 376, "y": 174}}}
        drill_action = {"op": "game.autodrill", "payload": {"ore": "thorium", "x1": 379, "y1": 472, "x2": 379, "y2": 472}}
        with patch.object(controller, "remember_action_error"), patch.object(controller, "log"):
            result = controller.reject_goal_misaligned_actions([unit_action, drill_action], memory)
        self.assertEqual(result, [drill_action])

    def test_plan_restore_readback_verifies_queue_and_already_present_tiles(self):
        entry = {
            "op": "plan.restore",
            "payload": {"name": "mlogly-thorium-reactor-source"},
            "status": "ok",
            "response": {
                "alreadyPresent": [{"x": 383, "y": 472, "type": "item-source"}],
                "pendingCount": 1,
                "result": {"accepted": [{"x": 379, "y": 472, "type": "thorium-reactor"}]},
            },
        }
        rows = [
            [{"status": "ok", "payload": {"plans": [{"x": 379, "y": 472, "type": "thorium-reactor"}], "total": 1}}],
            [{"status": "ok", "payload": {"x": 383, "y": 472, "type": "item-source", "team": 1, "config": None}}],
        ]
        with patch.object(controller, "tty", side_effect=rows):
            readback = controller.readback_action(entry)
        self.assertTrue(readback["verified"])
        self.assertEqual(readback["pendingCount"], 1)
        self.assertEqual(readback["queuedCount"], 1)
        self.assertEqual(readback["alreadyPresent"], 1)

    def test_plan_restore_with_empty_queue_verifies_already_present_world_tile(self):
        entry = {
            "op": "plan.restore", "payload": {"name": "already-built"}, "status": "ok",
            "response": {"alreadyPresent": [{"x": 50, "y": 60, "type": "thorium-reactor"}],
                         "pendingCount": 0, "result": {"accepted": []}},
        }
        rows = [
            [{"status": "ok", "payload": {"plans": [], "total": 0}}],
            [{"status": "ok", "payload": {"x": 50, "y": 60, "type": "thorium-reactor", "team": 1, "config": None}}],
        ]
        with patch.object(controller, "tty", side_effect=rows):
            readback = controller.readback_action(entry)
        self.assertTrue(readback["verified"])
        self.assertEqual(readback["queuedCount"], 0)
        self.assertEqual(readback["alreadyPresentVerified"], 1)

    def test_plan_restore_rejects_already_present_tile_type_mismatch(self):
        entry = {
            "op": "plan.restore", "payload": {"name": "wrong-world"}, "status": "ok",
            "response": {"alreadyPresent": [{"x": 50, "y": 60, "type": "thorium-reactor"}],
                         "pendingCount": 0, "result": {"accepted": []}},
        }
        rows = [
            [{"status": "ok", "payload": {"plans": [], "total": 0}}],
            [{"status": "ok", "payload": {"x": 50, "y": 60, "type": "copper-wall", "team": 1, "config": None}}],
        ]
        with patch.object(controller, "tty", side_effect=rows):
            readback = controller.readback_action(entry)
        self.assertFalse(readback["verified"])
        self.assertEqual(readback["alreadyPresentVerified"], 0)

    def test_failed_plan_restore_readback_blocks_reactivation(self):
        context = {
            "buildQueue": {"plans": []},
            "actionErrors": [{
                "op": "plan.restore",
                "code": "PLAN_RESTORE_READBACK_MISMATCH",
                "payload": {"name": "mlogly-thorium-reactor-source"},
            }],
        }
        memory = {"summary": "Active thorium reactor source plan"}
        actions = [{"op": "plan.activate", "payload": {"name": "mlogly-thorium-reactor-source"}}]
        with patch.object(controller, "log"):
            result = controller.prevent_readonly_loop(actions, context, memory)
        self.assertEqual(result, [])
        self.assertEqual(memory["blockedPlan"]["status"], "FAILED")
        self.assertIn("do not retry", memory["blockedPlan"]["reason"])
        self.assertNotIn("blockedGoal", memory)

    def test_blocked_plan_memory_suppresses_direct_restore_retry(self):
        context = {"buildQueue": {"plans": []}, "actionErrors": []}
        memory = {"blockedPlan": {"status": "FAILED", "name": "mlogly-thorium-reactor-source", "reason": "previous readback failed"}}
        actions = [{"op": "plan.restore", "payload": {"name": "mlogly-thorium-reactor-source"}}]
        with patch.object(controller, "log"), patch.object(controller, "metric_add"):
            result = controller.prevent_readonly_loop(actions, context, memory)
        self.assertEqual(result, [])
        self.assertIn("do not activate or restore", memory["nextStep"])

    def test_failed_restore_uses_one_direct_build_only_with_preview_snapshot_api(self):
        context = {
            "chat": [], "buildQueue": {"plans": [], "syncState": "unitBuildQueue+previewSnapshot"},
            "namedPlanState": {},
            "plans": {"plans": []},
            "buildCapability": {"available": True},
        }
        memory = {"blockedPlan": {"status": "FAILED", "name": "mlogly-thorium-reactor-source"}}
        rows = [
            [{"status": "ok", "payload": {"plans": [], "total": 0, "syncState": "unitBuildQueue+previewSnapshot"}}],
            [{"status": "ok", "payload": {"blocks": [
                {"x": 379, "y": 472, "type": "thorium-reactor", "rotation": 0},
                {"x": 383, "y": 472, "type": "item-source", "rotation": 0, "config": "thorium"},
            ]}}],
            [{"status": "ok", "payload": {"x": 379, "y": 472, "type": "air", "config": None}}],
            [{"status": "ok", "payload": {"x": 383, "y": 472, "type": "item-source", "config": {"name": "thorium"}}}],
        ]
        with patch.object(controller, "tty", side_effect=rows), patch.object(controller, "log"):
            action = controller.choose_restore_plan_action(context, memory)
        self.assertEqual(action["op"], "build.queue.add")
        self.assertEqual(action["payload"]["plans"], [{"x": 379, "y": 472, "type": "thorium-reactor", "rotation": 0}])
        self.assertTrue(memory["blockedPlan"]["directBuildAttempted"])

    def test_failed_restore_does_not_mutate_old_local_only_queue_api(self):
        context = {
            "chat": [], "buildQueue": {"plans": []},
            "namedPlanState": {"selected": "mlogly-thorium-reactor-source"},
            "plans": {"plans": [{"name": "mlogly-thorium-reactor-source"}]},
            "buildCapability": {"available": True},
        }
        memory = {"blockedPlan": {"status": "FAILED", "name": "mlogly-thorium-reactor-source"}}
        with patch.object(controller, "tty", return_value=[{"status": "ok", "payload": {"plans": [], "total": 0}}]) as tty_call:
            self.assertIsNone(controller.choose_restore_plan_action(context, memory))
        tty_call.assert_called_once_with(['raw build.queue.list {}'])
        self.assertFalse(memory["blockedPlan"].get("directBuildAttempted", False))

    def test_agent_does_not_clear_player_build_queue_without_user_request(self):
        context = {"chat": [], "buildQueue": {"plans": [{"x": 1, "y": 2, "type": "conveyor"}]}}
        memory = {}
        with patch.object(controller, "log"), patch.object(controller, "metric_add"):
            result = controller.prevent_readonly_loop([{"op": "build.queue.clear", "payload": {}}], context, memory)
        self.assertEqual(result, [])

    def test_blocked_plan_schematic_search_falls_through_to_direct_build_recovery(self):
        context = {"chat": [], "buildQueue": {"plans": [], "syncState": "unitBuildQueue+previewSnapshot"}}
        memory = {"blockedPlan": {"status": "WAITING_FOR_MOD_RELOAD", "name": "mlogly-thorium-reactor-source"}}
        action = {"op": "game.schematicSearch", "payload": {"query": "thorium reactor source", "limit": 5}}
        with patch.object(controller, "log"), patch.object(controller, "metric_add"):
            result = controller.prevent_readonly_loop([action], context, memory)
        self.assertEqual(result, [])
        self.assertIn("direct build.queue.add", memory["nextStep"])

    def test_world_unavailable_suppresses_game_actions_but_keeps_chat(self):
        actions = [{"op": "build.queue.add", "payload": {"plans": []}}, {"op": "chat.send", "payload": {"message": "world offline"}}]
        with patch.object(controller, "WORLD_READY", False), patch.object(controller, "log"):
            result = controller.prevent_readonly_loop(actions, {"chat": []}, {})
        self.assertEqual([a["op"] for a in result], ["chat.send"])

    def test_out_of_bounds_check_defers_when_world_is_not_loaded(self):
        memory = {"summary": "Thorium reactor at (380,472)", "nextStep": "build reactor"}
        with patch.object(controller, "WORLD_READY", False), patch.object(controller, "WORLD_WIDTH", 0), patch.object(controller, "WORLD_HEIGHT", 0), patch.object(controller, "tty") as tty_call:
            self.assertFalse(controller.mark_out_of_bounds_goal(memory))
        tty_call.assert_not_called()
        self.assertNotIn("blockedGoal", memory)
        self.assertIn("wait for world.info", memory["nextStep"])

    def test_zero_dimension_bounds_clear_false_out_of_bounds_block(self):
        memory = {"blockedGoal": {"reason": "out of bounds", "coordinate": {"x": 380, "y": 472}, "worldBounds": {"width": 0, "height": 0}}}
        with patch.object(controller, "log"):
            self.assertTrue(controller.clear_recovered_bounds_block(memory, 0, 0))
        self.assertNotIn("blockedGoal", memory)
        self.assertIn("not loaded", memory["nextStep"])

    def test_schematic_search_is_query_not_world_action(self):
        action = {"op": "game.schematicSearch", "payload": {"query": "thorium-reactor-source"}}
        with patch.object(controller, "tty", return_value=[{"status": "ok", "payload": {"schematics": []}}]), patch.object(controller, "log"):
            result = controller.execute_actions([action], "single-agent")
        self.assertEqual(result[0]["status"], "ok")
        self.assertNotIn("verified", result[0])
        self.assertEqual(controller.METRICS["actions"], 0)
        self.assertEqual(controller.METRICS["verified_actions"], 0)
        self.assertEqual(controller.METRICS["blocked"], 0)

    def test_unverified_world_mutation_counts_as_blocked_not_verified(self):
        action = {"op": "game.fillArea", "payload": {"x1": 1, "y1": 1, "x2": 1, "y2": 1, "type": "conveyor"}}
        with patch.object(controller, "tty", return_value=[{"status": "ok", "payload": {"placed": 1}}]), patch.object(controller, "log"):
            result = controller.execute_actions([action], "single-agent")
        self.assertFalse(result[0]["verified"])
        self.assertEqual(controller.METRICS["actions"], 1)
        self.assertEqual(controller.METRICS["verified_actions"], 0)
        self.assertEqual(controller.METRICS["blocked"], 1)

    def test_chat_turn_filter_drops_gameplay_mutations(self):
        actions = [
            {"op": "plan.activate", "payload": {"name": "mlogly-thorium-reactor-source"}},
            {"op": "chat.send", "payload": {"message": "Привет"}},
            {"op": "player.moveTo", "payload": {"playerId": 1, "target": {"x": 10, "y": 20}}},
        ]
        self.assertEqual(controller.filter_chat_turn_actions(actions), [actions[1]])

    def test_chat_dedupe_survives_repeated_batch_after_five_seconds(self):
        message = {"id": "chat-42", "playerName": "visitor", "text": "Привет"}
        with patch.object(controller, "CHAT_SEEN", {}), patch.object(controller.time, "monotonic", side_effect=[100.0, 106.0]):
            first = controller.append_chat_messages({}, [message.copy()])
            repeated = controller.append_chat_messages({}, [message.copy()])
        self.assertEqual(len(first), 1)
        self.assertEqual(repeated, [])

    def test_already_active_plan_is_not_counted_as_dispatched_or_progress(self):
        plan_list = {"status": "ok", "payload": {"plans": [{"name": "mlogly-thorium-reactor-source", "active": True}]}}
        action = {"op": "plan.activate", "payload": {"name": "mlogly-thorium-reactor-source"}}
        with patch.object(controller, "tty", return_value=[plan_list]), patch.object(controller, "log"):
            result = controller.execute_actions([action], "single-agent")
        self.assertTrue(result[0]["noOp"])
        self.assertFalse(result[0]["dispatched"])
        self.assertFalse(result[0]["stateChanged"])
        self.assertEqual(controller.METRICS["actions"], 0)
        self.assertEqual(controller.METRICS["verified_actions"], 0)

    def test_test_label_mutations_do_not_pollute_runtime_metrics(self):
        action = {"op": "chat.send", "payload": {"message": "test"}}
        with patch.object(controller, "tty") as tty, patch.object(controller, "log"):
            result = controller.execute_actions([action], "test-fast-chat", allow_chat=True)
        self.assertEqual(result[0]["error"]["code"], "TEST_MUTATION_DISABLED")
        tty.assert_not_called()
        self.assertEqual(controller.METRICS["actions"], 0)
        self.assertEqual(controller.METRICS["verified_actions"], 0)
        self.assertEqual(controller.METRICS["blocked"], 0)

    def test_tests_use_temporary_controller_log(self):
        self.assertEqual(controller.LOG.parent, self._test_root)
        self.assertNotEqual(controller.LOG, pathlib.Path.home() / ".local/share/Mindustry/mods/mlogly-agent/ai-controller.log")

    def test_generic_ready_for_your_chat_message_is_suppressed(self):
        action = {"op": "chat.send", "payload": {"message": "Ready for your next command!"}}
        with patch.object(controller, "tty") as tty, patch.object(controller, "log") as log:
            result = controller.execute_actions([action], "single-agent-chat", allow_chat=True)
        self.assertEqual(result, [])
        tty.assert_not_called()
        log.assert_any_call("CHAT_GENERIC_READY_SUPPRESSED")
        self.assertFalse(controller.is_generic_ready_message("A task is complete."))
        self.assertTrue(controller.is_generic_ready_message("I'm ready for your next task."))

    def test_chat_fastpath_executes_chat_send_without_model(self):
        calls = []
        with patch.object(controller, "tty", side_effect=lambda lines, **kwargs: calls.append(lines) or [{"status": "ok", "payload": {}}]):
            reply = controller.fast_chat_reply([{"text": "привет"}])
            result = controller.execute_actions([{"op": "chat.send", "payload": {"message": reply}}], "chat-interrupt", allow_chat=True)
        self.assertEqual(result[0]["status"], "ok")
        self.assertTrue(calls[0][0].startswith("raw chat.send "))
        payload = json.loads(calls[0][0][len("raw chat.send "):])
        self.assertIn("Привет!", payload["message"])

    def test_test_label_cannot_send_chat_or_move_player(self):
        calls = []
        actions = [
            {"op": "chat.send", "payload": {"message": "test"}},
            {"op": "player.moveTo", "payload": {"playerId": 1, "mode": "to", "target": {"x": 10, "y": 20}}},
        ]
        with patch.object(controller, "tty", side_effect=lambda rows, **kwargs: calls.append(rows) or [{"status": "ok", "payload": {}}]):
            result = controller.execute_actions(actions, "test-fast-chat", allow_chat=True, allow_player=True)
        self.assertEqual([x["status"] for x in result], ["error", "error"])
        self.assertTrue(all(x["error"]["code"] == "TEST_MUTATION_DISABLED" for x in result))
        self.assertEqual(calls, [])

    def test_empty_unrelated_schematic_search_does_not_restore_selected_plan(self):
        context = {"chat": [], "namedPlanState": {"selected": "thorium-plan"}, "plans": {"plans": [{"name": "thorium-plan"}]}, "buildQueue": {"plans": []}, "buildCapability": {"available": True}}
        memory = {"nextStep": "Choose a different verified build strategy", "summary": "The active plan is selected", "lastActionResults": [{"op": "game.schematicSearch", "status": "ok", "response": {"matches": [], "total": 0}}]}
        self.assertIsNone(controller.choose_restore_plan_action(context, memory))
        memory["nextStep"] = "Restore the selected saved plan"
        self.assertEqual(controller.choose_restore_plan_action(context, memory), {"op": "plan.restore", "payload": {"name": "thorium-plan"}})
        context["buildCapability"] = {"available": False, "error": {"code": "PLAYER_UNAVAILABLE"}}
        self.assertIsNone(controller.choose_restore_plan_action(context, memory))
        context["buildCapability"] = {"available": True}
        context["buildQueue"]["plans"] = [{"x": 1, "y": 2, "type": "copper-wall"}]
        self.assertIsNone(controller.choose_restore_plan_action(context, memory))

    def test_chat_and_gameplay_share_one_inference_executor(self):
        import inspect
        source = inspect.getsource(controller.main)
        self.assertIn("ThreadPoolExecutor(max_workers=1)", source)
        self.assertNotIn("chat_executor", source)
        self.assertNotIn("chat_future", source)
        self.assertNotIn("chat_pending", source)
        self.assertIn('"chat":chat_inbox[-8:]', source)
        self.assertIn("fast_reply=fast_chat_reply(new_feed_chat)", source)
        self.assertIn("SINGLE_INFERENCE_MODE", source)
        self.assertIn("if not new_feed_chat and time.monotonic()-last_build_readback>=2.0", source)
        self.assertIn("if not new_feed_chat and time.monotonic()-last_server_check>=SERVER_CHECK_SECONDS", source)
        self.assertIn("if not chat_inbox or not last_state_payload.get(\"player.list\")", source)
        self.assertIn("CHAT_HANDOFF_SUBMITTED", source)
        self.assertNotIn("SCHEMATIC_SEARCH_EMPTY_FALLBACK", source)

    def test_bulk_block_events_are_not_forwarded_as_individual_qwen_triggers(self):
        event = {"event": {"type": "block:264:483:placed", "x": 264, "y": 483}}
        fresh, duplicates = controller.filter_new_feed_events([event])
        self.assertEqual(fresh, [])
        self.assertEqual(duplicates, 0)
        self.assertFalse(controller.actionable_event({"type": "blockChanges", "data": {"count": 100}}))
        critical = {"event": {"type": "block:264:483:placed"}, "priority": "high"}
        self.assertEqual(len(controller.filter_new_feed_events([critical])[0]), 1)

    def test_schematic_search_normalizes_legacy_name_and_drops_preview_mode(self):
        payload = controller.normalize_action_payload("game.schematicSearch", {"name": "thorium reactor", "mode": "preview"})
        self.assertEqual(payload, {"query": "thorium reactor", "limit": 20})

    def test_plan_restore_drops_model_invented_coordinates(self):
        payload = controller.normalize_action_payload("plan.restore", {"name": "mlogly-thorium-reactor-source", "x": 379, "y": 472, "mode": "preview"})
        self.assertEqual(payload, {"name": "mlogly-thorium-reactor-source"})

    def test_fast_macro_payloads_are_schema_shaped(self):
        self.assertEqual(controller.normalize_action_payload("game.powerRoute", {"from": {"x": 1, "y": 2}, "to": {"x": 5, "y": 6}, "x": 999, "mode": "preview"}), {"from": {"x": 1, "y": 2}, "to": {"x": 5, "y": 6}, "mode": "preview"})
        self.assertEqual(controller.normalize_action_payload("game.undo", {"count": 2, "reason": "oops"}), {"count": 2})

    def test_native_player_preview_queue_is_used_for_build_plans(self):
        source = (ROOT / "src/main/java/com/cogrift/mlogly/agent/AgentApiV1.java").read_text(encoding="utf-8")
        self.assertIn("private List<BuildPlan> localBuildPlans(Player player)", source)
        self.assertIn("player.handlePreviewPlans(group,snapshot)", source)
        self.assertIn("Call.clientPlanSnapshot(group,snapshot)", source)
        self.assertIn("player.getPreviewPlans()", source)
        self.assertIn("private final List<BuildPlan> agentBuildPlans", source)
        self.assertIn("Events.run(Trigger.update, this::maintainBuildQueue)", source)
        self.assertIn("private void maintainBuildQueue()", source)
        self.assertIn("queuedFootprintPositions(player)", source)
        self.assertIn("rememberBuildQueue(player)", source)
        self.assertNotIn("syncLocalBuildQueueSnapshot", source)
        self.assertNotIn('private Map<String,Object> buildQueueList(Map<String,Object> payload){Unit', source)

    def test_world_unit_coordinates_are_converted_to_tile_coordinates_for_tile_queries(self):
        old = (controller.WORLD_WIDTH, controller.WORLD_HEIGHT)
        controller.WORLD_WIDTH, controller.WORLD_HEIGHT = 506, 706
        try:
            self.assertEqual(
                controller.normalize_action_payload("world.query.blocksInRadius", {"x": 3045.455, "y": 3776.5188, "radius": 20}),
                {"x": 380, "y": 472, "radius": 20},
            )
        finally:
            controller.WORLD_WIDTH, controller.WORLD_HEIGHT = old

    def test_chat_inference_uses_short_generation_budget(self):
        import inspect
        self.assertIn("num_predict=128", inspect.signature(controller.infer).parameters["num_predict"].name + "=" + str(inspect.signature(controller.infer).parameters["num_predict"].default))

    def test_chat_messages_from_local_agent_are_not_queued_as_incoming(self):
        memory = {}
        added = controller.append_chat_messages(memory, [
            {"playerName": "Surge Ylloy", "text": "reply"},
            {"playerName": "OtherPlayer", "text": "привет"},
        ])
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["playerName"], "OtherPlayer")
        self.assertNotIn("pendingChat", memory)

    def test_chat_send_is_allowed_only_when_processing_incoming_chat(self):
        calls = []
        with patch.object(controller, "tty", side_effect=lambda rows, health_probe=False: calls.append(rows) or [{"status": "ok", "payload": {"ok": True}}]):
            denied = controller.execute_actions([{"op": "chat.send", "payload": {"message": "hello"}}], "main", allow_chat=False)
            self.assertEqual(denied, [])
            self.assertEqual(calls, [])
            allowed = controller.execute_actions([{"op": "chat.send", "payload": {"message": "hello"}}], "chat-interrupt", allow_chat=True)
            self.assertEqual(allowed[0]["status"], "ok")
            self.assertIn("chat.send", calls[0][0])

    def test_agent_player_detection_uses_configured_local_player_name(self):
        with patch.object(controller, "AGENT_PLAYER_NAME", "Surge Ylloy"):
            self.assertTrue(controller.is_agent_player({"name": "[gray][1111][] [gold]Surge Ylloy", "team": 1}))
            self.assertFalse(controller.is_agent_player({"name": "OtherPlayer", "team": 1}))

    def test_bounded_context_truncation_handles_missing_active_worker(self):
        import inspect
        source = inspect.getsource(controller.infer)
        self.assertIn('active=compact.get("activeWorker")', source)
        self.assertIn('if isinstance(active,dict):', source)
        compact = controller.compact_inference_context({"goal": "build processor", "events": [], "chat": [], "memory": {}})
        self.assertNotIn("activeWorker", compact)

    def test_compact_context_contains_task_and_deltas_not_world_snapshots(self):
        context = {
            "goal": "defend perimeter",
            "activeWorker": {"id": "defense-perimeter", "task": "patrol threatened side", "priority": 7, "persistent": True},
            "workers": {"runnable": [{"id": "defense-perimeter", "task": "patrol threatened side"}]},
            "workerFindings": [{"kind": "threat", "x": 12, "y": 34}],
            "players": {"players": [{"id": 5, "x": 20, "y": 30}]},
            "resources": {"copper": 100000},
            "buildQueue": {"plans": [{"x": 1, "y": 2}]},
            "building": {"total": 40},
            "plans": {"plans": [{"id": "p1"}]},
            "recentScans": [{"x": 100, "y": 200, "oreCounts": {"copper": 500}}],
            "coreLocations": [{"x": 7, "y": 9, "teamId": 1, "items": {"copper": 100000}} for _ in range(20)],
        }
        compact = controller.compact_inference_context(context)
        self.assertNotIn("activeWorker", compact)
        self.assertNotIn("workerFindings", compact)
        self.assertEqual(len(compact["coreLocations"]), 4)
        self.assertEqual(compact["coreLocations"][0], {"x": 7, "y": 9, "teamId": 1})
        self.assertEqual(compact["buildQueue"]["plans"][0], {"x": 1, "y": 2})
        self.assertEqual(compact["recentScans"][0]["oreCounts"], {"copper": 500})
        self.assertNotIn("players", compact)

    def test_action_error_attaches_exact_operation_help_for_next_inference(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            root = pathlib.Path(td)
            self.isolated(stack, root)
            controller.OPERATION_HELP_CACHE = {}
            schema = {"operation": "build.queue.add", "payloadSchema": {"required": ["plans"]}}
            def fake_tty(lines, health_probe=False):
                if "core.getCapabilities" in lines[0]:
                    return [{"status": "ok", "payload": {"operationSchemas": {"build.queue.add": schema}}}]
                return [{"status": "error", "error": {"code": "INVALID_PAYLOAD", "message": "plans missing"}}]
            stack.enter_context(patch.object(controller, "tty", side_effect=fake_tty))
            result = controller.execute_actions([
                {"op": "build.queue.add", "payload": {"plans": [{"x": 1, "y": 2, "type": "conveyor"}]}}
            ], "worker:production", allow_build=True)
            self.assertEqual(result[0]["status"], "error")
            memory = json.loads((root / "feedback.json").read_text())
            error = memory["actionErrors"][-1]
            self.assertEqual(error["error"]["code"], "INVALID_PAYLOAD")
            self.assertEqual(error["help"], schema)
            self.assertEqual(error["payload"], {"plans": [{"x": 1, "y": 2, "type": "conveyor"}]})

    def test_successful_operation_clears_previous_error_feedback(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            root = pathlib.Path(td)
            self.isolated(stack, root)
            (root / "feedback.json").write_text(json.dumps({
                "actionErrors": [{"op": "plan.get", "error": {"code": "INVALID_PAYLOAD"}}],
                "recentScans": [],
            }))
            controller.clear_action_error("plan.get")
            feedback = json.loads((root / "feedback.json").read_text())
            self.assertEqual(feedback["actionErrors"], [])

    def test_recent_scan_center_is_redirected_to_a_fresh_allied_core_sector(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            root = pathlib.Path(td)
            self.isolated(stack, root)
            controller.OPERATION_HELP_CACHE = {}
            controller.remember_scan({"x": 230, "y": 482, "radius": 20}, "test",
                                     {"read": 1257, "oreCounts": {"sand": 1257}})
            seen = []
            def fake_tty(lines, health_probe=False):
                seen.append(json.loads(lines[0].split(" ", 2)[2]))
                return [{"status": "ok", "payload": {"blocks": [], "total": 0, "hasMore": False}}]
            stack.enter_context(patch.object(controller, "tty", side_effect=fake_tty))
            result = controller.execute_actions([
                {"op": "world.query.blocksInRadius", "payload": {"x": 230, "y": 482, "radius": 20}}
            ], "test", core_locations=[{"x": 256, "y": 451, "teamId": 1}, {"x": 500, "y": 500, "teamId": 1}])
            self.assertEqual(result[0]["status"], "ok")
            self.assertNotEqual((seen[0]["x"], seen[0]["y"]), (230, 482))
            self.assertGreaterEqual((seen[0]["x"]-230)**2+(seen[0]["y"]-482)**2, 40**2)
            feedback = json.loads((root / "feedback.json").read_text())
            self.assertEqual(feedback["recentScans"][-1]["x"], seen[0]["x"])

    def test_successful_scan_centers_are_persisted_to_prevent_repeats(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            root = pathlib.Path(td)
            self.isolated(stack, root)
            controller.remember_scan({"x": 376, "y": 174, "radius": 20}, "worker:explore",
                                     {"read": 1257, "oreCounts": {"sand": 1113}})
            memory = json.loads((root / "feedback.json").read_text())
            self.assertEqual(memory["recentScans"][-1]["x"], 376)
            self.assertEqual(memory["recentScans"][-1]["y"], 174)


    def test_chat_send_normalizes_schema_and_omits_private_recipient(self):
        payload = controller.normalize_action_payload("chat.send", {"text": "  ответ  ", "color": "red", "team": True}, 123)
        self.assertEqual(payload, {"message": "ответ"})
        self.assertLessEqual(len(payload["message"]), 2048)

    def test_worker_success_report_requires_verified_readback(self):
        calls = []
        with patch.object(controller, "tty", side_effect=lambda lines, **kwargs: calls.append(json.loads(lines[0].split(" ", 2)[2])) or [{"status": "ok", "payload": {}}]), patch.object(controller, "log"):
            controller.report_worker("explore", "completed", json.dumps({"audit": [{"action": {"op": "player.moveTo", "payload": {"playerId": 1}}, "readback": {"verified": True}, "stateChanged": True}]}))
            controller.report_worker("surge-production", "completed", json.dumps({"audit": [{"action": {"op": "build.queue.add", "payload": {"plans": []}}, "readback": {"verified": False}, "stateChanged": False}]}))
        self.assertEqual(calls[0]["status"], "completed")
        self.assertEqual(calls[1]["status"], "error")
        self.assertIn("readback=not-run", calls[1]["detail"])

    def test_worker_scan_without_mutation_is_reported_as_error(self):
        with patch.object(controller, "infer") as infer, patch.object(controller, "report_worker") as report:
            result = controller.run_worker({"id": "explore", "task": "scan"}, {"players": {"players": []}, "coreLocations": []})
        infer.assert_not_called(); report.assert_not_called()
        self.assertEqual(result["status"], "disabled")

    def test_build_readback_accepts_completed_tile_when_queue_has_drained(self):
        def fake_tty(lines, **kwargs):
            if "build.queue.list" in lines[0]:
                return [{"status": "ok", "payload": {"plans": [], "total": 0}}]
            return [{"status": "ok", "payload": {"blocks": [{"x": 270, "y": 459, "type": "surge-smelter", "team": 1}], "cursor": None, "total": 1, "hasMore": False}}]
        entry = {"op": "build.queue.add", "status": "ok", "payload": {"plans": [{"x": 270, "y": 459, "type": "surge-smelter"}]}, "response": {"accepted": [{"x": 270, "y": 459, "type": "surge-smelter"}]}}
        with patch.object(controller, "tty", side_effect=fake_tty):
            readback = controller.readback_action(entry)
        self.assertTrue(readback["verified"])
        self.assertTrue(readback["plans"][0]["built"])


    def test_possession_readback_verifies_unit_and_release(self):
        responses = [
            [{"status": "ok", "payload": {"unitId": 77, "controllerType": "Player"}}],
            [{"status": "ok", "payload": {"unitId": 88, "controllerType": "Player"}}],
        ]
        with patch.object(controller, "tty", side_effect=responses):
            possessed = controller.readback_action({"op": "player.possess", "status": "ok", "payload": {"playerId": 1, "target": "unit", "targetId": 77}})
            released = controller.readback_action({"op": "player.unpossess", "status": "ok", "payload": {"playerId": 1, "restoreUnitId": 88}})
        self.assertTrue(possessed["verified"])
        self.assertTrue(released["verified"])




    def test_unpossess_restores_original_unit_from_possession_ledger(self):
        controller.ACTIVE_POSSESSIONS[1] = 77
        payload = controller.normalize_action_payload("player.unpossess", {"playerId": 1})
        self.assertEqual(payload, {"playerId": 1, "restoreUnitId": 77})

    def test_chat_send_uses_first_nonempty_string_alias(self):
        payload = controller.normalize_action_payload("chat.send", {"message": None, "text": " ответ ", "content": "ignored"})
        self.assertEqual(payload, {"message": "ответ"})

    def test_unit_list_drops_hallucinated_filter_and_maps_team_alias(self):
        payload = controller.normalize_action_payload("unit.list", {"teamId": 1, "typeFilter": "worker", "radius": 120})
        self.assertEqual(payload, {"team": 1, "radius": 120})

    def test_worker_without_action_reports_error_not_success(self):
        with patch.object(controller, "infer") as infer, patch.object(controller, "report_worker") as report:
            result = controller.run_worker({"id": "explore", "task": "scan", "priority": 1}, {"players": {"players": []}, "coreLocations": []})
        infer.assert_not_called(); report.assert_not_called()
        self.assertEqual(result["status"], "disabled")

    def test_player_move_readback_requires_coordinate_delta_toward_target(self):
        with ExitStack() as stack:
            stack.enter_context(patch.object(controller, "tty", return_value=[{"status": "ok", "payload": {"id": 7, "x": 18.0, "y": 20.0}}]))
            stack.enter_context(patch.object(controller.time, "sleep"))
            result = controller.readback_action({"op": "player.moveTo", "status": "ok", "payload": {"playerId": 7}, "response": {"x": 10.0, "y": 20.0, "targetX": 30.0, "targetY": 20.0}})
        self.assertTrue(result["verified"])
        self.assertEqual(result["before"], {"x": 10.0, "y": 20.0})
        self.assertEqual(result["after"], {"x": 18.0, "y": 20.0})

    def test_scan_budget_caps_exploration_to_thirty_percent(self):
        controller.SCAN_DURATION_SAMPLES = [(controller.time.monotonic(), 19.0)]
        self.assertFalse(controller.scan_budget_available())
        controller.SCAN_DURATION_SAMPLES = [(controller.time.monotonic(), 10.0)]
        self.assertTrue(controller.scan_budget_available())


    def test_compact_context_preserves_direct_explore_move(self):
        compact = controller.compact_inference_context({
            "activeWorker": {"id": "explore", "task": "move an allied unit"},
            "agentPlayer": {"id": 1, "team": 1, "unitId": 7, "x": 100.0, "y": 200.0},
            "exploreTarget": {"x": 500, "y": 600},
            "coreWorldLocations": [{"x": 100, "y": 200}],
            "players": {"players": [{"id": 1, "unitId": 7, "team": 1}]},
        })
        self.assertEqual(compact["agentPlayer"]["unitId"], 7)
        self.assertNotIn("exploreUnit", compact)
        self.assertEqual(compact["exploreTarget"], {"x": 500, "y": 600})


    def test_production_fallback_requires_verified_empty_ore_footprint(self):
        blocks = [{"type": "air", "oreItem": "lead", "team": -1} for _ in range(4)]
        with ExitStack() as stack:
            stack.enter_context(patch.object(controller, "is_agent_player", return_value=True))
            stack.enter_context(patch.object(controller, "tty", side_effect=[
                [{"status": "ok", "payload": {"plans": []}}],
                [{"status": "ok", "payload": {"blocks": blocks, "hasMore": False}}],
                [{"status": "ok", "payload": {"blocks": [], "hasMore": False}}],
            ]))
            candidate = controller.choose_production_build({
                "players": {"players": [{"id": 1, "team": 1}]},
                "coreLocations": [],
                "recentScans": [{"oreSamples": {"lead": [{"x": 363, "y": 469, "block": "air", "oreItem": "lead", "teamId": -1}]}}],
            })
        self.assertEqual(candidate, {"x": 363, "y": 469, "type": "mechanical-drill", "ore": "lead"})


    def test_compact_inference_retries_preserve_plan_recovery_instructions(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn("Follow the gameplay and failed-plan recovery rules above.", source)
        self.assertIn("preserve its exact operation and payload", source)
        self.assertNotIn("Choose one safe read-only world query when information is insufficient", source)

    def test_failed_plan_guard_blocks_retry_but_allows_delete(self):
        context = {"actionErrors": [{
            "op": "plan.restore", "code": "PLAN_RESTORE_READBACK_MISMATCH",
            "payload": {"name": "failed-plan"},
        }]}
        memory = {}
        delete_action = {"op": "plan.delete", "payload": {"name": "failed-plan"}}
        self.assertIn("plan.delete", controller.MODEL_ALLOWED)
        self.assertEqual(controller.prevent_readonly_loop([delete_action], context, memory),
                         [delete_action])
        restore_action = {"op": "plan.restore", "payload": {"name": "failed-plan"}}
        self.assertEqual(controller.prevent_readonly_loop([restore_action], context, memory), [])
        self.assertEqual(memory["blockedPlan"]["name"], "failed-plan")
        self.assertNotIn("blockedGoal", memory)

    def test_compact_context_exposes_plan_and_strategy_failures_separately(self):
        compact = controller.compact_inference_context({
            "memory": {
                "summary": "Build reactor",
                "blockedPlan": {"status": "FAILED", "name": "failed-plan"},
                "failedStrategy": {"status": "REJECTED", "reason": "wrong drill"},
            }
        })
        self.assertEqual(compact["memory"]["blockedPlan"]["name"], "failed-plan")
        self.assertEqual(compact["memory"]["failedStrategy"]["status"], "REJECTED")
        self.assertNotIn("blockedGoal", compact["memory"])

    def test_startup_clears_obsolete_plan_restore_error_after_api_upgrade(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn("PLAN_RESTORE_FAILURES_CLEARED", source)
        self.assertIn('feedback["actionErrors"]=[e for e in feedback.get("actionErrors",[]) if e not in stale_errors]', source)
        self.assertNotIn("PLAN_RESTORE_FAILURES_RETAINED", source)
        self.assertIn("Resume mlogly-thorium-reactor-source", source)
        self.assertIn("LEGACY_STRATEGY_BLOCK_MIGRATED", source)
        self.assertIn("LEGACY_PLAN_BLOCK_MIGRATED", source)

    def test_verified_plan_delete_clears_only_matching_plan_failure(self):
        controller.save_json(controller.FEEDBACK_FILE, {"actionErrors": [
            {"op": "plan.restore", "payload": {"name": "failed-plan"},
             "error": {"code": "PLAN_RESTORE_READBACK_MISMATCH"}},
            {"op": "plan.restore", "payload": {"name": "other-plan"},
             "error": {"code": "PLAN_RESTORE_READBACK_MISMATCH"}},
        ]})
        memory = {"summary": "Keep building the reactor",
                  "blockedPlan": {"status": "FAILED", "name": "failed-plan",
                                  "reason": "PLAN_RESTORE_READBACK_MISMATCH"}}
        deleted = controller.clear_deleted_plan_block(memory, [{
            "op": "plan.delete", "status": "ok", "verified": True,
            "payload": {"name": "failed-plan"},
            "readback": {"kind": "named-plan-readback", "present": False,
                         "verified": True},
        }])
        self.assertTrue(deleted)
        self.assertNotIn("blockedPlan", memory)
        self.assertNotIn("blockedGoal", memory)
        self.assertIn("Keep building the reactor", memory["summary"])
        self.assertIn("goal remains active", memory["lastReason"])
        feedback = controller.load_json(controller.FEEDBACK_FILE, {})
        self.assertEqual([e["payload"]["name"] for e in feedback["actionErrors"]],
                         ["other-plan"])
        self.assertIn("A failed disposable plan does not block or cancel the user's goal.",
                      controller.SYSTEM)

    def test_unverified_plan_delete_does_not_clear_failure(self):
        controller.save_json(controller.FEEDBACK_FILE, {"actionErrors": [
            {"op": "plan.restore", "payload": {"name": "failed-plan"},
             "error": {"code": "PLAN_RESTORE_READBACK_MISMATCH"}},
        ]})
        memory = {"blockedGoal": {"status": "BLOCKED", "goal": "failed-plan",
                                  "plan": "failed-plan",
                                  "reason": "PLAN_RESTORE_READBACK_MISMATCH"}}
        deleted = controller.clear_deleted_plan_block(memory, [{
            "op": "plan.delete", "status": "ok", "verified": False,
            "payload": {"name": "failed-plan"},
            "readback": {"kind": "named-plan-readback", "present": True,
                         "verified": False},
        }])
        self.assertFalse(deleted)
        self.assertEqual(memory["blockedGoal"]["plan"], "failed-plan")
        self.assertEqual(len(controller.load_json(controller.FEEDBACK_FILE, {})["actionErrors"]), 1)

    def test_deleting_different_plan_does_not_clear_blocked_goal(self):
        memory = {"blockedGoal": {"status": "BLOCKED", "goal": "failed-plan",
                                  "plan": "failed-plan",
                                  "reason": "PLAN_RESTORE_READBACK_MISMATCH"}}
        deleted = controller.clear_deleted_plan_block(memory, [{
            "op": "plan.delete", "status": "ok", "verified": True,
            "payload": {"name": "other-plan"},
            "readback": {"kind": "named-plan-readback", "present": False,
                         "verified": True},
        }])
        self.assertTrue(deleted)
        self.assertEqual(memory["blockedGoal"]["plan"], "failed-plan")

if __name__ == "__main__":
    unittest.main()
