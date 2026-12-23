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

    def test_model_operation_enum_allows_chat_but_excludes_hallucinated_operations(self):
        allowed = controller.OUTPUT_SCHEMA["properties"]["actions"]["items"]["properties"]["op"]["enum"]
        self.assertIn("world.query.blocksInRadius", allowed)
        self.assertNotIn("resources.all", allowed)
        self.assertNotIn("worker.find", allowed)
        self.assertNotIn("worker.runnable", allowed)
        self.assertNotIn("world.query.blocksInRadiusNext", allowed)
        self.assertIn("chat.send", allowed)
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
        self.assertIn("one chat.send", captured[1]["messages"][0]["content"])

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
        self.assertIn("one chat.send", captured[1]["messages"][0]["content"])

    def test_worker_cycle_reports_inference_failure(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            root = pathlib.Path(td)
            self.isolated(stack, root)
            reports = []
            stack.enter_context(patch.object(controller, "infer", side_effect=TimeoutError("model timeout")))
            stack.enter_context(patch.object(controller, "report_worker",
                                              side_effect=lambda wid, status, detail: reports.append((wid, status, detail)) or True))
            with self.assertRaises(TimeoutError):
                controller.run_worker({"id": "runtime-auditor", "task": "audit"}, {"players": {"players": []}})
            self.assertEqual(reports[0][0:2], ("runtime-auditor", "error"))
            self.assertIn("TimeoutError", reports[0][2])


    def test_routine_worker_fastpath_does_not_wait_for_model_without_player(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            self.isolated(stack, pathlib.Path(td))
            reports = []
            stack.enter_context(patch.object(controller, "infer", side_effect=AssertionError("routine worker must not call model")))
            stack.enter_context(patch.object(controller, "report_worker",
                                              side_effect=lambda wid, status, detail: reports.append((wid, status, detail)) or True))
            controller.run_worker({"id": "explore", "task": "explore"}, {"players": {"players": []}})
            self.assertEqual(reports[0][0:2], ("explore", "error"))
            self.assertIn("No action selected", reports[0][2])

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
        memory = {}
        batch = {"type": "chatBatch", "data": {"messages": [
            {"id": "m1", "sequence": 1, "playerName": "Alice", "text": "help"},
            {"id": "m2", "sequence": 2, "playerName": "Bob", "text": "build"},
        ]}}
        envelope = {"priority": "normal", "sequence": 12, "event": batch["data"] | {"type": "chatBatch"}}
        added = controller.append_chat_messages(memory, [envelope])
        self.assertEqual(len(added), 2)
        self.assertEqual(len(controller.append_chat_messages(memory, [envelope])), 0)
        self.assertNotIn("pendingChat", memory)
        self.assertNotIn("recentChat", memory)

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
        self.assertEqual(captured[1]["format"]["properties"]["actions"]["maxItems"], 2)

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
        for op in ("unit.list", "unit.command", "unit.control", "unit.controlMultiple", "player.possess", "player.unpossess", "player.moveTo"):
            self.assertIn(op, allowed)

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

    def test_fastpath_is_not_blocked_by_an_existing_chat_inference(self):
        import inspect
        source = inspect.getsource(controller.main) if hasattr(controller, "main") else (ROOT / "scripts/mlogly-ai-controller.py").read_text(encoding="utf-8")
        self.assertIn("while chat_inbox and len(chat_futures)<8:", source)
        self.assertIn("immediate=true", source)
        self.assertNotIn("pendingChat", source)
        self.assertNotIn("CHAT_MAX_BATCH_SECONDS", source)

    def test_chat_inference_uses_short_generation_budget(self):
        import inspect
        self.assertIn("num_predict=256", inspect.signature(controller.infer).parameters["num_predict"].name + "=" + str(inspect.signature(controller.infer).parameters["num_predict"].default))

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

    def test_compact_context_preserves_structured_allied_core_coordinates(self):
        cores = [{"x": i * 10, "y": i * 20, "teamId": 1, "items": {"copper": 100000}} for i in range(20)]
        compact = controller.compact_inference_context({"goal": "scan", "coreLocations": cores})
        self.assertEqual(len(compact["coreLocations"]), 20)
        self.assertEqual(compact["coreLocations"][7], {"x": 70, "y": 140, "teamId": 1})
        self.assertNotIn("items", compact["coreLocations"][0])

    def test_compact_context_preserves_exact_ore_sample_coordinates(self):
        samples = {"titanium": [{"x": 321, "y": 654, "block": "air", "teamId": 1, "oreItem": "titanium"}]}
        compact = controller.compact_inference_context({
            "goal": "production", "recentScans": [{"x": 300, "y": 640, "radius": 20,
            "oreCounts": {"titanium": 46}, "oreSamples": samples}]
        })
        self.assertEqual(compact["recentScans"][0]["oreSamples"]["titanium"][0]["x"], 321)
        self.assertEqual(compact["recentScans"][0]["oreSamples"]["titanium"][0]["teamId"], 1)

    def test_compact_context_preserves_plans_building_errors_and_scan_history(self):
        context = {
            "goal": "work",
            "plans": {"plans": [{"id": "p1"}]},
            "building": {"total": 2},
            "actionErrors": [{"op": "build.queue.add", "error": {"code": "INVALID_PAYLOAD"}}],
            "recentScans": [{"x": 100, "y": 200, "radius": 20}],
        }
        compact = controller.compact_inference_context(context)
        self.assertEqual(compact["plans"]["plans"][0]["id"], 'p1')
        self.assertEqual(compact["building"]["total"], 2)
        self.assertEqual(compact["actionErrors"][0]["error"]["code"], 'INVALID_PAYLOAD')
        self.assertEqual(compact["recentScans"][0]["x"], 100)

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
        reports = []
        answer = {"actions": [{"op": "world.query.blocksInRadius", "payload": {"x": 1, "y": 1, "radius": 20}}], "workerReports": []}
        with patch.object(controller, "tty", return_value=[{"status": "ok", "payload": {"units": []}}]), patch.object(controller, "infer", return_value=answer), patch.object(controller, "execute_actions", return_value=[{"op": "world.query.blocksInRadius", "status": "ok", "scan": {"pages": 1, "read": 10}}]), patch.object(controller, "report_worker", side_effect=lambda wid, status, detail: reports.append((wid, status, detail)) or True):
            controller.run_worker({"id": "explore", "task": "scan"}, {"players": {"players": []}, "coreLocations": []})
        self.assertEqual(reports[0][1], "error")
        self.assertIn("scan-only", reports[0][2]); self.assertIn("verified", reports[0][2])


    def test_build_readback_accepts_completed_tile_when_queue_has_drained(self):
        def fake_tty(lines, **kwargs):
            if "build.queue.list" in lines[0]:
                return [{"status": "ok", "payload": {"plans": [], "total": 0}}]
            return [{"status": "ok", "payload": {"x": 270, "y": 459, "type": "surge-smelter", "team": 1}}]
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
        with ExitStack() as stack:
            stack.enter_context(patch.object(controller, "infer", return_value={"actions": [], "reason": "no-op"}))
            stack.enter_context(patch.object(controller, "execute_actions", return_value=[]))
            report = stack.enter_context(patch.object(controller, "report_worker"))
            controller.run_worker({"id": "explore", "task": "scan", "priority": 1}, {"players": {"players": []}, "coreLocations": []})
        report.assert_called_once()
        self.assertEqual(report.call_args.args[1], "error")
        self.assertIn("No action selected", report.call_args.args[2])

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


if __name__ == "__main__":
    unittest.main()
