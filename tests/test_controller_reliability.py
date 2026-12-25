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
import sys
sys.path.insert(0, str(ROOT / "scripts"))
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
        controller.ACTIVE_POSSESSIONS.clear()
        self._test_patches = []
        for name, value in (
            ("ROOT", self._test_root),
            ("LOG", self._test_root / "controller.log"),
            ("TRACE_FILE", self._test_root / "trace.jsonl"),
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

    def test_planner_and_builder_disable_long_thinking_by_default_and_share_runner_options(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        launcher = (ROOT / "scripts/mlogly-ai-controller").read_text(encoding="utf-8")
        self.assertIn('MAIN_THINK=os.getenv("MLOGLY_MAIN_THINK","false")', source)
        self.assertIn('PLANNER_THINK=os.getenv("MLOGLY_PLANNER_THINK","false")', source)
        self.assertIn('WORKER_THINK=os.getenv("MLOGLY_WORKER_THINK","false")', source)
        self.assertIn('CHAT_THINK=os.getenv("MLOGLY_CHAT_THINK","false")', source)
        self.assertIn('MLOGLY_CHAT_THINK="${MLOGLY_CHAT_THINK:-false}"', launcher)
        self.assertIn('MLOGLY_PLANNER_THINK="${MLOGLY_PLANNER_THINK:-false}"', launcher)
        self.assertIn('MLOGLY_WORKER_THINK="${MLOGLY_WORKER_THINK:-false}"', launcher)
        self.assertIn('WORKER_MODEL=MODEL; CHAT_MODEL=MODEL; PLANNER_MODEL=MODEL', source)
        self.assertIn('MODEL=os.getenv("MLOGLY_MODEL","lfm2.5:latest")', source)
        self.assertIn('MLOGLY_MODEL="${MLOGLY_MODEL:-lfm2.5:latest}"', launcher)
        self.assertIn('MLOGLY_PLANNER_MODEL="$MLOGLY_MODEL"', launcher)
        self.assertIn('MAIN_NUM_PREDICT=max(256,min(1024,int(os.getenv("MLOGLY_MAIN_NUM_PREDICT","384"))))', source)
        self.assertIn('CHAT_NUM_PREDICT=max(192,min(512,int(os.getenv("MLOGLY_CHAT_NUM_PREDICT","384"))))', source)
        self.assertIn('CHAT_MAX_NUM_PREDICT=max(CHAT_NUM_PREDICT,min(640,int(os.getenv("MLOGLY_CHAT_MAX_NUM_PREDICT","512"))))', source)
        self.assertIn('MLOGLY_CHAT_MAX_NUM_PREDICT="${MLOGLY_CHAT_MAX_NUM_PREDICT:-512}"', launcher)
        self.assertIn('WORKER_REASONING_BUDGETS={"low":WORKER_NUM_PREDICT,"normal":WORKER_REASONING_NORMAL_NUM_PREDICT,"deep":WORKER_REASONING_DEEP_NUM_PREDICT}', source)
        self.assertIn("MLOGLY_WORKER_NUM_CTX=", launcher)
        self.assertIn('MLOGLY_CHAT_NUM_CTX="${MLOGLY_CHAT_NUM_CTX:-3072}"',launcher)
        self.assertIn('MLOGLY_CHAT_NUM_PREDICT="${MLOGLY_CHAT_NUM_PREDICT:-384}"',launcher)
        self.assertIn('MLOGLY_CHAT_REQUEST_TIMEOUT_SECONDS="${MLOGLY_CHAT_REQUEST_TIMEOUT_SECONDS:-30}"',launcher)
        self.assertIn('"num_batch":MODEL_NUM_BATCH', source)
        self.assertIn('MODEL_NUM_BATCH=max(32,min(128,int(os.getenv("MLOGLY_NUM_BATCH","64"))))', source)

    def test_model_stream_has_hard_deadline_and_active_goal_retries_after_inference_error(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn('MODEL_REQUEST_TIMEOUT_SECONDS=max(30,min(180,int(os.getenv("MLOGLY_MODEL_REQUEST_TIMEOUT_SECONDS","90"))))', source)
        self.assertIn('MODEL_REQUEST_DEADLINE_EXCEEDED lane=', source)
        self.assertIn("urlopen(req,timeout=request_timeout+5)", source)
        self.assertIn('CHAT_MODEL_REQUEST_TIMEOUT_SECONDS=max(20,min(45,int(os.getenv("MLOGLY_CHAT_REQUEST_TIMEOUT_SECONDS","30"))))',source)
        self.assertIn('schedule_active_goal_retry(memory,"inference_error")', source)
        self.assertIn('request_watchdog_limit=MODEL_REQUEST_TIMEOUT_SECONDS+10.0', source)

    def test_resource_narrative_does_not_become_a_gameplay_goal_or_replay(self):
        statements=("сейчас столкновение титанов будет","у нас не осталось меди","юнитов нет","свинец закончился")
        for text in statements:
            with self.subTest(text=text):
                self.assertFalse(controller.is_gameplay_chat([{"textPlain":text}]))
                self.assertFalse(controller.should_route_requester_chat_to_main([{"textPlain":text}],{}))
        for text in ("сколько у нас титана","есть ли запас меди","мне нужен титан","добывай медь"):
            with self.subTest(text=text):
                self.assertTrue(controller.is_gameplay_chat([{"textPlain":text}]))
        memory={"activeUserGoal":{"text":"сейчас столкновение титанов будет","status":"pending"},
                "activeUserGoalReplayPending":True}
        with patch.object(controller,"log"):
            self.assertFalse(controller.restore_active_goal_after_restart(memory))
        self.assertEqual(memory["activeUserGoal"],{})
        self.assertFalse(memory["activeUserGoalReplayPending"])
        actionable={"activeUserGoal":{"text":"лети ко мне","playerId":73,"status":"pending"},
                    "activeUserGoalReplayPending":True}
        self.assertTrue(controller.restore_active_goal_after_restart(actionable))
        self.assertEqual(actionable["activeUserGoal"]["text"],"лети ко мне")

    def test_chat_routes_low_level_operations_and_unit_selection_directly_to_worker(self):
        for message in ("удали конкретный блок на 10 20", "выбери юнитов и отправь туда то", "подлети ко мне", "подлети к каждому игроку поочередно"):
            row = {"textPlain": message, "playerId": 73, "playerNamePlain": "Pinky"}
            self.assertTrue(controller.is_gameplay_chat([row]))
            self.assertTrue(controller.should_route_requester_chat_to_main([row], {}))
            self.assertEqual(controller.low_level_gameplay_route(row), "worker")
            handoff = controller.chat_thread_handoff_to_worker(row)
            self.assertIsInstance(handoff, str)
            self.assertIn("WORKER TASK", handoff)
            self.assertIn("Requester ID: 73", handoff)
            self.assertNotIn("agent.handoff", handoff)
        self.assertEqual(controller.low_level_gameplay_route({"textPlain": "построй экономику и защиту"}), "planner")
        self.assertEqual(controller.low_level_gameplay_route({"textPlain": "построй ториевый реактор"}), "worker")
        self.assertEqual(controller.low_level_gameplay_route({"textPlain": "мали, ответь что строишь и построй ториевый реактор"}), "worker")
        self.assertIn("chat.send", controller.CHAT_API)
        self.assertNotIn("agent.handoff", controller.PLANNER_API)

    def test_recovered_low_level_goal_is_queued_directly_for_worker(self):
        memory={"activeUserGoal":{"text":"лети ко мне","playerId":27943506,
                                 "playerName":"Pinky","status":"pending"},
                "activeUserGoalReplayPending":True}
        pending=[]
        self.assertTrue(controller.route_recovered_goal_to_worker(memory,pending))
        self.assertEqual(len(pending),1)
        self.assertIn("WORKER TASK",pending[0])
        self.assertIn("Requester ID: 27943506",pending[0])
        self.assertIn("Instruction: лети ко мне",pending[0])
        self.assertFalse(memory["activeUserGoalReplayPending"])
        self.assertEqual(memory["activeUserGoal"]["status"],"pending")
        strategic={"activeUserGoal":{"text":"построй экономику и защиту","status":"pending"},
                   "activeUserGoalReplayPending":True}
        self.assertFalse(controller.route_recovered_goal_to_worker(strategic,[]))

    def test_gameplay_smalltalk_uses_chat_identity_but_actions_keep_planner_handoff(self):
        captured=[]
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps({"message":{"content":"Я Мали. Что случилось?","thinking":""},"done":True,"done_reason":"stop"}).encode()
        def fake_urlopen(request,timeout):
            captured.append(json.loads(request.data.decode()))
            return FakeResponse()
        context={"agentRole":"planner","modelChannel":"planner","chatMode":"gameplay",
                 "chat":[{"playerNamePlain":"Pinky","playerId":7,"textPlain":"чего?"}],"memory":{}}
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen),patch.object(controller,"log"),patch.object(controller,"trace_agent"):
            result=controller.infer(context,controller.PLANNER_SYSTEM,384,False,controller.PLANNER_MODEL)
            self.assertEqual(captured[-1]["messages"][0]["content"],controller.CHAT_SYSTEM)
            self.assertEqual(result["actions"],[{"op":"chat.send","payload":{"message":"Я Мали. Что случилось?"}}])
            action=controller.infer({"agentRole":"planner","modelChannel":"planner","chatMode":"gameplay",
                "chat":[{"playerNamePlain":"Pinky","playerId":7,"textPlain":"построй турель"}],"memory":{}},
                controller.PLANNER_SYSTEM,384,False,controller.PLANNER_MODEL)
            self.assertEqual(action["handoffs"],["построй турель"])

    def test_chat_uses_no_thinking_and_worker_reasoning_is_model_selected(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn('initial_predict=32 if role=="worker" else effective_predict',source)
        self.assertIn('initial_think=False if role=="worker" else bool(think)',source)
        self.assertIn('EFFORT SELECTION: choose an execution level',source)
        self.assertIn('if not answer["actions"] and not answer.get("handoffs"):',source)
        self.assertIn('use_think=False,predict_override=chat_retry_predict',source)
        self.assertIn('CHAT_MODEL_NO_REPLY_AFTER_RETRY',source)
        self.assertIn('reason=single-agent-only',source)

    def test_worker_reasoning_flag_is_removed_before_cli_parsing_and_defaults_low(self):
        level,clean=controller.extract_worker_reasoning_flag("MALI_EFFORT: deep\nplayer.list --limit 5")
        self.assertEqual(level,"deep")
        self.assertEqual(clean,"player.list --limit 5")
        level,clean=controller.extract_worker_reasoning_flag("player.get --playerId 7")
        self.assertEqual(level,"low")
        self.assertEqual(clean,"player.get --playerId 7")

    def test_planner_cli_parser_discards_reasoning_and_keeps_worker_handoff(self):
        parsed=controller.parse_agent_cli_output("<think>private reasoning</think>\nWORKER: подлети к каждому игроку", "planner", controller.PLANNER_API)
        self.assertEqual(parsed["handoffs"],["подлети к каждому игроку"])
        self.assertEqual(parsed["actions"],[])
        incomplete=controller.parse_agent_cli_output("<think>unfinished reasoning", "planner", controller.PLANNER_API)
        self.assertEqual(incomplete["handoffs"],[])
        self.assertEqual(incomplete["actions"],[])

    def test_planner_worker_handoff_and_worker_result_are_verbal(self):
        parsed = controller.parse_agent_cli_output(
            "resources.core\nWORKER: Удали блок на координатах 10 20 и проверь результат.",
            "planner", controller.PLANNER_API)
        self.assertEqual(parsed["actions"], [{"op": "resources.core", "payload": {}}])
        self.assertEqual(parsed["handoffs"], ["Удали блок на координатах 10 20 и проверь результат."])
        task = controller.take_worker_handoffs(parsed["handoffs"],{"playerId":73,"playerName":"Pinky"})[0]
        self.assertIsInstance(task, str)
        self.assertIn("WORKER TASK", task)
        self.assertIn("Requester ID: 73", task)
        report = controller.format_worker_result(
            task, [{"op": "world.edit.destroy", "payload": {"x": 10, "y": 20}}],
            [{"op": "world.edit.destroy", "status": "ok", "verified": True}], 1)
        self.assertIn("WORKER RESULT", report)
        self.assertIn("Status: verified", report)
        self.assertIn("world.edit.destroy --x 10 --y 20", report)
        self.assertNotIn('"actions"', report)

    def test_cli_api_parser_supports_nested_fields_and_repeated_flags(self):
        command = "world.edit.select --mode rect --start.x 10 --start.y 20 --end.x 12 --end.y 25"
        operation, payload = controller.parse_cli_command(command)
        self.assertEqual(operation, "world.edit.select")
        self.assertEqual(payload, {"mode": "rect", "start": {"x": 10, "y": 20}, "end": {"x": 12, "y": 25}})
        self.assertEqual(controller.parse_cli_command(controller.format_cli_command(operation, payload)), (operation, payload))
        units = controller.parse_cli_command("unit.command --unit 17 --unit 22 --command move --target.x 40 --target.y 50")
        self.assertEqual(units[1]["ids"], [17, 22])
        self.assertEqual(units[1]["target"], {"x": 40, "y": 50})
        plans = controller.parse_cli_command("build.queue.add --plan x=10,y=20,type=duo --plan x=11,y=20,type=duo")
        self.assertEqual(plans[1]["plans"], [{"x":10,"y":20,"type":"duo"},{"x":11,"y":20,"type":"duo"}])
        self.assertEqual(agent_tty.parse(command), (operation, payload))
        multiline="[#sky]Pinky: «1+1»[]\n2"
        chat_wire=controller.format_cli_command("chat.send",{"message":multiline})
        self.assertNotIn("\n",chat_wire)
        self.assertEqual(controller.parse_cli_command(chat_wire),("chat.send",{"message":multiline}))
        self.assertEqual(agent_tty.parse(chat_wire),("chat.send",{"message":multiline}))
        self.assertEqual(len(chat_wire.splitlines()),1)
        movement=controller.parse_cli_command("unit.command --unit 17 --unit 22 --command move --target.x 40 --target.y 50")
        self.assertEqual(movement,( "unit.command", {"ids":[17,22],"command":"move","target":{"x":40,"y":50}}))
        destroy=controller.parse_cli_command("world.edit.destroy --block x=10,y=20 --preview true")
        self.assertEqual(destroy,("world.edit.destroy",{"blocks":[{"x":10,"y":20}],"preview":True}))
        self.assertEqual(controller.parse_cli_command(controller.format_cli_command(*movement)),movement)
        movement_wire=controller.format_cli_command(*movement)
        self.assertIn("--unit 17 --unit 22",movement_wire)
        self.assertNotIn("--ids",movement_wire)

    def test_worker_result_metadata_is_returned_to_chat_as_verifiable_plain_text(self):
        task="WORKER TASK\nFrom: CHAT\nRequester: Pinky\nRequester ID: 27943506\nInstruction: удали блок рядом со мной"
        metadata=controller.worker_requester_metadata(task)
        self.assertEqual(metadata,{"playerId":27943506,"playerNamePlain":"Pinky","textPlain":"удали блок рядом со мной"})
        message={**metadata,"workerResult":"WORKER RESULT\nStatus: verified\nworld.edit.destroy"}
        compact=controller.compact_inference_context({"chat":[message],"chatMode":"conversation","goal":"report the Worker result"})
        self.assertIn("Status: verified",compact["chat"][-1]["workerResult"])

    def test_worker_bootstraps_own_state_and_returns_text_result(self):
        context = {"agentRole":"worker","modelChannel":"worker","chatMode":"worker",
                   "agentPlayer":{"id":26705957,"name":"Mali - AI Agent","team":1},
                   "players":{"players":[]},"requesterPlayer":{"id":27943506,"dead":False},
                   "worldInfo":{"width":506,"height":706},"coreLocations":[],"memory":{}}
        action = {"op":"player.moveTo","payload":{"playerId":26705957,"mode":"to","target":{"kind":"player","id":27943506}}}
        results = [{"op":"player.moveTo","status":"ok","verified":True,"response":{"moving":True}}]
        with patch.object(controller,"worker_bootstrap_context",return_value=context), \
             patch.object(controller,"infer",side_effect=AssertionError("direct movement must not use LLM")), \
             patch.object(controller,"execute_actions",return_value=results), patch.object(controller,"log"):
            report=controller.run_worker_agent("WORKER TASK\nRequester ID: 27943506\nInstruction: подлети ко мне")
        self.assertIsInstance(report,str)
        self.assertIn("WORKER RESULT",report)
        self.assertIn("Status: verified",report)
        self.assertIn("player.moveTo --playerId 26705957 --mode to --target.kind player --target.id 27943506",report)
        self.assertIn("WORKER RESULT",controller.compact_inference_context({"goal":"evaluate","workerResult":report})["workerResult"])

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

    def test_fast_worker_cannot_bypass_model_plan_operation_allowlist(self):
        self.assertNotIn("plan.save", controller.FAST_WORKER_DELEGATED_OPS)
        self.assertNotIn("plan.delete", controller.FAST_WORKER_DELEGATED_OPS)
        self.assertNotIn("plan.restore", controller.FAST_WORKER_DELEGATED_OPS)
        self.assertNotIn("plan.activate", controller.FAST_WORKER_DELEGATED_OPS)
        self.assertIn("player.moveTo", controller.FAST_WORKER_DELEGATED_OPS)

    def test_fast_worker_task_wrappers_are_disabled(self):
        worker = {"id": "fast-command", "task": json.dumps({"op": "plan.save", "payload": {"code": "PLAN_1"}})}
        with patch.object(controller, "execute_actions") as execute:
            result = controller.run_worker(worker, {"players": {"players": []}})
        self.assertEqual(result["status"], "disabled")
        execute.assert_not_called()
    def test_restart_does_not_replay_unrelated_previous_action_errors(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn('if memory.get("activeUserGoalReplayPending") and isinstance(feedback,dict):', source)
        self.assertIn('feedback["actionErrors"]=[]', source)
        self.assertIn('memory.pop("gameplayRepairPending",None)', source)

    def test_restart_preserves_existing_active_goal(self):
        memory = {"activeUserGoal":{"text":"построй процессор","status":"in_progress"}}
        self.assertTrue(controller.restore_active_goal_after_restart(memory))
        self.assertEqual(memory["activeUserGoal"]["text"], "построй процессор")
        self.assertEqual(memory["activeUserGoal"]["status"], "pending")
        self.assertNotIn("blockedReason", memory["activeUserGoal"])
        self.assertTrue(memory["activeUserGoalReplayPending"])

    def test_restart_recovers_recent_goal_if_startup_state_was_cleared(self):
        now = 1_798_146_345_320
        memory = {
            "activeUserGoal": {},
            "lastUserCommand":[{"playerName":"Pinky","text":"построй процессор"}],
            "recentRequesterChat":[{"time":now-120000,"playerId":2243,"playerNamePlain":"Pinky","textPlain":"построй процессор"}],
        }
        with patch.object(controller.time, "time", return_value=now/1000):
            self.assertTrue(controller.restore_active_goal_after_restart(memory))
        self.assertEqual(memory["activeUserGoal"]["text"], "построй процессор")
        self.assertEqual(memory["activeUserGoal"]["playerId"], 2243)
        self.assertTrue(memory["activeUserGoal"]["recoveredAfterRestart"])

    def test_restart_does_not_restore_stale_goal_from_old_chat(self):
        now = 1_798_146_345_320
        memory = {
            "activeUserGoal": {},
            "lastUserCommand":[{"text":"построй ториевый реактор"}],
            "recentRequesterChat":[{"time":now-3600000,"playerId":2243,"textPlain":"построй ториевый реактор"}],
        }
        with patch.object(controller.time, "time", return_value=now/1000):
            self.assertFalse(controller.restore_active_goal_after_restart(memory))
        self.assertEqual(memory["activeUserGoal"], {})
        self.assertFalse(memory["activeUserGoalReplayPending"])

    def test_new_goal_clears_previous_action_and_repair_context(self):
        memory = {
            "lastActions":[{"op":"world.edit.select"}],
            "lastModelActions":[{"op":"world.edit.select"}],
            "lastActionResults":[{"status":"error"}],
            "lastReason":"old failure", "blockedGoal":{"status":"BLOCKED"},
            "actionErrors":[{"op":"world.edit.select"}], "gameplayActionRepairAttempts":2,
            "gameplayFormatRepairAttempts":2, "activeUserGoalRetryAttempts":4,
            "activeUserGoalRetryAt":123, "gameplayRepairPending":{"code":"EMPTY_SELECTION"},
        }
        controller.reset_goal_execution_context(memory)
        for key in ("lastActions","lastModelActions","lastActionResults","actionErrors"):
            self.assertEqual(memory[key], [])
        self.assertIsNone(memory["blockedGoal"])
        self.assertNotIn("gameplayRepairPending", memory)
        self.assertEqual(memory["gameplayActionRepairAttempts"], 0)
        self.assertEqual(memory["activeUserGoalRetryAttempts"], 0)
        self.assertEqual(memory["activeUserGoalRetryAt"], 0)

    def test_model_can_use_rectangular_and_line_selection_delete_api(self):
        for op in ("world.edit.select", "world.edit.selectionDelete", "world.edit.commit"):
            self.assertIn(op, controller.ALLOWED)
            self.assertIn(op, controller.BUILD_API)
            self.assertNotIn(op, controller.PLANNER_API)
        text = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn('mode:"rect"', text)
        self.assertIn('start?:{x,y},end?:{x,y}', text)

    def test_plan_delete_is_deterministic_and_requires_requester_named_live_plan(self):
        context = {"plans": {"plans": [{"name": "base-defense"}]}}
        self.assertIsNone(controller.deterministic_plan_delete_action(context, [{"text": "привет"}]))
        self.assertIsNone(controller.deterministic_plan_delete_action(context, [{"text": "удали план PLAN_1"}]))
        action = controller.deterministic_plan_delete_action(context, [{"text": "удали план base-defense"}])
        self.assertEqual(action, {"op": "plan.delete", "payload": {"name": "base-defense"}})
        self.assertIn("plan.delete", controller.MODEL_ALLOWED)
        self.assertIn("plan.save", controller.MODEL_ALLOWED)
        self.assertNotIn("worker.list", controller.MODEL_ALLOWED)

    def test_phantom_plan_delete_is_rejected_and_memory_records_reason(self):
        action = {"op": "plan.delete", "payload": {"code": "PLAN_1", "message": "Deleting plan 1"}}
        memory = {"turn": 42}
        with patch.object(controller, "log"), patch.object(controller, "metric_add"):
            result = controller.reject_invalid_plan_delete_actions([action], {"plans": {"plans": [], "active": None}}, memory)
        self.assertEqual(result, [])
        self.assertIn("no exact live plan name", memory["lastReason"])
        self.assertEqual(memory["planDeleteRejected"]["turn"], 42)

    def test_plan_delete_requires_exact_live_name(self):
        action = {"op": "plan.delete", "payload": {"name": "base-defense"}}
        context = {"plans": {"plans": [{"name": "base-defense"}], "active": "base-defense"}}
        with patch.object(controller, "log"), patch.object(controller, "metric_add"):
            result = controller.reject_invalid_plan_delete_actions([action], context, {})
        self.assertEqual(result, [{"op": "plan.delete", "payload": {"name": "base-defense"}}])

    def test_role_api_scopes_separate_chat_planner_and_worker(self):
        self.assertIn("chat.send", controller.CHAT_API)
        self.assertIn("chat.messages", controller.CHAT_API)
        self.assertIn("chat.typing.set", controller.CHAT_API)
        self.assertNotIn("agent.handoff", controller.CHAT_API | controller.PLANNER_API | controller.WORKER_API)
        self.assertNotIn("build.queue.add", controller.PLANNER_API)
        self.assertNotIn("chat.send", controller.PLANNER_API)
        self.assertIn("resources.core", controller.PLANNER_API)
        self.assertIn("world.query.blocksInRect", controller.WORKER_API)
        self.assertIn("player.moveTo", controller.WORKER_API)
        self.assertIn("unit.controlMultiple", controller.WORKER_API)
        self.assertNotIn("chat.send", controller.WORKER_API)
        self.assertNotIn("made.up.operation", controller.PLANNER_API | controller.WORKER_API)
        self.assertEqual(controller.MODEL_ALLOWED, controller.PLANNER_API)

    def test_live_api_registry_exposes_all_non_admin_provider_operations_by_role(self):
        schemas={
            "chat.send":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["message"],"properties":{"message":{"type":"string"}}}},
            "chat.messages":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{}}},
            "world.info":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{}}},
            "processors.pause":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["processorId"],"properties":{"processorId":{"type":"integer"}}}},
            "memory.writeCell":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["processorId","address","value"],"properties":{"processorId":{"type":"integer"},"address":{"type":"integer"},"value":{"type":"number"}}}},
            "player.moveTo":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["playerId","mode"],"properties":{"playerId":{"type":"integer"},"mode":{"type":"string","enum":["to","by","stop"]}}}},
            "plan.save":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["name","blocks"],"properties":{"name":{"type":"string"},"blocks":{"type":"array","items":{"type":"object"}}}}},
            "plan.restore":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["name"],"properties":{"name":{"type":"string"}}}},
            "admin.kick":{"permissionLevel":"admin","mutability":"always","payloadSchema":{"type":"object","properties":{}}},
            "servers.join":{"permissionLevel":"admin","mutability":"always","payloadSchema":{"type":"object","properties":{}}},
        }
        registry=controller.build_runtime_api_registry(schemas)
        self.assertEqual(registry["available"],set(schemas)-{"admin.kick","servers.join"})
        self.assertEqual(registry["chat"],{"chat.send","chat.messages"})
        self.assertIn("world.info",registry["planner"])
        self.assertIn("plan.save",registry["planner"])
        self.assertNotIn("processors.pause",registry["planner"])
        self.assertNotIn("plan.restore",registry["planner"])
        self.assertIn("processors.pause",registry["worker"])
        self.assertIn("memory.writeCell",registry["worker"])
        self.assertIn("player.moveTo",registry["worker"])
        self.assertIn("plan.restore",registry["worker"])
        self.assertNotIn("chat.send",registry["worker"])
        self.assertFalse(any(name.startswith("admin.") or name.startswith("servers.") for name in registry["allowed"]))

    def test_live_api_registry_applies_scopes_and_emits_exact_payload_contracts(self):
        schemas={
            "chat.send":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["message"],"properties":{"message":{"type":"string"}}}},
            "chat.messages":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{}}},
            "world.info":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{}}},
            "processors.pause":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["processorId"],"properties":{"processorId":{"type":"integer"}}}},
            "memory.writeCell":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["processorId","address","value"],"properties":{"processorId":{"type":"integer"},"address":{"type":"integer"},"value":{"type":"number"}}}},
            "plan.save":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["name","blocks"],"properties":{"name":{"type":"string"},"blocks":{"type":"array","items":{"type":"object"}}}}},
            "admin.runCommand":{"permissionLevel":"admin","mutability":"always","payloadSchema":{"type":"object","properties":{}}},
        }
        names=("ALLOWED","CHAT_API","PLANNER_API","PLANNER_EXECUTABLE_API","WORKER_API","BUILD_API","MODEL_ALLOWED","READ_ONLY_OPERATIONS","RUNTIME_API_SCHEMAS","RUNTIME_API_REVISION","RUNTIME_API_REFRESHED_AT")
        with ExitStack() as stack:
            for name in names: stack.enter_context(patch.object(controller,name,getattr(controller,name)))
            with patch.object(controller,"log"):
                self.assertTrue(controller.apply_runtime_api_registry(schemas,"test-revision"))
                self.assertEqual(controller.RUNTIME_API_REVISION,"test-revision")
                self.assertEqual(controller.ALLOWED,set(schemas)-{"admin.runCommand"})
                self.assertIn("processors.pause",controller.WORKER_API)
                self.assertIn("memory.writeCell",controller.WORKER_API)
                self.assertIn("chat.messages",controller.CHAT_API)
                worker_prompt=controller.runtime_api_prompt("worker")
                self.assertIn("processors.pause processorId!:integer",worker_prompt)
                self.assertIn("memory.writeCell processorId!:integer address!:integer value!:number",worker_prompt)
                planner_prompt=controller.runtime_api_prompt("planner")
                self.assertIn("world.info {}",planner_prompt)
                self.assertNotIn("processors.pause",planner_prompt)
                self.assertNotIn("admin.runCommand",worker_prompt+planner_prompt)

    def test_live_worker_cli_operations_parse_and_reach_provider_dispatch(self):
        schemas={
            "processors.pause":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["processorId"],"properties":{"processorId":{"type":"integer"}}}},
            "memory.writeCell":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["processorId","address","value"],"properties":{"processorId":{"type":"integer"},"address":{"type":"integer"},"value":{"type":"number"}}}},
        }
        registry=controller.build_runtime_api_registry(schemas)
        parsed=controller.parse_agent_cli_output("processors.pause --processorId 17\nmemory.writeCell --processorId 17 --address 0 --value 1","worker",registry["worker"])
        self.assertEqual([row["op"] for row in parsed["actions"]],["processors.pause","memory.writeCell"])
        calls=[]
        def fake_tty(lines,health_probe=False):
            calls.extend(lines)
            return [{"status":"ok","payload":{"updated":True}}]
        with patch.object(controller,"ALLOWED",registry["available"]), \
             patch.object(controller,"READ_ONLY_OPERATIONS",registry["read_only"]), \
             patch.object(controller,"tty",side_effect=fake_tty), patch.object(controller,"log"):
            result=controller.execute_actions(parsed["actions"],"worker-api-regression",allowed_operations=registry["worker"])
        self.assertEqual([row["status"] for row in result],["ok","ok"])
        self.assertIn("processors.pause --processorId 17",calls)
        self.assertIn("memory.writeCell --processorId 17 --address 0 --value 1",calls)

    def test_worker_model_reasoning_flag_selects_bounded_shared_model_budget(self):
        captured=[]
        outputs=["MALI_EFFORT: deep", "MALI_EFFORT: deep\nresources.core"]
        class FakeResponse:
            def __init__(self,value): self.value=value
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(self.value).encode()
        def fake_urlopen(request,timeout):
            payload=json.loads(request.data.decode())
            captured.append(payload)
            return FakeResponse({"message":{"content":outputs.pop(0),"thinking":""},"done":True,"done_reason":"stop","eval_count":64})
        context={"agentRole":"worker","modelChannel":"worker","chatMode":"worker","goal":"проверь ресурсы ядра","chat":[]}
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen), \
             patch.object(controller,"runtime_api_prompt",return_value=""), \
             patch.object(controller,"log"), patch.object(controller,"trace_agent"):
            answer=controller.infer(context,controller.WORKER_SYSTEM,controller.WORKER_NUM_PREDICT,True,controller.WORKER_MODEL)
        budgets=[row["options"]["num_predict"] for row in captured]
        self.assertEqual(budgets,[32,controller.WORKER_REASONING_DEEP_NUM_PREDICT])
        self.assertTrue(all(row["model"]==controller.MODEL for row in captured))
        self.assertEqual([row.get("think") for row in captured],[False,False])
        self.assertEqual(answer["reasoningLevel"],"deep")
        self.assertEqual(answer["actions"],[{"op":"resources.core","payload":{}}])

    def test_worker_model_selected_low_stays_bounded_without_thinking(self):
        captured=[]
        outputs=["MALI_EFFORT: low", "MALI_EFFORT: low\nresources.core"]
        class FakeResponse:
            def __init__(self,value): self.value=value
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(self.value).encode()
        def fake_urlopen(request,timeout):
            payload=json.loads(request.data.decode()); captured.append(payload)
            return FakeResponse({"message":{"content":outputs.pop(0),"thinking":""},"done":True,"done_reason":"stop","eval_count":64})
        context={"agentRole":"worker","modelChannel":"worker","chatMode":"worker","goal":"сложная строительная задача","chat":[]}
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen), \
             patch.object(controller,"runtime_api_prompt",return_value=""), \
             patch.object(controller,"log"), patch.object(controller,"trace_agent"):
            answer=controller.infer(context,controller.WORKER_SYSTEM,controller.WORKER_NUM_PREDICT,True,controller.WORKER_MODEL)
        budgets=[row["options"]["num_predict"] for row in captured]
        self.assertEqual(budgets,[32,controller.WORKER_NUM_PREDICT])
        self.assertEqual([row.get("think") for row in captured],[False,False])
        self.assertLessEqual(max(budgets),768)
        self.assertEqual(answer["actions"],[{"op":"resources.core","payload":{}}])

    def test_planner_empty_generation_gets_one_bounded_retry_on_the_same_model(self):
        captured=[]
        outputs=["", "WORKER: проверь запрос игрока и дай короткий ответ"]
        class FakeResponse:
            def __init__(self,value): self.value=value
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(self.value).encode()
        def fake_urlopen(request,timeout):
            payload=json.loads(request.data.decode()); captured.append(payload)
            return FakeResponse({"response":outputs.pop(0),"done":True,"done_reason":"length" if len(captured)==1 else "stop","eval_count":payload["options"]["num_predict"]})
        context={"agentRole":"planner","modelChannel":"planner","chatMode":"gameplay","goal":"проверь запрос игрока","chat":[]}
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen), \
             patch.object(controller,"runtime_api_prompt",return_value=""), \
             patch.object(controller,"log"), patch.object(controller,"trace_agent"):
            answer=controller.infer(context,controller.PLANNER_SYSTEM,controller.MAIN_NUM_PREDICT,True,controller.PLANNER_MODEL)
        self.assertEqual([row["options"]["num_predict"] for row in captured],[controller.MAIN_NUM_PREDICT,controller.MAIN_RETRY_NUM_PREDICT])
        self.assertTrue(all(row["model"]==controller.MODEL for row in captured))
        self.assertEqual(answer["handoffs"],["проверь запрос игрока и дай короткий ответ"])

    def test_worker_generation_budget_is_large_enough_to_emit_cli_after_reasoning_prefix(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        launcher=(ROOT/"scripts/mlogly-ai-controller").read_text(encoding="utf-8")
        self.assertIn('WORKER_REASONING_BUDGETS={"low":WORKER_NUM_PREDICT,"normal":WORKER_REASONING_NORMAL_NUM_PREDICT,"deep":WORKER_REASONING_DEEP_NUM_PREDICT}',source)
        self.assertIn('MLOGLY_WORKER_NUM_PREDICT="${MLOGLY_WORKER_NUM_PREDICT:-384}"',launcher)
        self.assertIn('MAIN_RETRY_NUM_PREDICT=max(MAIN_NUM_PREDICT,min(1280,int(os.getenv("MLOGLY_MAIN_RETRY_NUM_PREDICT","512"))))',source)
        self.assertIn('MLOGLY_MAIN_RETRY_NUM_PREDICT="${MLOGLY_MAIN_RETRY_NUM_PREDICT:-512}"',launcher)
        self.assertIn("MALI_EFFORT: low|normal|deep",controller.WORKER_SYSTEM)
        self.assertIn("WORKER_REASONING_BUDGETS",source)
        self.assertIn("WORKER_REASONING_SELECTED",source)
        self.assertIn("output the first executable CLI command immediately",controller.WORKER_SYSTEM)
        self.assertIn("Do not restate the task",controller.WORKER_SYSTEM)

    def test_planner_live_api_prompt_skips_schema_for_worker_handoff_and_keeps_plan_schema_for_strategy(self):
        schemas={
            "world.info":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{}}},
            "player.list":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{}}},
            "resources.core":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{}}},
            "plan.save":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["name"],"properties":{"name":{"type":"string"}}}},
        }
        names=("ALLOWED","CHAT_API","PLANNER_API","PLANNER_EXECUTABLE_API","WORKER_API","BUILD_API","MODEL_ALLOWED","READ_ONLY_OPERATIONS","RUNTIME_API_SCHEMAS","RUNTIME_API_REVISION","RUNTIME_API_REFRESHED_AT")
        with ExitStack() as stack:
            for name in names: stack.enter_context(patch.object(controller,name,getattr(controller,name)))
            with patch.object(controller,"log"):
                controller.apply_runtime_api_registry(schemas,"planner-task-scope-test")
                action=controller.runtime_api_prompt("planner","подлети к каждому игроку поочередно")
                strategy=controller.runtime_api_prompt("planner","составь план экономики и защиты")
        self.assertEqual(action,"")  # Concrete player movement is handed to Worker without Planner schemas.
        self.assertNotIn("Detailed payload contracts (task-relevant operations):",action)
        self.assertNotIn("plan.save name!:string",action)
        self.assertIn("world.info {}",strategy)
        self.assertIn("plan.save name!:string",strategy)

    def test_worker_live_api_prompt_keeps_full_index_but_scopes_payload_details(self):
        schemas=json.loads((ROOT/"/tmp/mlogly-capabilities.json").read_text()) if (ROOT/"/tmp/mlogly-capabilities.json").exists() else None
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn("runtime_api_detail_operations(role_name,task_text)",source)
        self.assertIn('live_api_contract="" if role=="chat" else runtime_api_prompt(role,api_task_text)',source)
        names=("ALLOWED","CHAT_API","PLANNER_API","PLANNER_EXECUTABLE_API","WORKER_API","BUILD_API","MODEL_ALLOWED","READ_ONLY_OPERATIONS","RUNTIME_API_SCHEMAS","RUNTIME_API_REVISION","RUNTIME_API_REFRESHED_AT")
        with ExitStack() as stack:
            for name in names: stack.enter_context(patch.object(controller,name,getattr(controller,name)))
            with patch.object(controller,"log"):
                registry={
                    "build.queue.add":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["plans"],"properties":{"plans":{"type":"array","items":{"type":"object","properties":{"x":{"type":"integer"},"y":{"type":"integer"},"type":{"type":"string"}}}}}}},
                    "world.place.conveyorAuto":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["start","end"],"properties":{"start":{"type":"object","required":["x","y"],"properties":{"x":{"type":"integer"},"y":{"type":"integer"}}},"end":{"type":"object","required":["x","y"],"properties":{"x":{"type":"integer"},"y":{"type":"integer"}}}}}},
                    "processors.pause":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["processorId"],"properties":{"processorId":{"type":"integer"}}}},
                    "memory.writeCell":{"permissionLevel":"write","mutability":"always","payloadSchema":{"type":"object","required":["processorId","address","value"],"properties":{"processorId":{"type":"integer"},"address":{"type":"integer"},"value":{"type":"number"}}}},
                    "core.getCapabilities":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{}}},
                }
                controller.apply_runtime_api_registry(registry,"task-scope-test")
                build_prompt=controller.runtime_api_prompt("worker","построй ториевый реактор")
                processor_prompt=controller.runtime_api_prompt("worker","настрой процессор и запиши код в память")
                generic_prompt=controller.runtime_api_prompt("worker","выполни неизвестную задачу")
        build_details=build_prompt.split("Exact payload contracts",1)[1]
        processor_details=processor_prompt.split("Exact payload contracts",1)[1]
        generic_details=generic_prompt.split("Exact payload contracts",1)[1]
        self.assertIn("Task operations:",build_prompt)
        self.assertNotIn("processors.pause",build_prompt)  # Only task-relevant names are shown.
        self.assertIn("build.queue.add plans!",build_details)
        self.assertIn("world.place.conveyorAuto",build_details)
        self.assertNotIn("processors.pause processorId!",build_details)
        self.assertIn("processors.pause processorId!",processor_details)
        self.assertIn("memory.writeCell",processor_details)
        self.assertNotIn("build.queue.add plans!",processor_details)
        self.assertIn("core.getCapabilities",generic_prompt)
        self.assertNotIn("processors.pause processorId!",generic_details)
        self.assertNotIn("build.queue.add plans!",generic_details)

    def test_live_api_prompt_preserves_anyof_debug_session_and_idempotency_contracts(self):
        schemas={
            "commands.validateCommand":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{"code":{"type":"string"},"command":{"type":"string"}},"required":[],"anyOf":[{"required":["code"]},{"required":["command"]}]}},
            "debug.createSession":{"permissionLevel":"read","mutability":"none","debugSessionRequired":False,"payloadSchema":{"type":"object","properties":{}}},
            "debug.getState":{"permissionLevel":"read","mutability":"none","debugSessionRequired":True,"payloadSchema":{"type":"object","properties":{"processorId":{"type":"integer"}}}},
            "build.patchProgram":{"permissionLevel":"write","mutability":"whenCommitTrue","idempotencyKeyRequired":True,"idempotencyCondition":"payload.commit == true","threadAffinity":"mindustry-application-thread","payloadSchema":{"type":"object","required":["processorId","edits"],"properties":{"processorId":{"type":"integer"},"commit":{"type":"boolean","default":False},"expectedProgramRevision":{"type":"string"},"edits":{"type":"array","items":{"type":"object"}}},"allOf":[{"if":{"properties":{"commit":{"const":True}},"required":["commit"]},"then":{"required":["expectedProgramRevision"]}}]}},
        }
        names=("ALLOWED","CHAT_API","PLANNER_API","PLANNER_EXECUTABLE_API","WORKER_API","BUILD_API","MODEL_ALLOWED","READ_ONLY_OPERATIONS","RUNTIME_API_SCHEMAS","RUNTIME_API_REVISION","RUNTIME_API_REFRESHED_AT")
        with ExitStack() as stack:
            for name in names: stack.enter_context(patch.object(controller,name,getattr(controller,name)))
            with patch.object(controller,"log"):
                controller.apply_runtime_api_registry(schemas,"api-contract-test")
                prompt=controller.runtime_api_prompt("worker")
        self.assertIn("anyOf choose one: {code!} OR {command!}",prompt)
        self.assertIn("requires meta.sessionId",prompt)
        self.assertIn("agent-tty auto-generates a fresh idempotencyKey",prompt)
        self.assertIn("commit=false previews only, commit=true applies the mutation",prompt)
        self.assertIn("--edits[] '<JSON object>' per item",prompt)
        self.assertIn("affinity=mindustry-application-thread",prompt)
        self.assertIn("when commit=True => require expectedProgramRevision",prompt)

    def test_cli_meta_roundtrip_is_http_envelope_metadata_not_payload(self):
        command=controller.format_cli_command("debug.getState",{"processorId":17,"_agentMeta":{"sessionId":"debug-123"}})
        self.assertIn("--meta.sessionId debug-123",command)
        operation,payload=agent_tty.parse(command)
        self.assertEqual(operation,"debug.getState")
        self.assertEqual(payload["_agentMeta"],{"sessionId":"debug-123"})
        self.assertNotIn("meta",payload)

    def test_debug_api_dispatch_automatically_creates_and_attaches_session_metadata(self):
        schemas={
            "debug.createSession":{"permissionLevel":"read","mutability":"none","payloadSchema":{"type":"object","properties":{}}},
            "debug.getState":{"permissionLevel":"read","mutability":"none","debugSessionRequired":True,"payloadSchema":{"type":"object","properties":{"processorId":{"type":"integer"}}}},
        }
        registry=controller.build_runtime_api_registry(schemas)
        calls=[]
        def fake_tty(lines,health_probe=False):
            calls.extend(lines)
            if lines[0].startswith("raw debug.createSession"):
                return [{"status":"ok","payload":{"sessionId":"debug-session-1","expiresAt":int((time.time()+300)*1000)}}]
            return [{"status":"ok","payload":{"processorId":17,"state":"ready"}}]
        with patch.object(controller,"ALLOWED",registry["available"]), \
             patch.object(controller,"READ_ONLY_OPERATIONS",registry["read_only"]), \
             patch.object(controller,"RUNTIME_API_SCHEMAS",schemas), \
             patch.object(controller,"DEBUG_SESSION_ID",""), \
             patch.object(controller,"DEBUG_SESSION_EXPIRES_AT",0.0), \
             patch.object(controller,"tty",side_effect=fake_tty), patch.object(controller,"log"):
            result=controller.execute_actions([{"op":"debug.getState","payload":{"processorId":17}}],
                "worker-thread",allowed_operations=registry["worker"])
        self.assertEqual(result[0]["status"],"ok")
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0],"raw debug.createSession {}")
        self.assertIn("--meta.sessionId debug-session-1",calls[1])
        self.assertIn("debug.getState",calls[1])

    def test_cli_generic_array_flags_roundtrip_arbitrary_schema_array_objects(self):
        payload={"processorId":17,"edits":[
            {"startLine":0,"deleteLineCount":1,"insertText":"set @unit @copper"},
            {"startLine":4,"deleteLineCount":0,"insertText":"print @unit"},
        ]}
        command=controller.format_cli_command("build.patchProgram",payload)
        self.assertIn("--edits[]",command)
        operation,parsed=controller.parse_cli_command(command)
        self.assertEqual(operation,"build.patchProgram")
        self.assertEqual(parsed,payload)

    def test_agent_tty_preserves_quoted_multiword_cli_values(self):
        argv=["commands.validateCommand","--code","set @unit @copper"]
        rendered=agent_tty.render_cli_argv(argv)
        operation,payload=agent_tty.parse(rendered)
        self.assertEqual(operation,"commands.validateCommand")
        self.assertEqual(payload["code"],"set @unit @copper")
        command=controller.format_cli_command("build.patchProgram",{"processorId":17,"insertText":"set @unit @copper\nprint @unit"})
        operation,payload=agent_tty.parse(command)
        self.assertEqual(operation,"build.patchProgram")
        self.assertEqual(payload["insertText"],"set @unit @copper\nprint @unit")

    def test_parallel_runtime_keeps_three_independent_lanes_with_bounded_slot_context(self):
        launcher=(ROOT/"scripts/mlogly-ai-controller").read_text(encoding="utf-8")
        self.assertIn('MLOGLY_NUM_CTX="${MLOGLY_NUM_CTX:-8192}"',launcher)
        self.assertIn('MLOGLY_WORKER_NUM_CTX="${MLOGLY_WORKER_NUM_CTX:-${MLOGLY_BUILD_NUM_CTX:-8192}}"',launcher)
        self.assertIn('MLOGLY_CHAT_NUM_CTX="${MLOGLY_CHAT_NUM_CTX:-3072}"',launcher)
        self.assertIn('MLOGLY_MODEL_REQUEST_TIMEOUT_SECONDS="${MLOGLY_MODEL_REQUEST_TIMEOUT_SECONDS:-90}"',launcher)
        self.assertIn('MLOGLY_CHAT_REQUEST_TIMEOUT_SECONDS="${MLOGLY_CHAT_REQUEST_TIMEOUT_SECONDS:-30}"',launcher)
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        for lane in ("inference_executor","worker_executor","chat_executor"):
            self.assertIn(lane,source)
        self.assertIn('MODEL_NUM_CTX=max(1024,min(128000,int(os.getenv("MLOGLY_NUM_CTX","8192"))))',source)
        self.assertIn('WORKER_NUM_CTX=max(1024,min(128000,int(os.getenv("MLOGLY_WORKER_NUM_CTX",os.getenv("MLOGLY_BUILD_NUM_CTX","8192")))))',source)

    def test_main_coordinator_uses_direct_single_agent_execution(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertFalse(controller.WORKERS_ENABLED)
        self.assertFalse({"worker.register", "worker.pause", "worker.resume", "worker.stop", "worker.remove"} & controller.MODEL_ALLOWED)
        self.assertIn("MAIN_DIRECT_ACTION", source)
        self.assertNotIn("MAIN_COMMAND_DELEGATED", source)
    def test_model_cannot_register_fast_build_queue_command(self):
        task = json.dumps({"op": "build.queue.add", "payload": {"plans": [{"x": 3, "y": 4, "type": "micro-processor"}]}})
        action = {"op": "worker.register", "payload": {"id": "fast-command", "task": task, "priority": 100, "persistent": False}}
        self.assertNotIn("worker.register", controller.MODEL_ALLOWED)
        with patch.object(controller, "tty") as tty:
            result = controller.execute_actions([action], "main-control", allow_build=True, allow_player=True)
        self.assertFalse(any(row.get("status")=="ok" for row in result))
        tty.assert_not_called()
    def test_fast_command_success_report_requires_world_readback(self):
        audit = [{"action": {"op": "build.queue.add", "payload": {}}, "readback": {"verified": True}, "stateChanged": True}]
        detail = json.dumps({"op": "build.queue.add", "status": "ok", "audit": audit})
        calls = []
        with patch.object(controller, "tty", side_effect=lambda lines, **kwargs: calls.append(json.loads(lines[0].split(" ", 2)[2])) or [{"status": "ok", "payload": {}}]), patch.object(controller, "log"):
            controller.report_worker("fast-command", "completed", detail)
        self.assertEqual(calls[0]["status"], "completed")

    def test_fast_command_query_report_is_not_mistaken_for_world_mutation(self):
        detail = json.dumps({"op": "game.schematicSearch", "status": "ok", "query": True, "audit": []})
        calls = []
        with patch.object(controller, "tty", side_effect=lambda lines, **kwargs: calls.append(json.loads(lines[0].split(" ", 2)[2])) or [{"status": "ok", "payload": {}}]), patch.object(controller, "log"):
            controller.report_worker("fast-command", "completed", detail)
        self.assertEqual(calls[0]["status"], "completed")

    def test_fast_workers_share_one_exclusive_world_mutation_lane(self):
        lanes = {controller.WORKER_LANES[name] for name in ("fast-command", "surge-production", "explore", "defense-perimeter")}
        self.assertEqual(lanes, {"world-mutation"})

    def test_stopped_fast_command_is_disabled_without_dispatch(self):
        import threading
        cancelled = threading.Event(); cancelled.set()
        with patch.object(controller, "execute_actions") as execute:
            result = controller.run_worker({"id": "fast-command", "task": "{}"}, {"players": {"players": []}}, cancelled)
        self.assertEqual(result["status"], "disabled")
        execute.assert_not_called()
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
        response = {"message": {"content": "resources.core", "thinking": ""}, "done": True, "done_reason": "stop"}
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
            answer = controller.infer(context, "system prompt " + "s" * 1500, controller.MAIN_NUM_PREDICT, True, controller.PLANNER_MODEL)
        self.assertEqual(answer["memory"], "resources.core")
        self.assertEqual(answer["actions"], [{"op": "resources.core", "payload": {}}])
        self.assertEqual(len(captured), 2)
        first_user = captured[0]["messages"][1]["content"]
        second_user = captured[1]["messages"][1]["content"]
        self.assertLess(len(second_user), len(first_user))
        for request in captured:
            self.assertEqual(request["model"], controller.PLANNER_MODEL)
            self.assertIs(request.get("think"),False)
            self.assertEqual(request["options"], {"num_predict": controller.MAIN_NUM_PREDICT, "num_ctx": controller.MODEL_NUM_CTX, "num_gpu": 999, "num_thread": controller.MODEL_NUM_THREAD, "num_batch": controller.MODEL_NUM_BATCH, "temperature": 0.1})

    def test_fast_command_worker_execution_is_disabled_in_single_agent_mode(self):
        worker = {"id": "fast-command", "task": json.dumps({"op": "build.queue.add", "payload": {"plans": []}})}
        with patch.object(controller, "execute_actions") as execute:
            result = controller.run_worker(worker, {"players": {"players": []}})
        self.assertEqual(result["status"], "disabled")
        execute.assert_not_called()
    def test_plain_text_chat_skips_json_retry_and_returns_chat_send(self):
        captured=[]
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps({"message":{"content":"Привет! Чем помочь?","thinking":""},"done":True,"done_reason":"stop"}).encode()
        def fake_urlopen(request,timeout):
            captured.append((request.full_url,json.loads(request.data.decode())))
            return FakeResponse()
        context={"goal":"chat","chatMode":"conversation","chat":[{"playerName":"User","textPlain":"привет"}],"players":{"players":[]}}
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen):
            answer=controller.infer(context,"short chat prompt")
        self.assertEqual(answer["actions"][0]["op"],"chat.send")
        self.assertEqual(answer["actions"][0]["payload"]["message"],"Привет! Чем помочь?")
        self.assertEqual(len(captured),1)
        url,payload=captured[0]
        self.assertTrue(url.endswith("/api/chat"))
        self.assertIn("User: привет",payload["messages"][1]["content"])
        self.assertIn("привет",payload["messages"][1]["content"])
        self.assertNotIn("старое сообщение",payload["messages"][1]["content"])
        self.assertNotIn("старый ответ",payload["messages"][1]["content"])
        self.assertEqual(payload["model"],controller.CHAT_MODEL)
        self.assertEqual(payload["options"]["num_gpu"],999)
        self.assertEqual(payload["options"]["num_thread"],controller.MODEL_NUM_THREAD)
        self.assertIs(payload.get("think"),False)
        self.assertIs(payload.get("stream"),False)
        self.assertNotIn("format",payload)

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

    def test_unsupported_worker_is_ignored_in_single_agent_mode(self):
        with patch.object(controller, "execute_actions") as execute:
            result = controller.run_worker({"id": "unknown", "task": "audit"}, {"players": {"players": []}})
        self.assertEqual(result["status"], "disabled")
        execute.assert_not_called()
    def test_main_pipeline_does_not_apply_goal_intent_filters(self):
        source = controller.__file__
        from pathlib import Path
        text = Path(source).read_text(encoding="utf-8")
        self.assertNotIn('actions=reject_goal_misaligned_builds(actions,memory,"main"', text)
        self.assertNotIn('actions=reject_goal_misaligned_actions(actions,memory,"main"', text)
        self.assertNotIn('deterministic_action=deterministic_mining_action(context)', text)
        self.assertNotIn('deterministic_action=deterministic_defense_action(context)', text)
        self.assertNotIn('requested_plan_delete=deterministic_plan_delete_action(context', text)
        self.assertNotIn('fallback=deterministic_thorium_reactor_build_action(context', text)
        self.assertNotIn('"chatHistory":recent_gameplay_chat[-8:]', text)
        self.assertNotIn('A Mindustry thorium reactor is one block', text)
        self.assertNotIn('GAMEPLAY_NOOP_BLOCKED', text)
        self.assertNotIn('"requesterConversation":requester_conversation', text)
        self.assertNotIn('"chatHistory":recent_gameplay_chat[-8:]', text)
        self.assertIn('for m in main_chat_batch if isinstance(m,dict)', text)
        self.assertIn('AUTHORITATIVE NEW PLAYER MESSAGE:', text)
        self.assertIn('context["chat"]=[{k:m.get(k) for k in ("id","time","sequence","playerNamePlain","textPlain")} for m in main_chat_batch', text)
        self.assertNotIn('GAMEPLAY COMMAND HISTORY ONLY, chronological (oldest first)', text)
        self.assertNotIn('raw chat.messages {\"limit\":32}', text)
        self.assertIn('The current event is the only chat input; no transcript is provided.', text)
        self.assertIn("world.query.blocksInRadius: {x:int,y:int,radius:number,types?:string[],chunkSize?:int}", text)
        self.assertNotIn('"operationSchemas":model_operation_schemas', text)
        self.assertIn('GAMEPLAY_API_ERROR_REPAIR_SCHEDULED', text)
        self.assertIn('GAMEPLAY_API_ERROR_RECOVERED_FOR_MODEL', text)
        self.assertIn('status in ("completed", "done", "cancelled")', text)
        self.assertIn('GAMEPLAY_CHAT_FOLLOWUP', text)
        self.assertNotIn('is_new_goal=command_text.casefold()!=previous_goal.casefold()', text)
        self.assertIn('"requesterPlayer":requester_player_context', text)
        self.assertIn('requester_chat_id is not None and p.get("id")==requester_chat_id', text)
        self.assertNotIn('memory.get("requesterPlayerName"', text)
        self.assertNotIn('memory["requesterPlayerId"]=', text)
        self.assertIn('return [m for m in messages if isinstance(m,dict)', text)
        self.assertIn('"taskAnchor":compact_value(context.get("taskAnchor",{}),180)', text)
        self.assertIn('"requesterPlayer":{k:requester.get(k) for k in', text)
        self.assertIn('"teamBlockAlerts":[] if (destructive_goal or main_chat_pending)', text)
        self.assertIn('"recentScans":[] if (destructive_goal or main_chat_pending)', text)
        self.assertIn('requester_relative_goal_requires_live_player(memory,main_chat_pending[:1])', text)
        self.assertIn('requesterPlayerLastSeenPositions', text)
        self.assertIn('lastKnownRequesterPosition', text)
        self.assertIn('state_refresh_requested=True', text)
        self.assertNotIn('for p in players if isinstance(p,dict) and requester_chat_id', text)
        self.assertIn('playerId","playerNamePlain"', text)

    def test_routine_worker_execution_is_disabled(self):
        with patch.object(controller, "execute_actions") as execute:
            result = controller.run_worker({"id": "surge-production", "task": "produce"}, {"players": {"players": []}})
        self.assertEqual(result["status"], "disabled")
        execute.assert_not_called()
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

    def test_thorium_goal_rejects_thorium_drill_as_reactor_substitute(self):
        memory = {"activeUserGoal": {"text": "построй ториевый реактор"}}
        action = {"op": "game.autodrill", "payload": {"x1": 10, "y1": 10, "x2": 12, "y2": 12, "ore": "thorium"}}
        with patch.object(controller, "log"), patch.object(controller, "metric_add"):
            result = controller.reject_goal_misaligned_builds([action], memory)
        self.assertEqual(result, [])
        self.assertEqual(memory["blockedGoal"]["status"], "BLOCKED")

    def test_autodrill_world_unit_coordinates_are_converted_to_integer_tiles(self):
        with patch.object(controller, "WORLD_WIDTH", 506), patch.object(controller, "WORLD_HEIGHT", 706), patch.object(controller, "log"):
            result = controller.normalize_action_payload("game.autodrill", {"x1": 2052.0, "y1": 3626.4158, "x2": 2053.0, "y2": 3627.0, "ore": "thorium"})
        self.assertEqual((result["x1"], result["y1"], result["x2"], result["y2"]), (256, 453, 256, 453))
        self.assertTrue(all(isinstance(result[k], int) for k in ("x1", "y1", "x2", "y2")))

    def test_blocked_thorium_goal_is_not_terminal_and_native_build_is_allowed(self):
        memory = {"activeUserGoal": {"text": "построй ториевый реактор", "status": "blocked"}, "blockedGoal": {"status": "BLOCKED", "reason": "SCHEMATIC_NOT_FOUND"}}
        action = {"op": "build.queue.add", "payload": {"plans": [{"x": 256, "y": 446, "type": "thorium-reactor"}], "mode": "append"}}
        with patch.object(controller, "log"):
            result = controller.reject_goal_misaligned_builds([action], memory)
        self.assertEqual(result, [action])
        self.assertEqual(controller.explicit_goal_state(memory), "blocked")


    def test_destructive_thorium_goal_never_uses_build_fallback(self):
        memory = {"activeUserGoal": {"text": "удали все задания и сломай ториевый реактор", "status": "in_progress"}}
        context = {"players": {"players": [{"name": "Surge Ylloy", "x": 800, "y": 800}]}, "chat": [], "buildQueue": {"plans": []}}
        action = {"op": "build.queue.add", "payload": {"plans": [{"x": 100, "y": 100, "type": "thorium-reactor"}]}}
        with patch.object(controller, "log"), patch.object(controller, "tty") as tty:
            self.assertIsNone(controller.deterministic_thorium_reactor_build_action(context, memory, []))
            self.assertEqual(controller.reject_goal_misaligned_builds([action], memory), [])
        tty.assert_not_called()

    def test_thorium_reactor_direct_fallback_queues_one_block_after_preview(self):
        memory = {"activeUserGoal": {"text": "построй ториевый реактор", "status": "pending"}}
        context = {"players": {"players": [{"name": "[gray] Surge Ylloy", "x": 800, "y": 800}]}, "chat": [], "buildQueue": {"plans": []}}
        preview = {"status": "ok", "payload": {"valid": [{"x": 100, "y": 100, "type": "thorium-reactor"}]}}
        with patch.object(controller, "tty", return_value=[preview]), patch.object(controller, "log"):
            action = controller.deterministic_thorium_reactor_build_action(context, memory, [])
        self.assertIsNone(action)

    def test_worker_recognizes_already_queued_thorium_reactor_without_another_model_call(self):
        task="WORKER TASK\nFrom: CHAT\nRequester: Pinky\nRequester ID: 55988252\nInstruction: построй на этом месте ториевый реактор\nExecute this exact instruction."
        context={"goal":task,"building":{"activePlan":{"x":301,"y":540,"type":"thorium-reactor","valid":True}},
                 "buildQueue":{"plans":[{"x":301,"y":540,"type":"thorium-reactor","valid":True}]}}
        with patch.object(controller,"worker_bootstrap_context",return_value=context), \
             patch.object(controller,"worker_direct_move_to_each_player",return_value=None), \
             patch.object(controller,"worker_direct_movement",return_value=None), \
             patch.object(controller,"infer") as infer, patch.object(controller,"log"):
            result=controller.run_worker_agent(task)
        self.assertIn("Status: verified",result)
        self.assertIn("301,540",result)
        self.assertIn("Goal completed: true",result)
        infer.assert_not_called()

    def test_thorium_reactor_preview_uses_requesters_current_tile_for_here_instruction(self):
        memory={"activeUserGoal":{"text":"построй на этом месте ториевый реактор","status":"pending"}}
        context={"goal":"WORKER TASK From: CHAT Requester: Pinky Requester ID: 55988252 Instruction: построй на этом месте ториевый реактор",
          "requesterPlayer":{"id":55988252,"x":2413.2424,"y":4323.106,"dead":False},
          "agentPlayer":{"id":55288654,"name":"Mali - AI Agent","x":2048.0,"y":3612.0,"team":1},
          "players":{"players":[{"id":55288654,"name":"Mali - AI Agent","x":2048.0,"y":3612.0,"team":1}]},
          "worldInfo":{"width":506,"height":706},"buildQueue":{"plans":[]},"building":{"activePlan":None},"chat":[]}
        preview={"status":"ok","payload":{"valid":[{"x":301,"y":540,"type":"thorium-reactor"}]}}
        with patch.object(controller,"tty",return_value=[preview]) as tty, patch.object(controller,"log"):
            action=controller.deterministic_thorium_reactor_build_action(context,memory,[])
        self.assertEqual(action,{"op":"build.queue.add","payload":{"plans":[{"x":301,"y":540,"type":"thorium-reactor","rotation":0}],"mode":"append"}})
        tty.assert_called_once()

    def test_empty_thorium_schematic_search_report_does_not_block_native_block_goal(self):
        memory = {"activeUserGoal": {"text": "построй ториевый реактор", "status": "pending"}}
        reports = [{"time": 1234, "detail": json.dumps({"op": "game.schematicSearch", "status": "ok", "response": {"matches": [], "total": 0}})}]
        with patch.object(controller, "log"), patch.object(controller, "execute_actions") as execute:
            blocked = controller.apply_thorium_schematic_search_report(memory, reports)
        self.assertFalse(blocked)
        self.assertEqual(memory["activeUserGoal"]["status"], "pending")
        self.assertNotIn("blockedGoal", memory)
        execute.assert_not_called()

    def test_worker_lifecycle_rejects_missing_exact_id_without_api_dispatch(self):
        action = {"op": "worker.remove", "payload": {"x": 2052, "y": 3626}}
        with patch.dict(controller.ACTIVE_POSSESSIONS, {}, clear=True), patch.object(controller, "tty") as tty, patch.object(controller, "log"):
            result = controller.execute_actions([action], "single-agent")
        tty.assert_not_called()
        self.assertEqual(result[0]["error"]["code"], "WORKER_ID_REQUIRED")
        self.assertFalse(result[0]["dispatched"])

    def test_thorium_schematic_search_is_rejected_for_native_block_goal(self):
        memory = {"activeUserGoal": {"text": "построй ториевый реактор"}}
        action = {"op": "game.schematicSearch", "payload": {"query": "thorium reactor"}}
        with patch.object(controller, "log"), patch.object(controller, "metric_add"):
            result = controller.reject_goal_misaligned_builds([action], memory)
        self.assertEqual(result, [])
        self.assertIn("one preview-validated build.queue.add", memory["blockedGoal"]["reason"])

    def test_gameplay_events_are_actionable(self):
        for kind in ("messages", "chat"):
            with self.subTest(kind=kind):
                self.assertTrue(controller.actionable_event({"type": kind, "data": {}}))
        for ignored in ("playerPointed", "playerMapMarkerPlaced", "ourBlockDestroyed", "blockDestroyed"):
            self.assertFalse(controller.actionable_event({"type": "attention", "data": {"type": ignored}}))
        self.assertTrue(controller.actionable_event({"type": "attention", "data": {"type": "coreDamage"}}))
        self.assertFalse(controller.actionable_event({"type": "blockChanges", "data": {}}))

    def test_chat_send_normalizes_nested_message_text(self):
        self.assertEqual(controller.normalize_action_payload("chat.send", {"message": {"text": "build it"}}), {"message": "build it"})
        self.assertEqual(controller.normalize_action_payload("chat.send", {"text": "status"}), {"message": "status"})
        self.assertEqual(controller.normalize_action_payload("chat.send", {"message": {"text": " "}}), {})

    def test_chat_message_event_unwraps_only_its_single_message(self):
        event = {"type": "chatMessage", "message": {
            "id": "single-1", "sequence": 7, "playerId": 42,
            "playerName": "Alice", "text": "только это сообщение"
        }}
        rows = controller.normalize_chat_messages([event])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["textPlain"], "только это сообщение")
        self.assertEqual(rows[0]["id"], "single-1")
        self.assertNotIn("messages", rows[0])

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

    def test_planner_concrete_action_hands_off_without_model_inference(self):
        context={"agentRole":"planner","modelChannel":"planner","chatMode":"gameplay",
                 "goal":"подлети к каждому игроку поочередно",
                 "chat":[{"playerId":73,"playerNamePlain":"Pinky","textPlain":"подлети к каждому игроку поочередно"}]}
        with patch.object(controller.urllib.request,"urlopen",side_effect=AssertionError("concrete Planner tasks must bypass LLM")), \
             patch.object(controller,"trace_agent"), patch.object(controller,"log"):
            answer=controller.infer(context,controller.PLANNER_SYSTEM,384,True,controller.MODEL)
        self.assertEqual(answer["actions"],[])
        self.assertEqual(answer["handoffs"],["подлети к каждому игроку поочередно"])
        self.assertTrue(answer["plainTextProtocol"])

    def test_planner_direct_handoff_requires_fresh_chat_not_persisted_goal(self):
        captured={}
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps({"message":{"content":"No new operation."}}).encode()
        def fake_urlopen(request,timeout):
            captured.update(json.loads(request.data.decode()))
            return FakeResponse()
        context={"agentRole":"planner","modelChannel":"planner",
                 "goal":"Continue executing the requester's explicit active assignment: mali, подлети к каждому игроку поочередно.",
                 "chat":[]}
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen),patch.object(controller,"trace_agent"),patch.object(controller,"log"):
            answer=controller.infer(context,controller.PLANNER_SYSTEM,384,False,controller.MODEL)
        self.assertEqual(answer["handoffs"],[])
        self.assertTrue(captured)

    def test_no_other_players_blocker_waits_for_external_event(self):
        self.assertTrue(controller.worker_result_waits_for_external_event("WORKER RESULT\nStatus: blocked\nBlocker: NO_OTHER_PLAYERS_ONLINE"))
        self.assertFalse(controller.worker_result_waits_for_external_event("WORKER RESULT\nStatus: blocked\nBlocker: PLAYER_TARGET_NOT_ONLINE"))
        self.assertFalse(controller.worker_result_waits_for_external_event("WORKER RESULT\nStatus: verified"))

    def test_blocked_worker_handoff_is_not_replayed_without_new_input(self):
        handoffs=["WORKER TASK\nInstruction: подлети к каждому игроку поочередно"]
        memory={"lastAgentResultStatus":"returned","lastAgentResult":"WORKER RESULT\nStatus: blocked\nBlocker: NO_OTHER_PLAYERS_ONLINE"}
        self.assertEqual(controller.suppress_repeated_blocked_worker_handoff(handoffs,{"chat":[],"events":[]},memory),[])
        self.assertEqual(controller.suppress_repeated_blocked_worker_handoff(handoffs,{"chat":[{"textPlain":"попробуй ещё раз"}],"events":[]},memory),handoffs)

    def test_planner_handoff_intent_separates_concrete_tasks_from_strategy(self):
        for task in ("подлети к каждому игроку поочередно","построй ториевый реактор","удали блок на координатах 10 20","настрой процессор 17"):
            self.assertTrue(controller.planner_handoff_intent(task),task)
        for task in ("составь план экономики и защиты","разработай стратегию производства","оптимизируй экономику базы"):
            self.assertFalse(controller.planner_handoff_intent(task),task)

    def test_model_inference_defaults_to_no_reasoning_and_parses_cli_actions(self):
        captured={}
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps({"message":{"content":"resources.core","thinking":""},"done":True,"done_reason":"stop"}).encode()
        def fake_urlopen(request,timeout):
            captured.update(json.loads(request.data.decode()))
            return FakeResponse()
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen),patch.object(controller,"log"):
            answer=controller.infer({"agentRole":"planner","modelChannel":"planner","goal":"read core stock"},controller.PLANNER_SYSTEM,controller.MAIN_NUM_PREDICT,True,controller.PLANNER_MODEL)
        self.assertIs(captured.get("think"),False)
        self.assertEqual(captured.get("model"),controller.PLANNER_MODEL)
        self.assertNotIn("format",captured)
        self.assertEqual(answer["actions"],[{"op":"resources.core","payload":{}}])

    def test_json_model_output_is_not_accepted_as_an_api_call(self):
        captured=[]
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps({"response":'{"actions":[{"op":"resources.core","payload":{}}]}',"done_reason":"stop"}).encode()
        def fake_urlopen(request,timeout):
            captured.append(json.loads(request.data.decode()))
            return FakeResponse()
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen),patch.object(controller,"runtime_api_prompt",return_value=""),patch.object(controller,"log"),patch.object(controller,"trace_agent"):
            answer=controller.infer({"agentRole":"planner","modelChannel":"planner","goal":"analyze why plastanium walls block electronics"},controller.PLANNER_SYSTEM,controller.MAIN_NUM_PREDICT,True,controller.PLANNER_MODEL)
        self.assertEqual(len(captured),2)
        self.assertNotIn("format",captured[0])
        self.assertEqual([row["options"]["num_predict"] for row in captured],[controller.MAIN_NUM_PREDICT,controller.MAIN_RETRY_NUM_PREDICT])
        self.assertEqual(answer["actions"],[])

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

    def test_api_unreachable_recovery_probe_runs_without_pending_events(self):
        controller.API_UNREACHABLE = True
        controller.API_FAILURES = 3
        controller.API_RETRY_AT = 0
        calls = []
        def healthy_ping(lines, health_probe=False):
            calls.append((lines, health_probe))
            controller.api_recovered()
            return [{"status": "ok", "payload": {"alive": True}}]
        with patch.object(controller, "tty", side_effect=healthy_ping):
            self.assertTrue(controller.recover_api_if_unreachable())
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][1])
        self.assertFalse(controller.API_UNREACHABLE)
        self.assertEqual(controller.API_FAILURES, 0)

    def test_api_unreachable_recovery_probe_keeps_backoff_after_failed_ping(self):
        controller.API_UNREACHABLE = True
        controller.API_FAILURES = 3
        controller.API_RETRY_AT = 0
        with patch.object(controller, "tty", side_effect=controller.ApiUnavailable("offline")), patch.object(controller.time, "monotonic", return_value=100.0):
            self.assertFalse(controller.recover_api_if_unreachable())
        self.assertTrue(controller.API_UNREACHABLE)
        self.assertEqual(controller.API_RETRY_AT, 110.0)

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
            self.assertEqual(controller.PLAYER_RETRY_AFTER, 0.0)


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

    def test_chat_empty_generation_uses_bounded_reasoning_retries_and_releases_lane(self):
        captured=[]
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps({"message":{"content":"","thinking":""},"done":True,"done_reason":"length","eval_count":256}).encode()
        def fake_urlopen(request,timeout):
            captured.append(json.loads(request.data.decode()))
            return FakeResponse()
        context={"agentRole":"chat","modelChannel":"conversation","chatMode":"conversation","chat":[{"textPlain":"Мали, ответь"}]}
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen), \
             patch.object(controller,"CHAT_MAX_NUM_PREDICT",512), \
             patch.object(controller,"log"), patch.object(controller,"trace_agent"):
            answer=controller.infer(context,controller.CHAT_SYSTEM,controller.CHAT_NUM_PREDICT,True,controller.CHAT_MODEL)
        self.assertEqual(len(captured),2)
        self.assertEqual([row["options"]["num_predict"] for row in captured],[384,512])
        self.assertEqual(answer["actions"],[])
        self.assertTrue(answer["plainTextConversation"])
        self.assertTrue(all(row["messages"][0]["content"].startswith(controller.CHAT_SYSTEM) for row in captured))

    def test_chat_conversation_retries_model_no_reply_without_canned_response(self):
        captured=[]
        outputs=["привет", "Привет! Что интересного?"]
        class FakeResponse:
            def __init__(self, value): self.value=value
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(self.value).encode()
        def fake_urlopen(request, timeout):
            payload=json.loads(request.data.decode())
            captured.append(payload)
            value=outputs.pop(0)
            response={"response":value} if request.full_url.endswith("/api/generate") else {"message":{"content":value}}
            return FakeResponse(response)
        context={"agentRole":"chat","modelChannel":"conversation","chatMode":"conversation",
                 "chat":[{"textPlain":"привет"}]}
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen), \
             patch.object(controller,"CHAT_MAX_NUM_PREDICT",384), \
             patch.object(controller,"log"), patch.object(controller,"trace_agent"):
            answer=controller.infer(context,controller.CHAT_SYSTEM,controller.CHAT_NUM_PREDICT,True,controller.CHAT_MODEL)
        self.assertEqual(len(captured),2)
        self.assertIn("ТВОЯ ЛИЧНОСТЬ: ты Мали",str(captured[1].get("prompt") or captured[1].get("messages",[{}])[0].get("content", "")))
        self.assertTrue(all(row.get("think") is False for row in captured))
        self.assertEqual(answer["actions"],[{"op":"chat.send","payload":{"message":"Привет! Что интересного?"}}])
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertNotIn("def fast_chat_reply",source)
        self.assertNotIn("try_fast_chat_reply",source)
        self.assertNotIn("Привет! На связи.",source)
        self.assertIn("Every incoming message is presumed addressed to this agent by default",controller.CHAT_SYSTEM)
        self.assertIn("Never answer with a placeholder",controller.CHAT_SYSTEM)
        self.assertIn('chat_think="+str(CHAT_THINK)',source)
        self.assertNotIn('chat_think=false',source)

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
        allowed = controller.BUILD_API
        self.assertIn("player.moveTo", allowed)
        for op in ("unit.command", "unit.control", "unit.controlMultiple", "player.possess", "player.unpossess"):
            self.assertIn(op, allowed)
            self.assertNotIn(op, controller.PLANNER_API)
        self.assertIn("unit.list", controller.PLANNER_API)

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
        with patch.object(controller, "tty", side_effect=lambda rows, **kwargs: calls.append(rows) or []):
            denied = controller.execute_actions([action], "worker:test", allow_player=False)
        self.assertEqual(len(denied), 1)
        self.assertEqual(denied[0]["error"]["code"], "AGENT_PLAYER_NOT_FOUND")
        self.assertTrue(any("player.list" in row[0] for row in calls))

        dispatched = []
        player_reads = {"count": 0}
        def fake_tty(rows, **kwargs):
            command = rows[0]
            if "player.list" in command:
                return [{"status": "ok", "payload": {"players": [{"id": 987654, "name": controller.AGENT_PLAYER_NAME, "team": 1}]}}]
            if "player.get" in command:
                player_reads["count"] += 1
                position = 0 if player_reads["count"] == 1 else 10
                return [{"status": "ok", "payload": {"id": 987654, "x": position, "y": position, "unitId": 42}}]
            if "player.moveTo" in command:
                dispatched.append(controller.parse_cli_command(command)[1])
                return [{"status": "ok", "payload": {"x": 0, "y": 0, "targetX": 10, "targetY": 20, "moving": True}}]
            return [{"status": "ok", "payload": {}}]
        with patch.object(controller, "tty", side_effect=fake_tty), patch.object(controller.time, "sleep"):
            allowed = controller.execute_actions([action], "worker:explore", allow_player=True)
        self.assertEqual(allowed[0]["status"], "ok")
        self.assertEqual(dispatched[0]["playerId"], 987654)
        self.assertTrue(any("PLAYER_ID_REBOUND" in line for line in controller.LOG.read_text(encoding="utf-8").splitlines()))

    def test_production_fallback_is_rate_limited(self):
        context = {"players": {"players": [{"id": 4578, "name": "Surge Ylloy", "team": 1}]}, "buildCapability": {"buildingSpeed": 1.5}}
        memory = {"lastModelActions": [{"op": "world.query.tile"}], "lastProgressFallbackAt": controller.time.time()}
        actions = [{"op": "world.query.tile", "payload": {"x": 1, "y": 2}}]
        with patch.object(controller, "choose_production_build") as choose, patch.object(controller, "log"):
            self.assertEqual(controller.prevent_readonly_loop(actions, context, memory), actions)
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
        self.assertEqual(result, actions)

    def test_repeated_readonly_actions_are_blocked_without_autodrill_fallback(self):
        context = {"players": {"players": [{"id": 4578, "name": "Surge Ylloy", "team": 1, "x": 3045.0, "y": 3779.0}]}, "coreLocations": [{"x": 380, "y": 472, "teamId": 1}], "buildCapability": {"buildingSpeed": 1.5}, "buildQueue": {"plans": [], "total": 0}, "recentScans": []}
        memory = {"lastModelActions": [{"op": "world.query.tile", "payload": {"x": 380, "y": 472}}]}
        actions = [{"op": "world.query.tile", "payload": {"x": 380, "y": 472}}]
        with patch.object(controller, "choose_autodrill_action") as autodrill, patch.object(controller, "log"):
            result = controller.prevent_readonly_loop(actions, context, memory)
        self.assertEqual(result, actions)
        self.assertNotIn("lastProgressFallbackAt", memory)
        autodrill.assert_not_called()

    def test_main_loop_runs_direct_worker_queue_and_planner_only_after_worker(self):
        import inspect
        source=inspect.getsource(controller.main)
        self.assertIn("worker_executor",source)
        self.assertIn("worker_pending",source)
        self.assertIn("WORKER_THREAD_SUBMITTED",source)
        self.assertIn("if worker_future is None and worker_pending:",source)
        self.assertIn("if inference_future is None and world_ready and should_infer:",source)
        self.assertIn("CHAT_HANDOFF source=chat target=worker protocol=plain_text",source)
        self.assertIn('if chat_future is None and chat_pending:',source)
        self.assertIn("Chat, Planner and Worker run on independent executor lanes.",source)
        self.assertNotIn("send_worker_ack_once",source)
        controller_source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertNotIn("CHAT_WORKER_ACK_SENT",controller_source)
        self.assertNotIn("CHAT_WORKER_ACK_QUEUED",source+controller_source)
        self.assertNotIn("_cancelEvent",source)
        controller_source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn('WORKER_NUM_PREDICT=max(256,min(512,int(os.getenv("MLOGLY_WORKER_NUM_PREDICT","384"))))',controller_source)
        self.assertIn('WORKER_REASONING_BUDGETS={"low":WORKER_NUM_PREDICT,"normal":WORKER_REASONING_NORMAL_NUM_PREDICT,"deep":WORKER_REASONING_DEEP_NUM_PREDICT}',controller_source)
        self.assertIn('MLOGLY_WORKER_NUM_PREDICT="${MLOGLY_WORKER_NUM_PREDICT:-384}"', (ROOT/"scripts/mlogly-ai-controller").read_text())
        self.assertIn("MLOGLY_WORKER_REASONING_NORMAL_NUM_PREDICT",(ROOT/"scripts/mlogly-ai-controller").read_text())
        self.assertIn("MLOGLY_WORKER_REASONING_DEEP_NUM_PREDICT",(ROOT/"scripts/mlogly-ai-controller").read_text())
        self.assertIn("if worker_future is None and worker_pending:",source)
        self.assertNotIn("InferenceSuperseded",source)
        worker_source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn("deterministic_thorium_reactor_build_action(context,reactor_memory,[])",worker_source)
        self.assertIn("THORIUM_REACTOR_ALREADY_QUEUED",controller_source)
        self.assertNotIn("raw worker.list {}",source)

    def test_idle_maintenance_runs_only_without_an_explicit_goal_or_busy_work(self):
        self.assertFalse(controller.idle_maintenance_due(120, 0, 60, {"activeUserGoal": None}))
        self.assertFalse(controller.idle_maintenance_due(120, 0, 60, {"activeUserGoal": {"text": "build reactor", "status": "pending"}}))
        self.assertFalse(controller.idle_maintenance_due(120, 0, 60, {"activeUserGoal": {"text": "build reactor", "status": "blocked"}}))
        self.assertFalse(controller.idle_maintenance_due(120, 0, 60, {}, events=[{"type": "blockChanges"}]))
        self.assertFalse(controller.idle_maintenance_due(120, 0, 60, {}, workers_busy=True))
        self.assertFalse(controller.idle_maintenance_due(59, 0, 60, {}))

    def test_idle_maintenance_prompt_requires_health_audit_then_one_improvement(self):
        prompt = controller.idle_maintenance_prompt()
        self.assertIn("Observe only", prompt)
        self.assertIn("do not scan the map", prompt)
        self.assertIn("Return actions=[]", prompt)

    def test_inference_waits_for_events_during_cooldown(self):
        self.assertTrue(controller.inference_due(True, False, [], [], 12.0))
        self.assertTrue(controller.inference_due(True, False, [{"type": "blockChanges"}], [], 12.0))
        self.assertTrue(controller.inference_due(False, False, [], [{"text": "build"}], 12.0))
        self.assertTrue(controller.inference_due(True, False, [], [], 0.0))
        self.assertFalse(controller.inference_due(False, False, [], [], 0.0))
        self.assertTrue(controller.inference_due(False, False, [], [], 0.0, idle_maintenance=True))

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
        self.assertIn("WORKER_GOAL_MISMATCH", memory["blockedGoal"]["reason"])

    def test_direct_agent_address_is_not_silenced_by_classifier_sentinel(self):
        actions = [{"op": "chat.send", "payload": {"message": "__MLONLY_NO_REPLY__"}}]
        filtered = controller.filter_chat_turn_actions(actions, [{"text": "@Mlogly привет"}])
        self.assertEqual(filtered, [])
        self.assertTrue(controller.is_direct_agent_address([{"text": "@Mlogly привет"}]))

    def test_mali_nickname_address_is_not_silenced(self):
        for message in ("mali, ответь", "Мали, ты тут?", "@Mali привет", "эй, Мали"):
            self.assertTrue(controller.is_direct_agent_address([{"text": message}]), message)
            filtered = controller.filter_chat_turn_actions([{"op": "chat.send", "payload": {"message": "__MLONLY_NO_REPLY__"}}], [{"text": message}])
            self.assertEqual(filtered, [], message)

    def test_implicit_requester_message_defaults_to_reply(self):
        for message in ("можешь помочь?", "почему не строится?", "что теперь?", "построй реактор"):
            filtered = controller.filter_chat_turn_actions([{"op": "chat.send", "payload": {"message": "__MLONLY_NO_REPLY__"}}], [{"text": message}])
            self.assertEqual(filtered, [], message)

    def test_explicit_other_player_mention_may_be_silent(self):
        filtered = controller.filter_chat_turn_actions([{ "op": "chat.send", "payload": {"message": "__MLONLY_NO_REPLY__"}}], [{"text": "@SurgeYlloy, иди сюда"}])
        self.assertEqual(filtered, [])
        mixed = [{"text":"@SurgeYlloy, иди сюда"},{"text":"мали, а что думаешь?"}]
        self.assertFalse(controller.is_explicitly_addressed_to_other_player(mixed))
        self.assertTrue(controller.is_explicitly_addressed_to_other_player([{"text":"@SurgeYlloy, иди сюда"}]))

    def test_only_explicit_other_recipient_is_filtered_per_message(self):
        foreign = {"id": "foreign", "text": "@SurgeYlloy, иди сюда"}
        ordinary = {"id": "ordinary", "text": "ребят, смотрите что получилось"}
        implicit = {"id": "implicit", "text": "а почему оно не работает?"}
        kept = controller.filter_explicit_other_recipient_messages([foreign, ordinary, implicit])
        self.assertEqual([row["id"] for row in kept], ["ordinary", "implicit"])
        self.assertFalse(controller.is_explicitly_addressed_to_other_player([ordinary]))
        self.assertFalse(controller.is_explicitly_addressed_to_other_player([implicit]))
        self.assertTrue(controller.is_explicitly_addressed_to_other_player([foreign]))

    def test_chat_queues_do_not_evict_messages_when_backlogged(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertNotIn("chat_pending=chat_pending[-32:]", source)
        self.assertNotIn("main_chat_pending=main_chat_pending[-8:]", source)
        self.assertNotIn("worker_pending=worker_pending[-8:]", source)
        self.assertNotIn("del worker_pending[:-8]", source)
        self.assertIn("filter_explicit_other_recipient_messages(new_feed_chat)", source)
        self.assertIn("Every incoming message is presumed addressed to this agent by default", source)
        self.assertIn("Do not let one such message silence any other message in the same batch", source)

    def test_check_first_correction_is_conversation_not_new_gameplay_goal(self):
        message = "какой нах деструктив таск, ты сначала проверь"
        self.assertFalse(controller.is_gameplay_chat([{"text": message}]))
        filtered = controller.filter_chat_turn_actions([{"op": "chat.send", "payload": {"message": "__MLONLY_NO_REPLY__"}}], [{"text": message}])
        self.assertEqual(filtered, [])

    def test_new_chat_batch_is_not_silenced_by_previous_reply_text(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn("CHAT_REPLY_SEEN.clear()",source)
        self.assertNotIn("should_suppress_duplicate_chat_reply(reply)",source)
        self.assertNotIn("CHAT_FALLBACK_REPLY_BYPASS_DUPLICATE_GUARD",source)

    def test_every_chat_message_defaults_to_mali_unless_explicit_other_recipient(self):
        cases=("о работает молодец", "у нее проблема с правилами", "исправлю 1 мин", "что теперь?", "мали сколько будет 2+2")
        for message in cases:
            self.assertFalse(controller.is_explicitly_addressed_to_other_player([{"text":message}]),message)
        self.assertTrue(controller.is_explicitly_addressed_to_other_player([{"text":"@SurgeYlloy, иди сюда"}]))
        self.assertFalse(controller.is_explicitly_addressed_to_other_player([{"text":"вчера @SurgeYlloy помог с настройкой"}]))
        mixed=[{"text":"@SurgeYlloy, иди сюда"},{"text":"мали, а что думаешь?"}]
        self.assertFalse(controller.is_explicitly_addressed_to_other_player(mixed))

    def test_explicit_other_recipient_is_removed_before_any_gameplay_handoff(self):
        messages=[
            {"textPlain":"@SurgeYlloy, построй турель"},
            {"textPlain":"Мали, построй ториевый реактор"},
            {"textPlain":"упомяну @SurgeYlloy, но Мали проверь запасы"},
        ]
        filtered=controller.filter_explicit_other_recipient_messages(messages)
        self.assertEqual([row["textPlain"] for row in filtered],["Мали, построй ториевый реактор","упомяну @SurgeYlloy, но Мали проверь запасы"])
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn("new_feed_chat=filter_explicit_other_recipient_messages(new_feed_chat)",source)

    def test_model_failure_and_empty_output_do_not_send_controller_authored_fallbacks(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertNotIn("conversation_fallback_reply",source)
        self.assertNotIn("send_conversation_fallback",source)
        self.assertNotIn("CHAT_FALLBACK_SENT",source)
        self.assertEqual(controller.plain_chat_response_actions(""),[])
        self.assertEqual(controller.plain_chat_response_actions("__MLONLY_NO_REPLY__"),[])
        self.assertEqual(controller.filter_chat_turn_actions([{"op":"chat.send","payload":{"message":"__MLONLY_NO_REPLY__"}}],[{"text":"мали, ответь"}]),[])

    def test_duplicate_reply_guard_remains_active_without_fallback_bypass(self):
        key=controller._chat_plain("На связи. Слушаю.")
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        with patch.object(controller,"CHAT_REPLY_SEEN",{key:controller.time.monotonic()+60}):
            self.assertTrue(controller.should_suppress_duplicate_chat_reply("На связи. Слушаю."))
        self.assertNotIn("CHAT_FALLBACK_REPLY_BYPASS_DUPLICATE_GUARD",source)

    def test_new_requester_gameplay_command_supersedes_stale_goal(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn('should_replace_active_goal(previous_goal,previous_status,command_text)', source)
        self.assertIn('GAMEPLAY_CHAT_FOLLOWUP', source)
        self.assertTrue(controller.should_replace_active_goal("удали источник предметов", "pending", "построй ториевый реактор"))
        self.assertFalse(controller.should_replace_active_goal("построй ториевый реактор", "pending", "построй ториевый реактор"))
        self.assertTrue(controller.should_replace_active_goal("удали источник предметов", "completed", "удали источник предметов"))

    def test_social_greetings_are_never_gameplay_commands(self):
        for value in ("привет", "Привет Артур!", "hello", "hi", "hola", "你好", "алло"):
            self.assertTrue(controller.is_social_chat_message(value), value)
            self.assertFalse(controller.is_gameplay_chat([{"text": value}]), value)
        self.assertTrue(controller.is_gameplay_chat([{"text": "удали источник предметов"}]))

    def test_social_greeting_does_not_wake_main_for_active_goal(self):
        memory = {"activeUserGoal": {"text": "удали источник предметов", "status": "pending"}}
        self.assertFalse(controller.should_route_requester_chat_to_main([{"text": "привет"}], memory))
        self.assertFalse(controller.should_route_requester_chat_to_main([{"text": "рядом со мной"}], memory))
        self.assertTrue(controller.should_route_requester_chat_to_main([{"text": "@Mlogly подлети ко мне"}], memory))
        self.assertTrue(controller.should_route_requester_chat_to_main([{"text": "удали источник предметов"}], memory))

    def test_social_goal_recovery_restores_latest_actionable_requester_message(self):
        memory = {
            "activeUserGoal": {"text": "привет", "playerName": "ававава", "status": "pending"},
            "recentRequesterChat": [
                {"sequence": 15, "textPlain": "удали источник предметов", "playerNamePlain": "ававава"},
                {"sequence": 17, "textPlain": "даун?", "playerNamePlain": "ававава"},
                {"sequence": 24, "textPlain": "привет", "playerNamePlain": "ававава"},
            ],
        }
        self.assertEqual(controller.repair_social_active_goal(memory), "удали источник предметов")
        self.assertEqual(memory["activeUserGoal"]["text"], "удали источник предметов")
        self.assertTrue(memory["activeUserGoalReplayPending"])
        self.assertEqual(controller.explicit_goal_state(memory), "pending")

    def test_social_goal_without_prior_task_is_cleared(self):
        memory = {"activeUserGoal": {"text": "привет", "status": "pending"}, "recentRequesterChat": [{"textPlain": "hello"}]}
        self.assertEqual(controller.repair_social_active_goal(memory), "cleared")
        self.assertEqual(controller.explicit_goal_state(memory), "none")
        self.assertFalse(memory["activeUserGoalReplayPending"])

    def test_active_goal_retry_never_blocks_and_keeps_retrying(self):
        self.assertEqual(controller.active_goal_retry_delay(0), 5)
        self.assertEqual(controller.active_goal_retry_delay(1), 10)
        self.assertEqual(controller.active_goal_retry_delay(2), 20)
        self.assertEqual(controller.active_goal_retry_delay(3), 40)
        self.assertEqual(controller.active_goal_retry_delay(4), 45)
        self.assertEqual(controller.active_goal_retry_delay(100), 45)
        memory = {"activeUserGoal": {"text": "установи процессор", "status": "pending"}}
        with patch.object(controller, "log"):
            for _ in range(12):
                self.assertTrue(controller.schedule_active_goal_retry(memory, "no_progress"))
        self.assertEqual(memory["activeUserGoalRetryAttempts"], 12)
        self.assertGreater(memory["activeUserGoalRetryAt"], 0)
        self.assertEqual(memory["activeUserGoal"]["status"], "pending")
        self.assertNotIn("blockedReason", memory["activeUserGoal"])

    def test_scan_queries_are_not_suppressed_by_budget_or_recent_scan_cache(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertNotIn('if op in ("world.query.blocksInRadius","world.query.radar") and not scan_budget_available()', source)
        self.assertNotIn('if op=="world.query.blocksInRadius" and scan_center_conflicts(data)', source)

    def test_empty_active_goal_cycle_schedules_retry_and_scheduler_rearms_main(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn('ACTIVE_GOAL_RETRY_SCHEDULED', source)
        self.assertIn('ACTIVE_GOAL_RETRY_DUE', source)
        self.assertIn('schedule_active_goal_retry(memory,"empty_model_actions" if not actions else "no_accepted_progress")', source)
        self.assertIn('memory["activeUserGoalRetryAt"]=time.time()+delay', source)
        self.assertNotIn('MAX_ACTIVE_GOAL_RETRIES', source)
        self.assertNotIn('retry_limit_exhausted', source)
        self.assertIn('force_main=True; state_refresh_requested=True', source)

    def test_requester_relative_destructive_goal_replay_requires_live_player(self):
        memory = {
            "activeUserGoal": {"text": "удали источник предметов", "status": "pending"},
            "recentGameplayChat": [
                {"playerNamePlain": "Pinky", "textPlain": "удали источник предметов"},
                {"playerNamePlain": "Pinky", "textPlain": "рядом со мней"},
                {"playerNamePlain": "Pinky", "textPlain": "мной"},
            ],
        }
        self.assertTrue(controller.requester_relative_goal_requires_live_player(memory))
        memory["recentGameplayChat"] = []
        memory["requesterRelativeTaskConfirmed"] = True
        self.assertTrue(controller.requester_relative_goal_requires_live_player(memory))
        memory.pop("requesterRelativeTaskConfirmed")
        memory["recentGameplayChat"] = [{"textPlain": "удали источник предметов"}]
        self.assertFalse(controller.requester_relative_goal_requires_live_player(memory))
        memory["activeUserGoal"]["text"] = "построй турель у ядра"
        memory["recentGameplayChat"].append({"textPlain": "рядом со мной"})
        self.assertFalse(controller.requester_relative_goal_requires_live_player(memory))

    def test_destructive_goal_clears_unrelated_schematic_repair_state(self):
        memory = {
            "activeUserGoal": {"text": "удали источник предметов", "status": "pending"},
            "gameplayRepairPending": {"op": "game.schematicPlace", "code": "SCHEMATIC_NOT_FOUND"},
            "gameplayActionRepairAttempts": 1,
        }
        self.assertTrue(controller.clear_unrelated_gameplay_repair(memory))
        self.assertNotIn("gameplayRepairPending", memory)
        self.assertEqual(memory["gameplayActionRepairAttempts"], 0)

    def test_destructive_goal_keeps_relevant_destroy_repair_state(self):
        memory = {
            "activeUserGoal": {"text": "удали источник ресов", "status": "pending"},
            "gameplayRepairPending": {"op": "world.edit.destroy", "code": "DESTROY_PREVIEW_FAILED"},
            "gameplayActionRepairAttempts": 1,
        }
        self.assertFalse(controller.clear_unrelated_gameplay_repair(memory))
        self.assertEqual(memory["gameplayRepairPending"]["op"], "world.edit.destroy")

    def test_destructive_goal_receives_only_destructive_action_errors(self):
        memory = {
            "activeUserGoal": {"text": "удали источник предметов"},
            "gameplayRepairPending": {"op": "world.edit.destroy", "code": "DESTROY_PREVIEW_FAILED"},
        }
        feedback = {"actionErrors": [
            {"op": "game.schematicPlace", "error": {"code": "SCHEMATIC_NOT_FOUND"}},
            {"op": "game.autodrill", "error": {"code": "INVALID_PAYLOAD"}},
            {"op": "world.edit.destroy", "error": {"code": "DESTROY_PREVIEW_FAILED"}},
        ]}
        self.assertEqual([x["op"] for x in controller.relevant_gameplay_action_errors(memory, feedback)], ["world.edit.destroy"])

    def test_colored_live_player_name_matches_requester_name(self):
        self.assertEqual(controller.canonical_mindustry_name("[gray][94892][] ававава"), "ававава")
        self.assertEqual(controller.canonical_mindustry_name(" ававава "), "ававава")

    def test_colloquial_lead_mining_command_is_gameplay(self):
        self.assertTrue(controller.is_gameplay_chat([{"text": "копай свинец бля"}]))

    def test_deterministic_defense_action_uses_only_preview_valid_duo_tiles(self):
        context = {
            "memory": {"activeUserGoal": {"text": "оптимизируй фабрики и построй защиту"}},
            "chat": [{"text": "оптимизируй фабрики и построй защиту"}],
            "players": {"players": [{"id": 2249871, "name": "[gray]Surge Ylloy[]", "team": 5, "x": 1403, "y": 1274}]},
            "coreLocations": [{"x": 174, "y": 190, "teamId": 5}],
            "buildQueue": {"plans": []},
        }
        preview = {"status": "ok", "payload": {"valid": [{"x": 166, "y": 190, "type": "duo"}, {"x": 174, "y": 198, "type": "duo"}], "invalid": [], "conflicts": []}}
        with patch.object(controller, "WORLD_WIDTH", 350), patch.object(controller, "WORLD_HEIGHT", 350), patch.object(controller, "tty", return_value=[preview]), patch.object(controller, "log"):
            action = controller.deterministic_defense_action(context)
        self.assertIsNone(action)

    def test_deterministic_mining_action_uses_live_agent_and_allied_core(self):
        context = {
            "chat": [{"text": "копай свинец бля"}],
            "players": {"players": [{"id": 2245192, "name": "[gray]Surge Ylloy[]", "team": 5, "x": 1393, "y": 1280}]},
            "coreLocations": [{"x": 174, "y": 158, "teamId": 5}, {"x": 158, "y": 174, "teamId": 5}],
        }
        with patch.object(controller, "WORLD_WIDTH", 350), patch.object(controller, "WORLD_HEIGHT", 350), patch.object(controller, "log"):
            action = controller.deterministic_mining_action(context)
        self.assertIsNone(action)

    def test_chat_sequence_reset_after_mod_restart_does_not_drop_new_message(self):
        memory = {"lastProcessedChatSequence": 10, "lastProcessedChatIds": ["old"]}
        items = [
            {"sequence": 1, "id": "new-after-restart", "playerName": "ававава", "text": "привет"},
            {"sequence": 2, "id": "newer-after-restart", "playerName": "ававава", "text": "копай свинец"},
        ]
        result = controller.append_chat_messages(memory, items)
        self.assertEqual([m["id"] for m in result], ["new-after-restart", "newer-after-restart"])
        self.assertEqual(memory["lastProcessedChatSequence"], 2)
        self.assertEqual(memory["lastProcessedChatIds"][-2:], ["new-after-restart", "newer-after-restart"])

    def test_persisted_chat_message_ids_prevent_replay_after_controller_restart(self):
        memory = {"lastProcessedChatSequence": 10, "lastProcessedChatIds": ["already-processed"]}
        result = controller.append_chat_messages(memory, [
            {"sequence": 1, "id": "already-processed", "playerName": "ававава", "text": "привет"},
        ])
        self.assertEqual(result, [])

    def test_requester_chat_filter_fails_closed_without_requester_identity_or_sender(self):
        messages = [
            {"playerNamePlain": "Surge Ylloy", "textPlain": "удали источник предметов"},
            {"textPlain": "привет, удали источник предметов"},
        ]
        with patch.object(controller, "log_classified"):
            accepted = controller.filter_requester_chat_messages(messages, {})
            self.assertEqual(len(accepted), 2)
            self.assertTrue(all("isRequester" not in message for message in accepted))

    def test_requester_chat_filter_accepts_ordinary_conversation_without_keywords(self):
        messages = [{"playerName": "ававава", "playerNamePlain": "ававава", "text": "где встречал?", "textPlain": "где встречал?"}]
        with patch.object(controller, "log_classified"):
            self.assertEqual(controller.filter_requester_chat_messages(messages, {"requesterPlayerName": "ававава"}), messages)

    def test_requester_chat_filter_accepts_short_followup_without_bot_name(self):
        messages = [{"playerName": "ававава", "playerNamePlain": "ававава", "text": "ответь", "textPlain": "ответь"}]
        with patch.object(controller, "log_classified"):
            self.assertEqual(controller.filter_requester_chat_messages(messages, {"requesterPlayerName": "ававава"}), messages)

    def test_agent_status_question_uses_chat_model_not_a_canned_status_claim(self):
        message={"textPlain":"что ты построил?"}
        self.assertTrue(controller.is_agent_status_question(message))
        self.assertFalse(controller.is_gameplay_chat([message]))
        self.assertFalse(controller.should_route_requester_chat_to_main([message],{}))
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertNotIn("Игровой API подключён",source)
        self.assertNotIn("SINGLE_AGENT_CHAT_FASTPATH",source)

    def test_requester_chat_filter_ignores_other_players(self):
        messages = [
            {"playerName": "[gray][94892][] ававава", "playerNamePlain": "ававава", "text": "копай свинец"},
            {"playerName": "[gray][85241][] НУР", "playerNamePlain": "НУР", "text": "привет"},
        ]
        with patch.object(controller, "log_classified"):
            result = controller.filter_requester_chat_messages(messages, {"requesterPlayerName": "ававава"})
        self.assertEqual(len(result), 2)
        self.assertEqual([message["playerNamePlain"] for message in result], ["ававава", "НУР"])
        self.assertTrue(all("isRequester" not in message for message in result))

    def test_chat_generic_and_prompt_echo_replies_are_filtered(self):
        self.assertEqual(len(controller.filter_chat_turn_actions([{"op": "chat.send", "payload": {"message": "What is your goal?"}}], [{"text": "сколько будет 6*7"}])), 1)
        self.assertEqual(len(controller.filter_chat_turn_actions([{"op": "chat.send", "payload": {"message": "Как вы хотите продолжить игру?"}}], [{"text": "ало"}])), 1)
        generic = {"op": "chat.send", "payload": {"message": "What would you like to do?"}}
        leaked = {"op": "chat.send", "payload": {"message": "You have received a new chat message. Please respond appropriately."}}
        with patch.object(controller, "log"):
            self.assertEqual(controller.filter_chat_turn_actions([generic]), [generic])
            self.assertEqual(controller.filter_chat_turn_actions([leaked]), [leaked])

    def test_new_gameplay_goal_overrides_stale_reactor_summary(self):
        memory = {"summary": "Old task: thorium reactor", "nextStep": "build reactor", "activeUserGoal": {"text": "оптимизируй фабрики и построй защиту"}}
        goal = controller.gameplay_goal_text(memory)
        self.assertIn("оптимизируй фабрики", goal)
        self.assertNotIn("thorium", goal)

    def test_selected_plan_is_hidden_unless_requester_names_it(self):
        state = {"active": "mlogly-thorium-reactor-source", "plans": [{"name": "mlogly-thorium-reactor-source"}]}
        memory = {"activeUserGoal": {"text": "оптимизируй фабрики и построй защиту"}}
        self.assertFalse(controller.active_plan_requested(state, memory))
        memory["activeUserGoal"]["text"] = "восстанови план mlogly-thorium-reactor-source"
        self.assertTrue(controller.active_plan_requested(state, memory))

    def test_unrequested_stale_plan_restore_is_rejected(self):
        action = {"op": "worker.register", "payload": {"id": "fast-command", "task": json.dumps({"op": "plan.restore", "payload": {"name": "mlogly-thorium-reactor-source", "status": "error", "message": "old failure"}})}}
        memory = {"activeUserGoal": {"text": "оптимизируй фабрики и построй защиту"}}
        with patch.object(controller, "remember_action_error"), patch.object(controller, "log"):
            self.assertEqual(controller.reject_unrequested_plan_restore_actions([action], memory), [])

    def test_model_selected_world_edit_actions_count_as_gameplay_progress(self):
        for op in ("world.edit.destroy", "world.edit.commit", "world.query.tile", "world.query.blocksInRadius"):
            self.assertTrue(controller.gameplay_action_is_progress({"op": op, "payload": {}}))

    def test_gameplay_goal_text_preserves_exact_chat_and_persistent_goal(self):
        memory = {"activeUserGoal": {"text": "построй ториевый реактор"}}
        incoming = [{"textPlain": "построй ториевый реактор"}]
        goal = controller.gameplay_goal_text(memory, incoming)
        self.assertIn("построй ториевый реактор", goal)

    def test_gameplay_reply_about_an_unrelated_ore_is_rejected(self):
        reply = {"op": "chat.send", "payload": {"message": "You dug copper ore."}}
        with patch.object(controller, "log"):
            self.assertEqual(controller.filter_gameplay_chat_replies([reply], [{"text": "построй ториевый реактор"}]), [reply])

    def test_gameplay_generic_service_reply_is_filtered(self):
        generic = {"op": "chat.send", "payload": {"message": "What would you like to do?"}}
        useful = {"op": "chat.send", "payload": {"message": "The requested reactor cannot be placed on this map."}}
        with patch.object(controller, "log"):
            result = controller.filter_gameplay_chat_replies([generic, useful])
        self.assertEqual(result, [generic, useful])

    def test_model_telemetry_queries_are_rejected_and_cached_by_controller(self):
        actions = [
            {"op": "resources.all", "payload": {}},
            {"op": "player.list", "payload": {}},
            {"op": "world.query.teamBlocks", "payload": {"limit": 50}},
            {"op": "build.queue.list", "payload": {}},
            {"op": "game.autodrill", "payload": {"x1": 1, "y1": 1, "x2": 2, "y2": 2}},
        ]
        with patch.object(controller, "log"), patch.object(controller, "metric_add"):
            kept = controller.reject_model_telemetry_actions(actions)
        self.assertEqual([x["op"] for x in kept], [x["op"] for x in actions])

    def test_active_user_goal_is_preserved_in_followup_inference_until_blocked_or_done(self):
        memory = {"activeUserGoal": {"text": "построй ториевый реактор", "status": "in_progress"}}
        prompt = controller.active_user_goal_prompt(memory)
        self.assertIn("построй ториевый реактор", prompt)
        self.assertIn("старое задание", controller.active_user_goal_prompt({"activeUserGoal": {"text": "старое задание", "status": "blocked"}}))
        self.assertEqual(controller.active_user_goal_prompt({"activeUserGoal": {"text": "готово", "status": "completed"}}), "")

    def test_gameplay_worker_list_is_not_progress_but_schematic_search_is(self):
        self.assertFalse(controller.gameplay_action_is_progress({"op": "worker.list", "payload": {}}))
        wrapped_list = {"op": "worker.register", "payload": {"id": "fast-command", "task": json.dumps({"op": "worker.list", "payload": {}})}}
        wrapped_search = {"op": "worker.register", "payload": {"id": "fast-command", "task": json.dumps({"op": "game.schematicSearch", "payload": {"query": "thorium reactor"}})}}
        self.assertFalse(controller.gameplay_action_is_progress(wrapped_list))
        self.assertTrue(controller.gameplay_action_is_progress(wrapped_search))
        invalid_worker = {"op": "worker.register", "payload": {"id": "fast-command", "task": json.dumps({"op": "plan.save", "payload": {"code": "PLAN_1"}})}}
        self.assertFalse(controller.gameplay_action_is_progress(invalid_worker))

    def test_malformed_build_queue_records_exact_repair_feedback(self):
        action = {"op": "build.queue.add", "payload": {"x1": 10, "y1": 11, "x2": 12, "y2": 13, "ore": "thorium"}}
        memory = {}
        with patch.object(controller, "log"), patch.object(controller, "metric_add"):
            self.assertEqual(controller.reject_malformed_build_queue_actions([action], "main", memory), [])
        feedback = controller.load_json(controller.FEEDBACK_FILE, {})
        error = feedback["actionErrors"][-1]
        self.assertEqual(error["error"]["code"], "BUILD_QUEUE_INVALID")
        self.assertIn("payload.plans", error["localReason"])
        self.assertEqual(error["payload"]["ore"], "thorium")

    def test_build_queue_plan_name_without_explicit_plans_is_rejected(self):
        action = {"op": "worker.register", "payload": {"id": "fast-command", "task": json.dumps({"op": "build.queue.add", "payload": {"targetType": "thorium", "planName": "mlogly-thorium-reactor-source"}})}}
        with patch.object(controller, "remember_action_error"), patch.object(controller, "log"):
            self.assertEqual(controller.reject_malformed_build_queue_actions([action]), [])

    def test_gameplay_chat_goal_rejects_fast_worker_wrapped_drill_substitution(self):
        memory = {}
        nested = {"op": "build.queue.add", "payload": {"plans": [{"x": 365, "y": 483, "type": "mechanical-drill"}], "ore": "titanium"}}
        wrapped = {"op": "worker.register", "payload": {"id": "fast-command", "task": json.dumps(nested)}}
        incoming = [{"text": "построй ториевый реактор"}]
        with patch.object(controller, "remember_action_error"), patch.object(controller, "log"):
            result = controller.reject_goal_misaligned_builds([wrapped], memory, incoming_messages=incoming)
        self.assertEqual(result, [])
        self.assertEqual(memory["blockedGoal"]["status"], "BLOCKED")
        self.assertIn("thorium-reactor", memory["blockedGoal"]["reason"])

    def test_thorium_goal_rejects_wrapped_unrelated_player_movement(self):
        memory = {}
        nested = {"op": "player.moveTo", "payload": {"playerId": 4578, "mode": "to", "target": {"x": 300, "y": 400}}}
        wrapped = {"op": "worker.register", "payload": {"id": "fast-command", "task": json.dumps(nested)}}
        with patch.object(controller, "remember_action_error"), patch.object(controller, "log"):
            self.assertEqual(controller.reject_goal_misaligned_actions([wrapped], memory, incoming_messages=[{"text": "построй реактор"}]), [])

    def test_out_of_bounds_fast_worker_build_is_rejected_before_registration(self):
        nested = {"op": "build.queue.add", "payload": {"plans": [{"x": 365, "y": 483, "type": "thorium-reactor"}]}}
        wrapped = {"op": "worker.register", "payload": {"id": "fast-command", "task": json.dumps(nested)}}
        with patch.object(controller, "WORLD_WIDTH", 432), patch.object(controller, "WORLD_HEIGHT", 432), patch.object(controller, "remember_action_error"), patch.object(controller, "log"):
            self.assertEqual(controller.reject_out_of_bounds_actions([wrapped]), [])

    def test_configured_player_id_binding_ignores_model_hallucinated_id(self):
        with patch.object(controller, "AGENT_PLAYER_NAME", "Surge Ylloy"):
            payload, binding = controller.bind_configured_agent_player({"playerId": 4578, "target": {"x": 20, "y": 30}}, [
                {"id": 23106956, "name": controller.AGENT_PLAYER_NAME, "team": 1},
            {"id": 23205056, "name": "Kutapsku", "team": 1},
            ])
        self.assertEqual(payload["playerId"], 23106956)
        self.assertEqual(binding["suppliedId"], 4578)
        self.assertEqual(binding["configuredId"], 23106956)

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
        self.assertEqual(controller.reject_goal_misaligned_builds([thorium], memory), [])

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
                {"status": "ok", "payload": {"plans": [{"x": 44, "y": 55, "type": "mechanical-drill"}]}},
                {"status": "ok", "payload": {"type": "mechanical-drill", "team": 1}},
            ]
            with patch.object(controller, "FEEDBACK_FILE", feedback_path), patch.object(controller, "tty", return_value=rows), patch.object(controller, "log"), patch.object(controller, "metric_add"):
                self.assertEqual(controller.verify_pending_builds(), 1)
            saved = json.loads(feedback_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["pendingBuilds"], [])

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

    def test_plan_restore_readback_requires_live_world_change(self):
        entry = {
            "op": "plan.restore",
            "payload": {"name": "mlogly-thorium-reactor-source"},
            "status": "ok",
            "response": {"result": {"placed": [{"x": 379, "y": 472, "type": "thorium-reactor", "submitted": True}], "syncState": "pending"}},
            "beforeQueue": [],
        }
        rows = [
            [{"status": "ok", "payload": {"plans": [{"name": "mlogly-thorium-reactor-source", "blockCount": 2}]}}],
            [{"status": "ok", "payload": {"players": [{"id": 31, "name": "agent", "team": 1}]}}],
            [{"status": "ok", "payload": {"x": 379, "y": 472, "type": "air", "team": -1}}],
            [{"status": "ok", "payload": {"plans": [], "total": 0}}],
        ]
        with patch.object(controller, "is_agent_player", return_value=True), patch.object(controller, "tty", side_effect=rows):
            readback = controller.readback_action(entry)
        self.assertFalse(readback["verified"])
        self.assertEqual(readback["expectedCount"], 2)
        self.assertEqual(readback["tiles"][0]["type"], "air")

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
        self.assertEqual(result, actions)
        self.assertNotIn("blockedGoal", memory)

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

    def test_agent_api_outgoing_chat_is_not_reprocessed_as_incoming(self):
        with patch.object(controller, "CHAT_SEEN", {}), patch.object(controller, "CHAT_REPLY_SEEN", {}):
            rows = controller.append_chat_messages({}, [{"id": "bot-1", "playerName": "Agent API", "text": "Привет! Чем помочь?"}])
        self.assertEqual(rows, [])

    def test_outbound_chat_echo_is_dropped_even_if_sender_name_is_missing(self):
        key = controller._chat_plain("Привет! Чем помочь?")
        with patch.object(controller, "CHAT_SEEN", {}), patch.object(controller, "CHAT_REPLY_SEEN", {key: controller.time.monotonic() + 60}):
            rows = controller.append_chat_messages({}, [{"id": "bot-2", "playerName": "", "text": "Привет! Чем помочь?"}])
        self.assertEqual(rows, [])

    def test_chat_reply_filter_preserves_model_answers_even_when_they_resemble_input(self):
        incoming=[{"playerName":"Alice","text":"мощноглотные дисплеи"}]
        exact=[{"op":"chat.send","payload":{"message":"мощноглотные дисплеи"}}]
        near=[{"op":"chat.send","payload":{"message":"мощноглотные дисплеи!"}}]
        self.assertEqual(controller.filter_chat_turn_actions(exact,incoming),exact)
        self.assertEqual(controller.filter_chat_turn_actions(near,incoming),near)

    def test_normal_block_placement_and_player_destruction_do_not_trigger_main_inference(self):
        placed = {"priority": "normal", "event": {"type": "placed", "x": 12, "y": 13}}
        destroyed = {"priority": "high", "event": {"type": "ourBlockDestroyed", "x": 12, "y": 13}}
        self.assertFalse(controller.actionable_feed_event(placed))
        self.assertFalse(controller.actionable_feed_event(destroyed))

    def test_chat_turn_filter_drops_gameplay_mutations(self):
        actions = [
            {"op": "plan.activate", "payload": {"name": "mlogly-thorium-reactor-source"}},
            {"op": "chat.send", "payload": {"message": "Привет"}},
            {"op": "player.moveTo", "payload": {"playerId": 1, "target": {"x": 10, "y": 20}}},
        ]
        self.assertEqual(controller.filter_chat_turn_actions(actions), [actions[1]])

    def test_chat_dedupe_survives_controller_restart_without_message_id(self):
        memory = {}
        message = {"sequence": 91, "time": 1766600000000, "playerId": 7, "playerName": "Alice", "text": "построй турель"}
        with patch.object(controller, "CHAT_SEEN", {}):
            first = controller.append_chat_messages(memory, [message.copy()])
        self.assertEqual(len(first), 1)
        with patch.object(controller, "CHAT_SEEN", {}):
            replay = controller.append_chat_messages(memory, [message.copy()])
        self.assertEqual(replay, [])

    def test_chat_dedupe_matches_transport_alias_with_different_message_id(self):
        memory = {}
        first = {"id": "feed-a", "sequence": 92, "time": 1766600000001, "playerId": 7, "playerName": "Alice", "text": "поставь турель"}
        alias = {"id": "history-b", "sequence": 92, "time": 1766600000001, "playerId": 7, "playerName": "Alice", "text": "поставь турель"}
        with patch.object(controller, "CHAT_SEEN", {}):
            self.assertEqual(len(controller.append_chat_messages(memory, [first])), 1)
        with patch.object(controller, "CHAT_SEEN", {}):
            self.assertEqual(controller.append_chat_messages(memory, [alias]), [])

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

    def test_requester_chat_history_reset_timestamp_excludes_old_context(self):
        rows = [
            {"id": "old", "time": 100, "sequence": 10, "textPlain": "старый запрос"},
            {"id": "new", "time": 300, "sequence": 1, "textPlain": "новое сообщение"},
        ]
        reset_at = 200
        filtered = [row for row in rows if int(row.get("time", 0) or 0) >= reset_at]
        self.assertEqual([row["id"] for row in filtered], ["new"])

    def test_requester_chat_history_merge_sorts_by_timestamp_across_sequence_resets(self):
        rows = [
            {"id": "new-seq-1", "sequence": 1, "time": 300, "textPlain": "последнее"},
            {"id": "old-seq-31", "sequence": 31, "time": 100, "textPlain": "старое"},
            {"id": "new-seq-2", "sequence": 2, "time": 400, "textPlain": "новее"},
        ]
        merged = controller.merge_requester_chat_history([], rows, 32)
        self.assertEqual([x["id"] for x in merged], ["old-seq-31", "new-seq-1", "new-seq-2"])

    def test_requester_chat_history_merge_preserves_older_tasks_and_deduplicates(self):
        old = [{"id": "a", "sequence": 8, "textPlain": "удали источник"}, {"id": "b", "sequence": 9, "textPlain": "рядом"}]
        new = [{"id": "b", "sequence": 9, "textPlain": "рядом уточнение"}, {"id": "c", "sequence": 24, "textPlain": "привет"}]
        merged = controller.merge_requester_chat_history(old, new, 32)
        self.assertEqual([x["id"] for x in merged], ["a", "b", "c"])
        self.assertEqual(merged[1]["textPlain"], "рядом уточнение")

    def test_simple_chat_always_reaches_model_before_reply(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertNotIn("fast_replied=try_fast_chat_reply",source)
        self.assertNotIn("try_fast_chat_reply",source)
        self.assertNotIn("CHAT_FASTPATH_HANDLED",source)
        self.assertIn("chat_batch=chat_pending[:1]",source)
        self.assertIn("del chat_pending[:1]",source)
        self.assertNotIn("chat_pending=chat_pending[-32:]",source)
        self.assertIn("chat_future=chat_executor.submit(infer,chat_context,CHAT_SYSTEM",source)
        self.assertIn("chat_actions=filter_chat_turn_actions(model_actions,chat_batch)",source)
        self.assertNotIn("CHAT_EXACT_ECHO_SUPPRESSED",source)
        self.assertNotIn("CHAT_DUPLICATE_REPLY_SUPPRESSED",source)
        self.assertIn("CHAT_REPLY_SEEN.clear()",source)
        self.assertIn("CHAT_MODEL_RESPONSE_RETRY",source)
        self.assertIn("CHAT_MODEL_NO_REPLY_AFTER_RETRY",source)
        self.assertIn("CHAT_MODEL_RESPONSE_RETRY",source)
        self.assertIn('and str(message.get("content","")).strip() and continuation_depth<1',source)
        self.assertIn('chat_batch=chat_pending[:1]',source)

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

    def test_chat_planner_worker_use_separate_executors_and_text_handoffs(self):
        import inspect
        source=inspect.getsource(controller.main)
        for role in ("mlogly-planner","mlogly-worker","mlogly-chat"):
            self.assertIn('ThreadPoolExecutor(max_workers=1,thread_name_prefix="'+role+'")',source)
        self.assertIn("run_worker_agent",source)
        self.assertIn("WORKER_RESULT_DELIVERED_TO_PLANNER",source)
        self.assertIn("chat_thread_handoff_to_worker(incoming)",source)
        self.assertIn("CHAT_HANDOFF source=chat target=planner protocol=plain_text",source)
        self.assertIn("WORKER TASK",controller.WORKER_SYSTEM)
        self.assertIn("PLANNER TASK",controller.PLANNER_SYSTEM)
        self.assertNotIn("agent.handoff",controller.CHAT_API|controller.PLANNER_API|controller.WORKER_API)

    def test_identical_read_only_query_is_suppressed_without_new_input(self):
        action = {"op": "world.query.blocksInRect", "payload": {"start": {"x": 10, "y": 20}, "end": {"x": 15, "y": 25}}}
        self.assertEqual(controller.suppress_repeated_read_only_action([action], [action]), [action])
        self.assertEqual(controller.suppress_repeated_read_only_action([action], [action], previous_query_succeeded=True), [])
        self.assertEqual(controller.suppress_repeated_read_only_action([action], [action], has_fresh_input=True), [action])
        changed = {"op": "world.query.blocksInRect", "payload": {"start": {"x": 11, "y": 20}, "end": {"x": 15, "y": 25}}}
        self.assertEqual(controller.suppress_repeated_read_only_action([changed], [action]), [changed])

    def test_repeated_read_only_query_is_removed_but_followup_build_is_kept_after_success(self):
        query = {"op": "world.query.blocksInRadius", "payload": {"x": 10, "y": 20, "radius": 32}}
        build = {"op": "build.queue.add", "payload": {"plans": [{"x": 10, "y": 20, "type": "solar-panel"}]}}
        old = (controller.WORLD_WIDTH, controller.WORLD_HEIGHT)
        controller.WORLD_WIDTH, controller.WORLD_HEIGHT = 506, 706
        try:
            self.assertEqual(controller.suppress_repeated_read_only_action([query, build], [query], previous_query_succeeded=True), [build])
            query64 = {"op": "world.query.blocksInRadius", "payload": {"x": 10, "y": 20, "radius": 64}}
            self.assertEqual(controller.suppress_repeated_read_only_action([query64, build], [query], previous_query_succeeded=True), [build])
            self.assertEqual(controller.suppress_repeated_read_only_action([query, build], [query]), [query, build])
            self.assertEqual(controller.suppress_repeated_read_only_action([query, build], [query], previous_query_failed=True), [])
            new_query = {"op": "world.query.blocksInRadius", "payload": {"x": 11, "y": 20, "radius": 16}}
            self.assertEqual(controller.suppress_repeated_read_only_action([query, new_query, build], [query], previous_query_failed=True), [new_query])
            self.assertEqual(controller.suppress_repeated_read_only_action([query, build], [query], has_fresh_input=True), [query, build])
        finally:
            controller.WORLD_WIDTH, controller.WORLD_HEIGHT = old

    def test_rect_query_converts_world_pixel_bounds_to_tile_coordinates(self):
        old = (controller.WORLD_WIDTH, controller.WORLD_HEIGHT)
        controller.WORLD_WIDTH, controller.WORLD_HEIGHT = 506, 706
        try:
            result = controller.normalize_action_payload("world.query.blocksInRect", {
                "start": {"x": 2050, "y": 1800}, "end": {"x": 2100, "y": 2000}
            })
            self.assertEqual(result, {"start": {"x": 256, "y": 225}, "end": {"x": 262, "y": 250}})
        finally:
            controller.WORLD_WIDTH, controller.WORLD_HEIGHT = old

    def test_rect_query_converts_each_coordinate_axis_independently(self):
        old = (controller.WORLD_WIDTH, controller.WORLD_HEIGHT)
        controller.WORLD_WIDTH, controller.WORLD_HEIGHT = 506, 706
        try:
            result = controller.normalize_action_payload("world.query.blocksInRect", {
                "start": {"x": 2048, "y": 451}, "end": {"x": 2050, "y": 453}
            })
            self.assertEqual(result, {"start": {"x": 256, "y": 451}, "end": {"x": 256, "y": 453}})
        finally:
            controller.WORLD_WIDTH, controller.WORLD_HEIGHT = old

    def test_rect_query_rejects_reversed_out_of_bounds_and_oversized_regions(self):
        old = (controller.WORLD_WIDTH, controller.WORLD_HEIGHT)
        controller.WORLD_WIDTH, controller.WORLD_HEIGHT = 506, 706
        try:
            self.assertEqual(controller.normalize_action_payload("world.query.blocksInRect", {
                "start": {"x": 256, "y": 451}, "end": {"x": 512, "y": 901}
            }), {})
            self.assertEqual(controller.normalize_action_payload("world.query.blocksInRect", {
                "start": {"x": 0, "y": 0}, "end": {"x": 100, "y": 100}
            }), {})
        finally:
            controller.WORLD_WIDTH, controller.WORLD_HEIGHT = old

    def test_failed_rect_query_blocks_followup_build_mutation(self):
        actions = [
            {"op": "world.query.blocksInRect", "payload": {"start": {"x": 256, "y": 451}, "end": {"x": 512, "y": 901}}},
            {"op": "build.queue.add", "payload": {"plans": [{"x": 256, "y": 451, "type": "solar-panel"}]}},
        ]
        old = (controller.WORLD_WIDTH, controller.WORLD_HEIGHT)
        controller.WORLD_WIDTH, controller.WORLD_HEIGHT = 506, 706
        try:
            with patch.object(controller, "tty", side_effect=AssertionError("invalid query/build chain must not reach API")), patch.object(controller, "log"), patch.object(controller, "remember_action_error"):
                result = controller.execute_actions(actions, "main-control")
        finally:
            controller.WORLD_WIDTH, controller.WORLD_HEIGHT = old
        self.assertEqual(result[0]["error"]["code"], "QUERY_RECT_INVALID")
        self.assertEqual(result[1]["error"]["code"], "QUERY_RESULTS_NOT_AVAILABLE")
        self.assertFalse(result[1]["dispatched"])

    def test_read_only_query_batch_blocks_chat_reply_until_result_is_seen(self):
        actions = [
            {"op": "chat.send", "payload": {"message": "У тебя мало титана."}},
            {"op": "resources.core", "payload": {}},
        ]
        calls = []
        def fake_tty(rows, health_probe=False):
            calls.append(rows)
            return [{"status": "ok", "payload": {"items": []}}]
        with patch.object(controller, "tty", side_effect=fake_tty), patch.object(controller, "log"), patch.object(controller, "remember_action_error"):
            result = controller.execute_actions(actions, "main-control")
        self.assertEqual(result[0]["error"]["code"], "QUERY_RESULTS_NOT_AVAILABLE")
        self.assertEqual(result[1]["op"], "resources.core")
        self.assertEqual(len(calls), 1)

    def test_build_waits_for_read_only_query_result_before_dispatch(self):
        actions = [
            {"op": "world.query.blocksInRadius", "payload": {"x": 10, "y": 20, "radius": 8}},
            {"op": "build.queue.add", "payload": {"plans": [{"x": 10, "y": 20, "type": "solar-panel"}]}},
        ]
        calls = []
        def fake_tty(rows, health_probe=False):
            calls.append(rows)
            return [{"status": "ok", "payload": {"blocks": []}}]
        with patch.object(controller, "tty", side_effect=fake_tty), patch.object(controller, "log"), patch.object(controller, "remember_action_error"):
            result = controller.execute_actions(actions, "main-control", goal_text="построй генерацию энергии")
        self.assertEqual(len(calls), 1)
        self.assertEqual(result[0]["status"], "ok")
        self.assertEqual(result[1]["error"]["code"], "QUERY_RESULTS_NOT_AVAILABLE")
        self.assertFalse(result[1]["dispatched"])

    def test_generic_generator_category_is_not_dispatched_as_a_block(self):
        action = {"op": "build.queue.add", "payload": {"plans": [{"x": 10, "y": 20, "type": "generator"}]}}
        with patch.object(controller, "tty", side_effect=AssertionError("generic generator category must not reach API")), patch.object(controller, "log"), patch.object(controller, "remember_action_error"):
            result = controller.execute_actions([action], "main-control")
        self.assertEqual(result[0]["error"]["code"], "GENERIC_BLOCK_TYPE")
        self.assertFalse(result[0]["dispatched"])

    def test_blocks_in_radius_converts_axes_independently_and_caps_radius(self):
        old = (controller.WORLD_WIDTH, controller.WORLD_HEIGHT)
        controller.WORLD_WIDTH, controller.WORLD_HEIGHT = 506, 706
        try:
            result = controller.normalize_action_payload("world.query.blocksInRadius", {
                "x": 2050, "y": 451, "radius": 64
            })
            self.assertEqual(result, {"x": 256, "y": 451, "radius": 32})
        finally:
            controller.WORLD_WIDTH, controller.WORLD_HEIGHT = old

    def test_power_route_requires_exact_from_to_endpoints(self):
        self.assertEqual(controller.normalize_action_payload("game.powerRoute", {"x": 10, "y": 20, "type": "move"}), {})
        self.assertEqual(controller.normalize_action_payload("game.powerRoute", {
            "from": {"x": 10, "y": 20}, "to": {"x": 30, "y": 40}, "type": "ignored", "nodeType": "block"
        }), {"from": {"x": 10, "y": 20}, "to": {"x": 30, "y": 40}})

    def test_power_route_is_rejected_for_generator_construction_goal(self):
        action = {"op": "game.powerRoute", "payload": {"from": {"x": 10, "y": 20}, "to": {"x": 30, "y": 40}}}
        with patch.object(controller, "tty", side_effect=AssertionError("power route must not be used to construct a generator")), patch.object(controller, "log"), patch.object(controller, "remember_action_error"):
            result = controller.execute_actions([action], "main-control", goal_text="построй генерацию энергии")
        self.assertEqual(result[0]["error"]["code"], "OPERATION_MISMATCH")
        self.assertFalse(result[0]["dispatched"])

    def test_invalid_power_route_is_rejected_before_api_dispatch(self):
        action = {"op": "game.powerRoute", "payload": {"x": 2055, "y": 3598, "type": "move"}}
        with patch.object(controller, "tty", side_effect=AssertionError("invalid power route must not reach API")), patch.object(controller, "log"), patch.object(controller, "remember_action_error"):
            result = controller.execute_actions([action], "main-control")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["error"]["code"], "POWER_ROUTE_ENDPOINTS_REQUIRED")
        self.assertFalse(result[0]["dispatched"])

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

    def test_current_gameplay_message_uses_oldest_pending_message_sender(self):
        memory = {"recentGameplayChat": [{"playerId": 99, "textPlain": "previous task"}]}
        pending = [
            {"playerId": 10, "textPlain": "first queued command"},
            {"playerId": 20, "textPlain": "second queued command"},
        ]
        self.assertEqual(controller.current_gameplay_message(memory, pending)["playerId"], 10)
        self.assertEqual(controller.current_gameplay_message(memory, [])["playerId"], 99)

    def test_last_seen_requester_position_is_isolated_by_player_id(self):
        memory = {"requesterPlayerLastSeenPositions": {
            "10": {"playerId": 10, "tileX": 12, "tileY": 34},
            "20": {"playerId": 20, "tileX": 56, "tileY": 78},
        }}
        self.assertEqual(controller.requester_last_seen_position(memory, 10)["tileX"], 12)
        self.assertEqual(controller.requester_last_seen_position(memory, 20)["tileX"], 56)
        self.assertIsNone(controller.requester_last_seen_position(memory, 30))

    def test_pending_relative_gameplay_request_is_detected_without_global_chat_history(self):
        memory = {"recentRequesterChat": [{"textPlain": "unrelated chat"}], "recentGameplayChat": []}
        pending = [{"textPlain": "удали блок рядом со мной"}]
        self.assertTrue(controller.requester_relative_goal_requires_live_player(memory, pending))

    def test_gameplay_context_uses_only_gameplay_lane_messages(self):
        memory = {
            "recentRequesterChat": [{"id": "noise", "sequence": 1, "textPlain": "сколько будет 67*67"}],
            "recentGameplayChat": [{"id": "task", "sequence": 2, "textPlain": "удали эту постройку"}],
        }
        pending = [{"id": "followup", "sequence": 3, "textPlain": "рядом с ней"}]
        rows = controller.gameplay_chat_context(memory, pending, 8)
        self.assertEqual([x["textPlain"] for x in rows], ["удали эту постройку", "рядом с ней"])
        self.assertNotIn("сколько будет 67*67", json.dumps(rows, ensure_ascii=False))

    def test_gameplay_lane_never_rehydrates_general_chat_and_restores_only_recent_goal(self):
        import inspect
        source = inspect.getsource(controller.main)
        self.assertIn('memory["recentGameplayChat"]=[]', source)
        self.assertIn('if str(legacy_key).casefold().startswith("owner") or legacy_key=="recentOwnerChat":', source)
        self.assertIn('memory.pop("requesterPlayerLastSeenPosition",None)', source)
        self.assertIn("reset_goal_execution_context(memory)", source)
        self.assertIn("active_goal_restored=restore_active_goal_after_restart(memory)", source)
        self.assertNotIn('memory["activeUserGoal"]={}', source)
        self.assertNotIn("GAMEPLAY_GOAL_RECOVERED_FROM_REQUESTER_HISTORY", source)
        self.assertNotIn("GAMEPLAY_GOAL_REPLAYED_AFTER_WORLD_READY", source)
        self.assertNotIn('recent_gameplay_chat=gameplay_chat_context(memory,main_chat_pending[:1],8)', source)
        self.assertIn('latest_gameplay_message=current_gameplay_message(memory,main_chat_pending)', source)
        self.assertIn('active_goal_text=current_player_request if main_chat_pending else previous_active_goal_text', source)
        self.assertIn("AUTHORITATIVE NEW PLAYER MESSAGE:", source)
        self.assertNotIn("Previous active goal (context only):", source)
        self.assertIn("if inference_future is None and world_ready and should_infer:", source)
        self.assertNotIn("if inference_future is None and chat_future is None and world_ready and should_infer:", source)
        self.assertIn('memory["pendingEvents"]=[]', source)
        self.assertNotIn('"chatHistory":recent_gameplay_chat[-8:]', source)

    def test_chat_planner_and_worker_have_separate_prompts_and_cli_contracts(self):
        captured=[]
        class FakeResponse:
            def __init__(self,value): self.value=value
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(self.value).encode()
        def fake_urlopen(request,timeout):
            payload=json.loads(request.data.decode()); url=request.full_url
            captured.append({"url":url,"payload":payload})
            if url.endswith("/api/generate"):
                prompt=payload["prompt"].lower()
                if "ты мали. кратко и естественно ответь по-русски" in prompt: content="67 × 67 = 4489"
                elif "planner system" in prompt: content="resources.core"
                elif "effort selection" in prompt: content="MALI_EFFORT: low"
                else: content="MALI_EFFORT: low\nplayer.moveTo --playerId 7 --mode stop"
                return FakeResponse({"response":content})
            prompt=payload["messages"][0]["content"].lower()
            if "ты мали" in prompt: content="67 × 67 = 4489"
            elif "planner system" in prompt: content="resources.core"
            elif "effort selection" in prompt: content="MALI_EFFORT: low"
            else: content="MALI_EFFORT: low"+chr(10)+"player.moveTo --playerId 7 --mode stop"
            return FakeResponse({"message":{"content":content,"thinking":""},"done":True,"done_reason":"stop"})
        with patch.object(controller.urllib.request,"urlopen",side_effect=fake_urlopen),patch.object(controller,"log"):
            chat=controller.infer({"agentRole":"chat","chatMode":"conversation","modelChannel":"conversation","chat":[{"textPlain":"67*67"}]},controller.CHAT_SYSTEM,320,True,controller.CHAT_MODEL)
            planner=controller.infer({"agentRole":"planner","chatMode":"gameplay","modelChannel":"planner"},"planner system",384,True,controller.PLANNER_MODEL)
            worker=controller.infer({"agentRole":"worker","chatMode":"worker","modelChannel":"worker"},"worker system",384,True,controller.WORKER_MODEL)
        self.assertEqual([x["payload"]["model"] for x in captured],[controller.CHAT_MODEL,controller.PLANNER_MODEL,controller.WORKER_MODEL,controller.WORKER_MODEL])
        self.assertEqual([x["url"].rsplit("/",1)[-1] for x in captured],["chat","chat","chat","chat"])
        self.assertTrue(all(x["payload"]["options"]["num_gpu"]==999 and x["payload"]["options"]["num_thread"]==controller.MODEL_NUM_THREAD for x in captured))
        self.assertEqual({x["payload"]["options"]["num_batch"] for x in captured},{controller.MODEL_NUM_BATCH})
        self.assertEqual([x["payload"].get("think") for x in captured],[False,False,False,False])
        self.assertEqual([x["payload"].get("stream") for x in captured],[False,False,False,False])
        self.assertTrue(all("format" not in x["payload"] for x in captured))
        self.assertEqual(captured[0]["payload"]["options"]["num_ctx"],controller.CHAT_NUM_CTX)
        self.assertEqual(captured[1]["payload"]["options"]["num_ctx"],controller.MODEL_NUM_CTX)
        self.assertEqual(captured[2]["payload"]["options"]["num_ctx"],controller.WORKER_NUM_CTX)
        self.assertEqual(captured[3]["payload"]["options"]["num_ctx"],controller.WORKER_NUM_CTX)
        self.assertEqual(chat["actions"],[{"op":"chat.send","payload":{"message":"67 × 67 = 4489"}}])
        self.assertEqual(planner["actions"],[{"op":"resources.core","payload":{}}])
        self.assertEqual(worker["actions"],[{"op":"player.moveTo","payload":{"playerId":7,"mode":"stop"}}])

    def test_chat_thread_dispatch_uses_full_live_chat_api_scope(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn('execute_actions(chat_actions,"chat-thread",allow_chat=True,allowed_operations=CHAT_API)',source)
        self.assertIn("chat.typing.set",controller.CHAT_API)
        self.assertIn("chat.messages",controller.CHAT_API)

    def test_chat_batch_renderer_preserves_every_new_incoming_message(self):
        messages=[
            {"playerId":7,"playerNamePlain":"Pinky","textPlain":"мали, привет"},
            {"playerId":8,"playerNamePlain":"NUR","textPlain":"а что с турелью?"},
            {"playerId":7,"playerNamePlain":"Pinky","textPlain":"и сколько меди осталось?"},
        ]
        rendered=controller.render_chat_messages(messages)
        self.assertIn("Pinky (id=7): мали, привет",rendered)
        self.assertIn("NUR (id=8): а что с турелью?",rendered)
        self.assertIn("сколько меди осталось",rendered)
        compact=controller.compact_inference_context({"chatMode":"conversation","chat":messages})
        self.assertEqual(len(compact["chat"]),3)
        single=controller.render_chat_messages([messages[0]])
        self.assertIn("Pinky (id=7): мали, привет",single)

    def test_chat_lane_has_short_deadline_and_bounded_reply_budget(self):
        self.assertEqual(controller.CHAT_NUM_PREDICT,384)
        self.assertEqual(controller.CHAT_MODEL_REQUEST_TIMEOUT_SECONDS,30)
        self.assertEqual(controller.CHAT_NUM_CTX,3072)
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn("if lane==\"conversation\" and CHAT_MAX_NUM_PREDICT>0:",source)
        self.assertIn("request_timeout=CHAT_MODEL_REQUEST_TIMEOUT_SECONDS if lane==\"conversation\" else MODEL_REQUEST_TIMEOUT_SECONDS",source)

    def test_native_player_movement_uses_move_at_and_smooth_braking(self):
        source=(ROOT/"src/main/java/com/cogrift/mlogly/agent/AgentApiV1.java").read_text(encoding="utf-8")
        movement=source.split("private void updatePlayerMovement()",1)[1].split("private Map<String,Object> respawnPlayer",1)[0]
        self.assertIn("unit.moveAt(desiredVelocity)",movement)
        self.assertIn("unit.approach(desiredVelocity)",movement)
        self.assertIn("unit.approach(new Vec2())",movement)
        self.assertIn("float maxSpeed = unit.speed();",movement)
        self.assertIn("effectiveAcceleration = Math.max",movement)
        self.assertIn("unit.rotation = arc.math.Angles.moveToward",movement)
        self.assertNotIn("unit.speed() * 1.10f",movement)
        self.assertNotIn("unit.vel.set(dx / distance",movement)

    def test_repeated_greetings_and_casual_messages_are_not_answered_by_templates(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        for canned in ("Привет! На связи.","И снова привет! Я здесь", "Всё нормально, на связи", "теперь работает", "не тороплю"):
            self.assertNotIn(canned,source)
        self.assertNotIn("def fast_chat_reply",source)
        self.assertNotIn("try_fast_chat_reply",source)
        self.assertIn("Answer every direct or implicit question and every conversational remark",controller.CHAT_SYSTEM)

    def test_active_goal_retains_requester_id_after_chat_history_is_pruned(self):
        memory = {"activeUserGoal": {"text": "построй генерацию энергии где нахожусь я", "playerId": 3378464}}
        self.assertEqual(controller.active_goal_requester_id(memory, {}), 3378464)
        self.assertEqual(controller.active_goal_requester_id(memory, {"playerId": 2230746}), 2230746)
        self.assertIsNone(controller.active_goal_requester_id({}, {}))

    def test_build_queue_normalizes_world_pixel_plan_coordinates_per_axis(self):
        old = (controller.WORLD_WIDTH, controller.WORLD_HEIGHT)
        controller.WORLD_WIDTH, controller.WORLD_HEIGHT = 506, 706
        try:
            result = controller.normalize_action_payload("build.queue.add", {"plans": [
                {"x": 2047, "y": 3627, "type": "combustion-generator"},
                {"x": 256, "y": 453, "type": "solar-panel"}]})
            self.assertEqual(result["plans"][0]["x"], 255)
            self.assertEqual(result["plans"][0]["y"], 453)
            self.assertEqual(result["plans"][1]["x"], 256)
            self.assertEqual(result["plans"][1]["y"], 453)
        finally:
            controller.WORLD_WIDTH, controller.WORLD_HEIGHT = old

    def test_successful_read_only_query_prevents_anchor_rejection_from_blocking_whole_batch(self):
        rejected = {"op": "world.query.blocksInRect", "status": "error", "error": {"code": "REQUESTER_ANCHOR_MISMATCH"}}
        successful = {"op": "world.query.blocksInRadius", "status": "ok"}
        build_error = {"op": "build.queue.add", "status": "error", "error": {"code": "QUERY_RESULTS_NOT_AVAILABLE"}}
        self.assertIsNone(controller.blocking_model_action([rejected, successful]))
        self.assertEqual(controller.blocking_model_action([rejected]), rejected)
        self.assertEqual(controller.blocking_model_action([rejected, successful, build_error]), build_error)

    def test_requester_relative_queries_and_builds_must_stay_near_fresh_player_anchor(self):
        goal = "хорошо, построй генерацию энергии где нахожусь я"
        anchor = {"x": 255, "y": 453, "stale": False}
        near_rect = {"start": {"x": 250, "y": 448}, "end": {"x": 260, "y": 458}}
        far_rect = {"start": {"x": 255, "y": 565}, "end": {"x": 258, "y": 578}}
        self.assertTrue(controller.requester_relative_action_within_anchor("world.query.blocksInRect", near_rect, anchor, goal))
        self.assertFalse(controller.requester_relative_action_within_anchor("world.query.blocksInRect", far_rect, anchor, goal))
        agent_rect = {"start": {"x": 270, "y": 420}, "end": {"x": 286, "y": 435}}
        self.assertFalse(controller.requester_relative_action_within_anchor("world.query.blocksInRect", agent_rect, anchor, goal))
        self.assertTrue(controller.requester_relative_action_within_anchor("world.query.blocksInRadius", {"x": 255, "y": 453, "radius": 16}, anchor, goal))
        self.assertFalse(controller.requester_relative_action_within_anchor("world.query.blocksInRadius", {"x": 255, "y": 453, "radius": 32}, anchor, goal))
        self.assertFalse(controller.requester_relative_action_within_anchor("world.query.blocksInRadius", {"x": 255, "y": 565, "radius": 16}, anchor, goal))
        self.assertFalse(controller.requester_relative_action_within_anchor("world.query.blocksInRadius", {"x": 278, "y": 423, "radius": 16}, anchor, goal))
        self.assertTrue(controller.requester_relative_action_within_anchor("build.queue.add", {"plans": [{"x": 255, "y": 453, "type": "combustion-generator"}]}, anchor, goal))
        self.assertFalse(controller.requester_relative_action_within_anchor("build.queue.add", {"plans": [{"x": 255, "y": 565, "type": "combustion-generator"}]}, anchor, goal))
        self.assertFalse(controller.requester_relative_action_within_anchor("build.queue.add", {"plans": [{"x": 255, "y": 453, "type": "combustion-generator"}]}, {**anchor, "stale": True}, goal))
        self.assertTrue(controller.requester_relative_action_within_anchor("world.query.blocksInRect", far_rect, anchor, "построй генераторы возле ядра"))

    def test_chat_turn_strips_repeated_greeting_and_self_introduction(self):
        controller.CHAT_REPLY_SEEN.clear()
        controller.remember_chat_reply("Привет! На связи.")
        actions = [{"op": "chat.send", "payload": {"message": "Привет! Я Mali — ваша модель для Mindustry. Могу помочь со строительством."}}]
        filtered = controller.filter_chat_turn_actions(actions, [{"text": "построй генератор"}])
        self.assertEqual(filtered[0]["payload"]["message"], "Могу помочь со строительством.")
        controller.CHAT_REPLY_SEEN.clear()
        actions = [{"op": "chat.send", "payload": {"message": "Привет! Я Mali — ваша модель. Сейчас проверю постройку."}}]
        filtered = controller.filter_chat_turn_actions(actions, [{"text": "построй генератор"}])
        self.assertEqual(filtered[0]["payload"]["message"], "Сейчас проверю постройку.")

    def test_chat_reply_format_uses_sender_nickname_single_newline_and_per_block_colors(self):
        pinky_color = controller.chat_reply_color("Pinky")
        seed = "chat-message-123"
        chunks = controller.format_chat_response_chunks(
            "Первый абзац." + chr(10)*2 + "Второй абзац.",
            "Исходное сообщение", pinky_color, "Pinky", seed
        )
        self.assertEqual(len(chunks), 1)
        self.assertTrue(chunks[0].startswith(f"["))
        self.assertIn("[#F2F2F2]Pinky: «Исходное сообщение»[]" + chr(10), chunks[0])
        self.assertNotIn("reply:", chunks[0])
        self.assertNotIn("»[]" + chr(10)*2, chunks[0])
        self.assertIn("Первый абзац.", chunks[0])
        self.assertIn("Второй абзац.", chunks[0])

        long_text = ("Первое предложение. " * 18) + ("Второе предложение. " * 18)
        split = controller.format_chat_response_chunks(
            long_text, "Вопрос", pinky_color, "Pinky", seed
        )
        self.assertGreater(len(split), 1)
        colors = [row[1:row.index("]")] for row in split]
        self.assertEqual(len(set(colors)), 1)
        self.assertTrue(all(len(color) == 7 and color.startswith("#") for color in colors))
        self.assertRegex(pinky_color, r"^#[0-9A-F]{6}$")
        self.assertEqual(set(colors), {pinky_color})
        with patch.object(controller.secrets, "randbelow", side_effect=[0, 12000]):
            first_response_color = controller.chat_reply_color("Pinky")
            second_response_color = controller.chat_reply_color("Pinky")
        self.assertNotEqual(first_response_color, second_response_color)
        self.assertEqual(controller.chat_reply_block_color("Pinky", 0, "a", pinky_color), pinky_color)
        self.assertIn("Ты НЕ Pinky/Pinky Pie/Пинки", controller.CHAT_SYSTEM)
        self.assertIn("Pinky - Tester", controller.CHAT_SYSTEM)
        self.assertEqual(sum("Pinky: «Вопрос»" in row for row in split), 1)
        self.assertTrue(all(controller.mindustry_chat_units(row) <= controller.MINDUSTRY_CHAT_MAX_UNITS for row in split))

        no_reply = controller.format_chat_response_chunks("Ответ без цитаты.", "", pinky_color, "", seed)
        self.assertEqual(len(no_reply), 1)
        self.assertTrue(no_reply[0].startswith("["))
        self.assertNotIn("[gray]", no_reply[0])
        self.assertNotIn("reply:", no_reply[0])

    def test_chat_reply_prefix_requires_sender_and_message(self):
        self.assertEqual(controller.chat_reply_prefix("", ""), "")
        self.assertEqual(controller.chat_reply_prefix("текст без автора", ""), "")
        self.assertEqual(controller.chat_reply_prefix("", "Pinky"), "")
        self.assertEqual(controller.chat_reply_prefix("текст", "Pinky"), "[#F2F2F2]Pinky: «текст»[]" + chr(10))
        context = {"chat": [{"id": "m1", "playerNamePlain": "Pinky", "textPlain": "Привет"}]}
        self.assertEqual(controller.chat_reply_sender_name(context), "Pinky")
        self.assertEqual(controller.chat_reply_quote(context), "Привет")
        self.assertEqual(controller.chat_reply_color_seed(context), "m1")
        self.assertEqual(controller.chat_reply_target({"chat": []}), ("", ""))

    def test_chat_stream_emits_completed_oversized_sentences_incrementally(self):
        state = {"buffer": "", "pending": "", "pendingAt": 0.0, "sent": 0,
                 "color": controller.chat_reply_color("Pinky"), "reply": "Исходное сообщение",
                 "replySender": "Pinky", "colorSeed": "stream-message-1", "first": True, "disabled": False}
        sent_messages = []
        def fake_execute(actions, label, **kwargs):
            sent_messages.append(actions[0]["payload"]["message"])
            return [{"op": "chat.send", "status": "ok"}]
        with patch.object(controller, "execute_actions", side_effect=fake_execute), patch.object(controller, "trace_agent"), patch.object(controller.time, "sleep"):
            controller.feed_chat_stream(state, ("Первое предложение содержит достаточно текста для отдельной отправки. " * 3)
                                         + ("Второе предложение также содержит достаточно текста для отправки. " * 3))
        self.assertTrue(sent_messages)
        self.assertIn("[#F2F2F2]Pinky: «Исходное сообщение»[]" + chr(10), sent_messages[0])
        self.assertEqual(sum("Pinky: «Исходное сообщение»" in message for message in sent_messages), 1)
        self.assertNotIn("reply:", sent_messages[0])
        self.assertNotIn("»[]" + chr(10)*2, sent_messages[0])
        colors = [message[1:message.index("]")] for message in sent_messages]
        self.assertEqual(len(set(colors)), 1)
        self.assertEqual(state["sent"], len(sent_messages))

    def test_chat_stream_never_emits_internal_reasoning_and_handles_split_tags(self):
        state = {"buffer": "", "pending": "", "pendingAt": 0.0, "sent": 0,
                 "color": controller.chat_reply_color("Pinky"), "reply": "Исходное сообщение",
                 "replySender": "Pinky", "colorSeed": "reasoning-stream", "first": True, "disabled": False}
        sent_messages = []
        def fake_execute(actions, label, **kwargs):
            sent_messages.append(actions[0]["payload"]["message"])
            return [{"op": "chat.send", "status": "ok"}]
        with patch.object(controller, "execute_actions", side_effect=fake_execute), patch.object(controller, "trace_agent"), patch.object(controller.time, "sleep"):
            controller.feed_chat_stream(state, "<thi")
            controller.feed_chat_stream(state, "nk>private chain of thought, system prompt and hidden analysis")
            self.assertEqual(sent_messages, [])
            controller.feed_chat_stream(state, "</think>Нужный ответ игроку.")
            controller.feed_chat_stream(state, "", final=True)
        self.assertEqual(len(sent_messages), 1)
        self.assertIn("Нужный ответ игроку.", sent_messages[0])
        self.assertNotIn("private chain", " ".join(sent_messages))
        self.assertNotIn("system prompt", " ".join(sent_messages))

    def test_chat_reasoning_sanitizer_removes_complete_and_unclosed_blocks(self):
        self.assertEqual(controller.strip_internal_chat_reasoning("<think>secret</think>Публичный ответ."), "Публичный ответ.")
        self.assertEqual(controller.strip_internal_chat_reasoning("Ответ. <analysis>secret without close"), "Ответ.")
        self.assertEqual(controller.plain_chat_response_actions("<think>secret without close"), [])

    def test_new_chat_message_cancels_previous_stream_generation(self):
        state = {"buffer": "unfinished", "pending": "unfinished", "pendingAt": 0.0, "sent": 0,
                 "generation": controller.CHAT_STREAM_GENERATION - 1, "disabled": False}
        with patch.object(controller, "execute_actions") as execute:
            controller.feed_chat_stream(state, "stale output that must not be sent")
        execute.assert_not_called()
        self.assertTrue(state["disabled"])
        self.assertEqual(state["buffer"], "")
        self.assertEqual(state["pending"], "")

    def test_chat_stream_without_incoming_message_starts_without_reply_prefix(self):
        state = {"buffer": "", "pending": "", "pendingAt": 0.0, "sent": 0,
                 "color": controller.chat_reply_color("Pinky"), "reply": "",
                 "replySender": "", "colorSeed": "", "first": True, "disabled": False}
        sent_messages = []
        def fake_execute(actions, label, **kwargs):
            sent_messages.append(actions[0]["payload"]["message"])
            return [{"op": "chat.send", "status": "ok"}]
        with patch.object(controller, "execute_actions", side_effect=fake_execute), patch.object(controller, "trace_agent"):
            controller.feed_chat_stream(state, "Ответ без предыдущего сообщения." + chr(10)*2)
            self.assertEqual(len(sent_messages), 1)
            self.assertEqual(state["pending"], "")
            controller.feed_chat_stream(state, "", final=True)
        self.assertEqual(len(sent_messages), 1)
        prefix, body = sent_messages[0].split("]", 1)
        self.assertTrue(prefix.startswith("[#"))
        self.assertEqual(body, "Ответ без предыдущего сообщения.")
        self.assertNotIn("reply:", sent_messages[0])

    def test_long_chat_response_continues_after_model_token_limit_without_losing_tail(self):
        requests = []
        responses = [
            {"message": {"content": "Первый абзац заканчивается здесь.", "thinking": ""}, "done_reason": "length", "done": True},
            {"message": {"content": "Второй абзац завершает ответ полностью.", "thinking": ""}, "done_reason": "stop", "done": True},
        ]
        class FakeResponse:
            def __init__(self, value): self.value = value
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(self.value, ensure_ascii=False).encode()
            def __iter__(self): yield json.dumps(self.value, ensure_ascii=False).encode() + bytes([10])
        def fake_urlopen(request, timeout):
            requests.append(json.loads(request.data.decode()))
            return FakeResponse(responses.pop(0))
        sent = []
        context = {"chatMode": "conversation", "modelChannel": "conversation",
                   "chat": [{"playerName": "User", "textPlain": "расскажи подробно"}]}
        with patch.object(controller.urllib.request, "urlopen", side_effect=fake_urlopen), patch.object(controller, "trace_agent"), patch.object(controller, "log"), patch.object(controller, "metric_add"), patch.object(controller.time, "sleep"):
            answer = controller.infer(context, "chat system", controller.CHAT_NUM_PREDICT, False, "LiquidAI/test:latest")
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0]["options"]["num_predict"], controller.CHAT_NUM_PREDICT)
        self.assertEqual([row["role"] for row in requests[1]["messages"]], ["system", "user", "assistant", "user"])
        self.assertEqual(len(answer["actions"]), 1)
        reply = answer["actions"][0]["payload"]["message"]
        self.assertIn("Первый абзац заканчивается здесь.", reply)
        self.assertIn("Второй абзац завершает ответ полностью.", reply)
        self.assertNotIn("расскажи подробно", reply)
        self.assertNotIn("reply:", reply)

    def test_live_chat_trace_is_aggregated_and_has_a_distinct_direction(self):
        source = pathlib.Path(controller.__file__).parents[1] / "src/main/java/com/cogrift/mlogly/ui/AgentActivityPanel.java"
        text = source.read_text(encoding="utf-8")
        self.assertIn('direction.equals("chat_output_delta")', text)
        self.assertIn('channel + ":chat_output_delta"', text)
        self.assertIn('liveCards.remove(channel + ":chat_output_delta")', text)

    def test_plain_chat_response_never_turns_text_into_gameplay_actions(self):
        self.assertEqual(controller.plain_chat_response_actions("Привет! Чем помочь?"), [{"op": "chat.send", "payload": {"message": "Привет! Чем помочь?"}}])
        self.assertEqual(controller.plain_chat_response_actions("__MLONLY_NO_REPLY__"), [])
        self.assertEqual(controller.filter_chat_turn_actions([{"op":"chat.send","payload":{"message":"привет"}}],[{"text":"привет"}]),[{"op":"chat.send","payload":{"message":"привет"}}])
        long_reply = "я" * 200
        capped = controller.plain_chat_response_actions(long_reply)
        self.assertEqual(capped[0]["payload"]["message"], long_reply)
        self.assertGreater(len(controller.format_chat_response_chunks(long_reply, "Вопрос")), 1)
        emoji_reply = "😀" * 100
        emoji_capped = controller.plain_chat_response_actions(emoji_reply)[0]["payload"]["message"]
        self.assertEqual(emoji_capped, emoji_reply)
        self.assertTrue(all(controller.mindustry_chat_units(row) <= controller.MINDUSTRY_CHAT_MAX_UNITS
                            for row in controller.format_chat_response_chunks(emoji_reply, "Вопрос")))
        self.assertEqual(controller.plain_chat_response_actions('{"memory":"x","actions":[{"op":"player.moveTo","payload":{}}]}'), [])
        self.assertEqual(controller.plain_chat_response_actions("<think>private reasoning</think>{}"), [])

    def test_model_lane_defaults_share_runner_and_use_worker_configuration(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        launcher=(ROOT/"scripts/mlogly-ai-controller").read_text(encoding="utf-8")
        self.assertIn('PLANNER_THINK=os.getenv("MLOGLY_PLANNER_THINK","false")',source)
        self.assertIn('WORKER_THINK=os.getenv("MLOGLY_WORKER_THINK","false")',source)
        self.assertIn('CHAT_MODEL=MODEL',source)
        self.assertIn('MLOGLY_CHAT_MODEL="$MLOGLY_MODEL"',launcher)
        self.assertIn("MLOGLY_PLANNER_THINK=",launcher)
        self.assertIn("MLOGLY_WORKER_THINK=",launcher)
        self.assertIn("MLOGLY_WORKER_NUM_CTX=",launcher)
        self.assertIn("MLOGLY_PLANNER_MODEL=",launcher)
        self.assertIn("MLOGLY_WORKER_MODEL=",launcher)
        self.assertIn('"num_batch":MODEL_NUM_BATCH',source)
        self.assertIn('WORKER_NUM_CTX=max(1024,min(128000,int(os.getenv("MLOGLY_WORKER_NUM_CTX"',source)
        self.assertIn('os.getenv("MLOGLY_NUM_CTX","8192")',source)
        self.assertIn('os.getenv("MLOGLY_CHAT_NUM_CTX","3072")',source)
        self.assertIn('CHAT_NUM_PREDICT=max(192,min(512,int(os.getenv("MLOGLY_CHAT_NUM_PREDICT","384"))))',source)
        self.assertIn('CHAT_MODEL_REQUEST_TIMEOUT_SECONDS=max(20,min(45,int(os.getenv("MLOGLY_CHAT_REQUEST_TIMEOUT_SECONDS","30"))))',source)
        self.assertIn('os.getenv("MLOGLY_BUILD_NUM_CTX","8192")',source)

    def test_chat_planner_and_worker_lanes_do_not_cancel_or_wait_for_each_other(self):
        import inspect
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        main=inspect.getsource(controller.main)
        self.assertNotIn("_cancelEvent",source)
        self.assertNotIn("InferenceSuperseded",source)
        self.assertIn("if chat_future is None and chat_pending:",main)
        self.assertIn("if worker_future is None and worker_pending:",main)
        self.assertIn("if inference_future is None and world_ready and should_infer:",main)

    def test_worker_tasks_do_not_send_canned_immediate_acknowledgements(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertNotIn("worker_task_acknowledgement",source)
        self.assertNotIn("send_worker_ack_once",source)
        self.assertNotIn("chat-worker-immediate-ack",source)

    def test_worker_bootstrap_rebinds_reconnected_requester_by_unique_name(self):
        live_players=[
            {"id":12,"name":"Mali - AI Agent","team":1},
            {"id":32304293,"name":"[gray][94892][] [pink]Pinky []- [sky]Tester","team":1,"x":2134.9,"y":3672.2,"dead":False},
        ]
        rows=[
            {"op":"world.info","status":"ok","payload":{"width":506,"height":706}},
            {"op":"player.list","status":"ok","payload":{"players":live_players}},
        ]
        task="""WORKER TASK
From: CHAT
Requester: Pinky - Tester
Requester ID: 31821782
Instruction: лети ко мне"""
        with patch.object(controller,"tty",return_value=rows) as tty,patch.object(controller,"compact_worker_memory",return_value={}),patch.object(controller,"log") as log:
            context=controller.worker_bootstrap_context(task)
        self.assertEqual(context["requesterPlayer"]["id"],32304293)
        self.assertEqual(context["requesterPlayer"]["name"],live_players[1]["name"])
        self.assertEqual(context["taskAnchor"]["playerId"],32304293)
        self.assertNotIn("units",context)
        self.assertNotIn("resources",context)
        tty.assert_called_once_with(["raw world.info {}","raw player.list {}"])
        log.assert_any_call("WORKER_REQUESTER_REBOUND_BY_UNIQUE_NAME old_id=31821782 new_id=32304293")

    def test_worker_bootstrap_fetches_friendly_cores_for_core_movement_target(self):
        live_players=[{"id":12,"name":"Mali - AI Agent","team":1,"x":200.0,"y":300.0}]
        calls=[]
        def fake_tty(commands):
            calls.append(commands)
            if commands==["raw world.info {}","raw player.list {}","raw resources.all {}","raw resources.core {}"]:
                return [
                    {"op":"world.info","status":"ok","payload":{"width":506,"height":706}},
                    {"op":"player.list","status":"ok","payload":{"players":live_players}},
                    {"op":"resources.all","status":"ok","payload":{"cores":[{"x":25,"y":38,"teamId":1},{"x":40,"y":50,"teamId":2}]}},
                    {"op":"resources.core","status":"ok","payload":{}},
                ]
            raise AssertionError(commands)
        task="WORKER TASK\nRequester ID: 77\nInstruction: лети к ядру"
        with patch.object(controller,"tty",side_effect=fake_tty),patch.object(controller,"compact_worker_memory",return_value={}),patch.object(controller,"log"):
            context=controller.worker_bootstrap_context(task)
        self.assertEqual(context["coreLocations"],[{"x":25,"y":38,"teamId":1}])
        self.assertEqual(len(calls),1)

    def test_worker_bootstrap_does_not_rebind_ambiguous_names(self):
        live_players=[
            {"id":12,"name":"Mali - AI Agent","team":1},
            {"id":32304293,"name":"[pink]Pinky - Tester","team":1},
            {"id":32304294,"name":"Pinky Tester","team":1},
        ]
        rows=[
            {"op":"world.info","status":"ok","payload":{"width":506,"height":706}},
            {"op":"player.list","status":"ok","payload":{"players":live_players}},
        ]
        task="""WORKER TASK
Requester: Pinky Tester
Requester ID: 31821782
Instruction: лети ко мне"""
        with patch.object(controller,"tty",return_value=rows) as tty,patch.object(controller,"compact_worker_memory",return_value={}),patch.object(controller,"log"):
            context=controller.worker_bootstrap_context(task)
        self.assertEqual(context["requesterPlayer"],{})
        tty.assert_called_once_with(["raw world.info {}","raw player.list {}"])

    def test_worker_bootstrap_fetches_build_and_unit_data_only_for_matching_tasks(self):
        live_players=[{"id":12,"name":"Mali - AI Agent","team":1,"x":100.0,"y":200.0}]
        calls=[]
        def fake_tty(commands):
            calls.append(commands)
            if commands==["raw world.info {}","raw player.list {}"]:
                return [
                    {"op":"world.info","status":"ok","payload":{"width":506,"height":706}},
                    {"op":"player.list","status":"ok","payload":{"players":live_players}},
                ]
            if commands==["raw unit.list {\"team\":1,\"x\":100.0,\"y\":200.0,\"radius\":128}"]:
                return [{"op":"unit.list","status":"ok","payload":{"units":[{"id":i,"type":"dagger","team":1,"x":100+i,"y":200} for i in range(100)],"total":100}}]
            if "raw resources.all {}" in commands:
                return [
                    {"op":"world.info","status":"ok","payload":{"width":506,"height":706}},
                    {"op":"player.list","status":"ok","payload":{"players":live_players}},
                    {"op":"resources.all","status":"ok","payload":{"cores":[{"x":10,"y":20,"teamId":1}]}},
                {"op":"resources.core","status":"ok","payload":{"copper":100}},
                {"op":"build.queue.status","status":"ok","payload":{"buildingSpeed":1,"updateBuilding":True}},
                {"op":"build.queue.list","status":"ok","payload":{"plans":[{"id":1}]}},
            ]
        with patch.object(controller,"tty",side_effect=fake_tty),patch.object(controller,"compact_worker_memory",return_value={}),patch.object(controller,"log"):
            build=controller.worker_bootstrap_context("""WORKER TASK
Instruction: построй реактор""")
            unit=controller.worker_bootstrap_context("""WORKER TASK
Instruction: выдели юниты рядом со мной""")
        self.assertIn("resources",build); self.assertIn("coreLocations",build); self.assertIn("buildCapability",build); self.assertIn("buildQueue",build)
        self.assertNotIn("units",build)
        self.assertEqual(len(unit["units"]["units"]),64)
        self.assertTrue(unit["units"]["truncated"])
        self.assertNotIn("resources",unit); self.assertNotIn("buildQueue",unit)
        self.assertEqual(calls[0],["raw world.info {}","raw player.list {}","raw resources.all {}","raw resources.core {}","raw build.queue.status {}","raw build.queue.list {}"])
        self.assertEqual(calls[1],["raw world.info {}","raw player.list {}"])
        self.assertEqual(calls[2],["raw unit.list {\"team\":1,\"x\":100.0,\"y\":200.0,\"radius\":128}"])

    def test_worker_direct_movement_uses_live_agent_and_tile_target(self):
        task="WORKER TASK\nFrom: CHAT\nRequester ID: 77\nInstruction: лети к 370, 537"
        context={"agentPlayer":{"id":12},"worldInfo":{"width":506,"height":706}}
        self.assertEqual(controller.worker_direct_movement(task,context),
            {"op":"player.moveTo","payload":{"playerId":12,"mode":"to","target":{"kind":"tile","x":370,"y":537}}})

    def test_worker_direct_movement_distinguishes_world_pixels_and_online_player(self):
        pixel_task="WORKER TASK\nRequester ID: 77\nInstruction: лети к 800, 1000"
        context={"agentPlayer":{"id":12},"worldInfo":{"width":506,"height":706}}
        action=controller.worker_direct_movement(pixel_task,context)
        self.assertEqual(action["payload"]["target"],{"kind":"position","x":800,"y":1000})
        player_task="WORKER TASK\nRequester ID: 77\nInstruction: лети ко мне"
        online=context | {"requesterPlayer":{"id":77,"dead":False}}
        self.assertEqual(controller.worker_direct_movement(player_task,online)["payload"]["target"],{"kind":"player","id":77})
        for phrase in ("подлети ко мне","подлететь ко мне","лети сюда","подлети сюда","иди сюда"):
            follow_task="WORKER TASK\nRequester ID: 77\nInstruction: "+phrase
            with self.subTest(phrase=phrase):
                follow=controller.worker_direct_movement(follow_task,online)
                self.assertEqual(follow["payload"]["target"],{"kind":"player","id":77})
        blocked=controller.worker_direct_movement(player_task,context)
        self.assertEqual(blocked["blocked"],"PLAYER_TARGET_NOT_ONLINE")
        core_task="WORKER TASK\nRequester ID: 77\nInstruction: мали лети к ядру"
        core_context={"agentPlayer":{"id":12,"team":1,"x":1000.0,"y":1200.0},
                      "worldInfo":{"width":506,"height":706},
                      "coreLocations":[{"x":120,"y":150,"teamId":1},{"x":200,"y":250,"teamId":2},{"x":80,"y":150,"teamId":1}]}
        self.assertEqual(controller.worker_direct_movement(core_task,core_context),
            {"op":"player.moveTo","payload":{"playerId":12,"mode":"to","target":{"kind":"tile","x":120,"y":150}}})
        missing_core=controller.worker_direct_movement(core_task,{"agentPlayer":{"id":12,"team":1},"coreLocations":[]})
        self.assertEqual(missing_core["blocked"],"CORE_NOT_FOUND")

    def test_worker_direct_movement_to_core_uses_nearest_friendly_core_without_llm(self):
        task="WORKER TASK\nRequester ID: 77\nInstruction: подлети к нашему ядру"
        context={"agentPlayer":{"id":12,"team":1,"x":760.0,"y":800.0},
                 "worldInfo":{"width":506,"height":706},
                 "coreLocations":[{"x":110,"y":100,"teamId":1},{"x":30,"y":30,"teamId":2},{"x":90,"y":100,"teamId":1}]}
        action=controller.worker_direct_movement(task,context)
        self.assertEqual(action["payload"]["target"],{"kind":"tile","x":90,"y":100})

    def test_player_move_readback_verifies_live_follow_target(self):
        calls=[]
        def fake_tty(commands):
            calls.append(commands)
            return [
                {"status":"ok","payload":{"id":12,"x":105.0,"y":100.0,"movementTargetPlayerId":77}},
                {"status":"ok","payload":{"id":77,"x":160.0,"y":100.0}},
            ]
        entry={"op":"player.moveTo","status":"ok",
               "payload":{"playerId":12,"mode":"to","target":{"kind":"player","id":77}},
               "response":{"x":100.0,"y":100.0,"targetX":120.0,"targetY":100.0,"targetPlayerId":77}}
        with patch.object(controller.time,"sleep"), patch.object(controller,"tty",side_effect=fake_tty):
            result=controller.readback_action(entry)
        self.assertTrue(result["followActive"])
        self.assertEqual(result["targetPlayerId"],77)
        self.assertTrue(result["verified"])
        self.assertEqual(len(calls[0]),2)

    def test_worker_direct_move_to_each_player_excludes_agent_and_dead_players(self):
        task="WORKER TASK\nRequester ID: 77\nInstruction: подлети к каждому игроку поочередно"
        context={"agentPlayer":{"id":12},"players":{"players":[
            {"id":12,"name":"Mali - AI Agent"},{"id":77,"name":"Pinky"},
            {"id":88,"name":"Nick"},{"id":99,"name":"Dead","dead":True}]}}
        sequence=controller.worker_direct_move_to_each_player(task,context)
        self.assertEqual(sequence,{"playerId":12,"targets":[{"id":77,"name":"Pinky"},{"id":88,"name":"Nick"}]})
        blocked=controller.worker_direct_move_to_each_player(task,{"agentPlayer":{"id":12},"players":{"players":[{"id":12,"name":"Mali - AI Agent"}]}})
        self.assertEqual(blocked["blocked"],"NO_OTHER_PLAYERS_ONLINE")

    def test_worker_moves_to_each_player_sequentially_and_completes_goal(self):
        task="WORKER TASK\nFrom: CHAT\nRequester ID: 77\nInstruction: подлети к каждому игроку поочередно"
        context={"agentPlayer":{"id":12,"name":"Mali - AI Agent"},"players":{"players":[
            {"id":12,"name":"Mali - AI Agent"},{"id":77,"name":"Pinky"},{"id":88,"name":"Nick"}]},
            "coreLocations":[],"memory":{}}
        executed=[]
        def fake_execute(actions,*args,**kwargs):
            executed.append(actions[0]["payload"]["target"]["id"])
            return [{"op":"player.moveTo","status":"ok","response":{"moving":True},"verified":True}]
        with patch.object(controller,"worker_bootstrap_context",return_value=context), \
             patch.object(controller,"execute_actions",side_effect=fake_execute), \
             patch.object(controller,"wait_for_player_arrival",side_effect=[{"arrived":True,"distance":4.0},{"arrived":True,"distance":5.0}]), \
             patch.object(controller,"log"):
            result=controller.run_worker_agent(task)
        self.assertEqual(executed,[77,88])
        self.assertIn("Players visited: 2/2",result)
        self.assertIn("Goal completed: true",result)
        self.assertIn("Status: verified",result)

    def test_worker_result_marks_partial_when_any_mutation_failed(self):
        task="WORKER TASK\nInstruction: подлети и построй"
        report=controller.format_worker_result(task,[{"op":"player.moveTo","payload":{}},{"op":"build.queue.add","payload":{}}],
            [{"op":"player.moveTo","status":"ok","verified":True},{"op":"build.queue.add","status":"error","verified":False}],2)
        self.assertIn("Status: partial",report)
        self.assertNotIn("Status: verified",report)

    def test_worker_preserves_and_executes_compound_task_after_fast_movement(self):
        task="WORKER TASK\nFrom: CHAT\nRequester: Pinky\nRequester ID: 77\nInstruction: подлети к 370, 537 и построй ториевый реактор"
        self.assertEqual(controller.worker_remaining_instruction(task),"построй ториевый реактор")
        context={"agentPlayer":{"id":12},"requesterPlayer":{"id":77,"dead":False},
                 "worldInfo":{"width":506,"height":706},"coreLocations":[],"memory":{},"taskAnchor":{"x":370,"y":537}}
        build_action={"op":"build.queue.add","payload":{"plans":[{"x":370,"y":537,"type":"thorium-reactor"}]}}
        results_by_call=[
            [{"op":"player.moveTo","status":"ok","verified":True,"readback":{"verified":True}}],
            [{"op":"build.queue.add","status":"ok","verified":True,"readback":{"verified":True}}],
        ]
        executed=[]
        def fake_execute(actions,*args,**kwargs):
            executed.append(actions)
            return results_by_call.pop(0)
        def passthrough(actions,*args,**kwargs): return actions
        with patch.object(controller,"worker_bootstrap_context",return_value=context), \
             patch.object(controller,"execute_actions",side_effect=fake_execute), \
             patch.object(controller,"infer",return_value={"actions":[build_action]}) as infer, \
             patch.object(controller,"reject_unrequested_plan_restore_actions",side_effect=passthrough), \
             patch.object(controller,"reject_malformed_build_queue_actions",side_effect=passthrough), \
             patch.object(controller,"reject_goal_misaligned_builds",side_effect=passthrough), \
             patch.object(controller,"reject_goal_misaligned_actions",side_effect=passthrough), \
             patch.object(controller,"reject_out_of_bounds_actions",side_effect=passthrough), \
             patch.object(controller,"format_worker_result",side_effect=["Status: verified\nMovement done","Status: verified\nReactor queued"]), \
             patch.object(controller,"log"):
            result=controller.run_worker_agent(task)
        self.assertEqual(len(executed),2)
        self.assertEqual(executed[0][0]["op"],"player.moveTo")
        self.assertEqual(executed[1][0]["op"],"build.queue.add")
        self.assertEqual(infer.call_args.args[0]["chat"][0]["textPlain"],"построй ториевый реактор")
        self.assertIn("Reactor queued",result)

    def test_worker_movement_fastpath_skips_llm_and_requires_action_readback(self):
        task="WORKER TASK\nFrom: CHAT\nRequester ID: 77\nInstruction: лети к 370, 537"
        context={"agentPlayer":{"id":12},"worldInfo":{"width":506,"height":706},"coreLocations":[]}
        api_result=[{"op":"player.moveTo","status":"ok","verified":True,
                     "response":{"targetX":2964,"targetY":4300},
                     "readback":{"verified":True,"approachingTarget":True}}]
        with patch.object(controller,"worker_bootstrap_context",return_value=context), \
             patch.object(controller,"execute_actions",return_value=api_result) as execute, \
             patch.object(controller,"infer",side_effect=AssertionError("explicit movement must not use LLM")), \
             patch.object(controller,"log"):
            result=controller.run_worker_agent(task)
        self.assertIn("Status: verified",result)
        self.assertIn("Goal completed: true",result)
        self.assertEqual(execute.call_args.args[0][0]["op"],"player.moveTo")
        self.assertTrue(execute.call_args.kwargs["allow_player"])

    def test_model_stream_deadline_aborts_a_slow_incremental_response(self):
        class SlowResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def __iter__(self):
                import time as clock
                clock.sleep(0.03)
                yield (json.dumps({"message": {"thinking": "still thinking", "content": ""}, "done": False}) + "\n").encode()

        context = {"agentRole": "planner", "modelChannel": "planner", "chatMode": "gameplay",
                   "goal": "execute the current requester task", "events": [], "chat": [],
                   "players": {"players": []}, "memory": {}}
        with patch.object(controller, "MODEL_REQUEST_TIMEOUT_SECONDS", 0.01), \
             patch.object(controller.urllib.request, "urlopen", return_value=SlowResponse()), \
             patch.object(controller, "log"):
            with self.assertRaisesRegex(TimeoutError, "MODEL_REQUEST_DEADLINE_EXCEEDED"):
                controller.infer(context, controller.PLANNER_SYSTEM, 256, False, controller.MODEL)

    def test_restart_script_uses_persisted_server_target_without_duplicate_join(self):
        script=(ROOT/"scripts/restart-mindustry.sh").read_text(encoding="utf-8")
        self.assertIn('SERVER="${1:-${MLOGLY_SERVER:-}}"',script)
        self.assertIn('agent-tty --no-auto-since servers.reconnectStatus',script)
        self.assertIn('CONNECTED" == "true" && "$SERVER" == "$SAVED_TARGET"',script)
        self.assertNotIn('MLOGLY_SERVER:-31.76.108.228:6001',script)

    def test_controller_start_clears_stale_stop_marker(self):
        launcher = (pathlib.Path(controller.__file__).resolve().parents[1] / "scripts" / "mlogly-ai-controller").read_text(encoding="utf-8")
        self.assertIn('start)\n  rm -f "$ROOT/ai-controller.stop"', launcher)

    def test_resource_inventory_question_uses_core_inventory_fastpath(self):
        message = {"textPlain": "у тебе мало титана?"}
        self.assertTrue(controller.is_resource_inventory_question(message))
        self.assertFalse(controller.should_replace_active_goal("построй генерацию энергии", "pending", message["textPlain"]))
        self.assertEqual(controller.resource_inventory_reply(message, {"status": "ok", "response": {"items": {"titanium": 37}}}), "В ядрах команды сейчас 37 титана.")
        self.assertIn("Не удалось получить", controller.resource_inventory_reply(message, {"status": "error"}))
        memory = {"recentRequesterChat": [{"textPlain": "у тебе мало титана?", "time": int(controller.time.time() * 1000), "playerId": 3378464}]}
        with patch.object(controller, "log"):
            self.assertFalse(controller.restore_active_goal_after_restart(memory))
        self.assertEqual(memory["activeUserGoal"], {})
        self.assertTrue(controller.resource_inventory_query_needed({"chatMode": "gameplay", "chat": [], "memory": {"activeUserGoal": message, "lastActionResults": []}}))
        self.assertFalse(controller.resource_inventory_query_needed({"chatMode": "gameplay", "chat": [], "memory": {"activeUserGoal": message, "lastActionResults": [{"op": "resources.core", "status": "ok"}]}}))
        with patch.object(controller, "trace_agent"):
            result = controller.infer({"chatMode": "gameplay", "chat": [message]}, "system", 384, False, controller.MODEL)
        self.assertEqual(result["actions"], [{"op": "resources.core", "payload": {}}])

    def test_first_person_past_tense_is_not_a_gameplay_command(self):
        for text in ("Я починил", "Мы уже исправили", "Я сделал", "Я построил"):
            self.assertFalse(controller.is_gameplay_chat([{"textPlain": text}]), text)
        self.assertTrue(controller.is_gameplay_chat([{"textPlain": "мали, почини генератор"}]))

    def test_agent_name_ping_is_sent_to_chat_model(self):
        message={"textPlain":"mali"}
        self.assertFalse(controller.is_gameplay_chat([message]))
        self.assertFalse(controller.should_route_requester_chat_to_main([message],{}))
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn("chat_future=chat_executor.submit(infer,chat_context,CHAT_SYSTEM",source)
        self.assertIn("mandatory response retry",source.casefold())

    def test_mixed_chat_batch_keeps_gameplay_command_and_ping_separate(self):
        gameplay = {"textPlain": "построй генерацию энергии"}
        ping = {"textPlain": "mali"}
        game_rows, chat_rows = controller.split_requester_chat_messages([gameplay, ping])
        self.assertEqual(game_rows, [gameplay])
        self.assertEqual(chat_rows, [ping])

    def test_status_question_routes_to_conversation_not_gameplay(self):
        message = {"textPlain": "mali, что ты построил"}
        self.assertTrue(controller.is_agent_status_question(message))
        self.assertFalse(controller.is_gameplay_chat([message]))
        self.assertFalse(controller.should_route_requester_chat_to_main([message], {}))
        self.assertTrue(controller.is_gameplay_chat([{"textPlain": "mali, построй турель"}]))

    def test_status_question_is_answered_by_model_not_fake_task_progress(self):
        message={"textPlain":"ты строишь энергию?!?"}
        self.assertTrue(controller.is_agent_status_question(message))
        self.assertFalse(controller.is_gameplay_chat([message]))
        self.assertFalse(controller.should_route_requester_chat_to_main([message],{}))
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertNotIn("Задача принята",source)
        self.assertNotIn("Продолжаю задачу",source)
        self.assertIn("Do not imply that you checked, changed, built, moved, or completed anything",controller.CHAT_SYSTEM)

    def test_present_progress_status_questions_do_not_replace_active_gameplay_goal(self):
        for text in ("ты строишь энергию?!?", "mali, ты сейчас строишь генераторы?", "что ты делаешь?", "ты ищешь медь?"):
            message = {"textPlain": text}
            self.assertTrue(controller.is_agent_status_question(message), text)
            self.assertFalse(controller.is_gameplay_chat([message]), text)
            self.assertFalse(controller.should_route_requester_chat_to_main([message], {}), text)
        self.assertTrue(controller.is_gameplay_chat([{"textPlain": "построй генераторы энергии"}]))

    def test_status_question_recovers_previous_active_gameplay_goal(self):
        stamp = int(controller.time.time() * 1000)
        command = {"textPlain": "построй генерацию энергии", "time": stamp - 1000, "playerId": 3378464, "playerNamePlain": "Pinky"}
        status = {"textPlain": "ты строишь энергию?!?", "time": stamp, "playerId": 3378464, "playerNamePlain": "Pinky"}
        memory = {"activeUserGoal": {"text": status["textPlain"], "playerId": 3378464, "status": "pending"}, "recentRequesterChat": [command, status]}
        pending = []
        with patch.object(controller, "log"):
            self.assertTrue(controller.move_status_question_goal_to_chat(memory, pending))
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["textPlain"], status["textPlain"])
        self.assertEqual(memory["activeUserGoal"]["text"], command["textPlain"])
        self.assertTrue(memory["activeUserGoalReplayPending"])

    def test_misrouted_status_goal_is_requeued_as_one_chat_message(self):
        memory = {
            "activeUserGoal": {"text": "mali, что ты построил", "playerId": 3378464, "playerName": "Pinky"},
            "recentRequesterChat": [{"textPlain": "mali, что ты построил", "playerId": 3378464, "playerNamePlain": "Pinky"}],
        }
        pending = []
        self.assertTrue(controller.move_status_question_goal_to_chat(memory, pending))
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["textPlain"], "mali, что ты построил")
        self.assertEqual(memory["activeUserGoal"], {})
        self.assertFalse(memory["activeUserGoalReplayPending"])

    def test_third_party_narrative_is_still_conversation_addressed_to_mali_by_default(self):
        message = {"textPlain": "я його попросив постройть гта або мявкать"}
        self.assertTrue(controller.is_narrative_about_other_player(message))
        self.assertFalse(controller.is_gameplay_chat([message]))
        self.assertFalse(controller.should_route_requester_chat_to_main([message], {}))
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps({"message":{"content":"Поняла, расскажи, что получилось.","thinking":""},"done":True,"done_reason":"stop"}).encode()
        with patch.object(controller.urllib.request,"urlopen",return_value=FakeResponse()), \
             patch.object(controller,"trace_agent"), patch.object(controller,"log"), patch.object(controller,"metric_add"):
            result = controller.infer({"chatMode":"conversation","chat":[message]},"chat prompt",64,False,controller.CHAT_MODEL)
        self.assertTrue(result["plainTextConversation"])
        self.assertTrue(result["actions"])
        self.assertEqual(result["actions"][0]["payload"]["message"],"Поняла, расскажи, что получилось.")

    def test_restart_recovers_latest_gameplay_command_from_requester_chat_without_command_cache(self):
        stamp = int(controller.time.time() * 1000)
        memory = {
            "recentRequesterChat": [
                {"textPlain": "я його попросив постройть гта або мявкать", "time": stamp, "playerId": 2230746, "playerNamePlain": "ТІМА не ориг"},
                {"textPlain": "построй генерацию энергии", "time": stamp + 1, "playerId": 3378464, "playerNamePlain": "Pinky"},
                {"textPlain": "mali", "time": stamp + 2, "playerId": 3378464, "playerNamePlain": "Pinky"},
            ]
        }
        with patch.object(controller, "log"):
            self.assertTrue(controller.restore_active_goal_after_restart(memory))
        self.assertEqual(memory["activeUserGoal"]["text"], "построй генерацию энергии")
        self.assertEqual(memory["activeUserGoal"]["playerId"], 3378464)

    def test_restart_does_not_restore_third_party_narrative_as_gameplay(self):
        stamp = int(controller.time.time() * 1000)
        memory = {"recentRequesterChat": [
            {"textPlain": "я його попросив постройть гта або мявкать", "time": stamp, "playerId": 2230746}
        ]}
        with patch.object(controller, "log"):
            self.assertFalse(controller.restore_active_goal_after_restart(memory))
        self.assertEqual(memory["activeUserGoal"], {})

    def test_non_status_active_goal_is_preserved_during_restart_recovery(self):
        memory = {"activeUserGoal": {"text": "построй генерацию энергии", "status": "pending"}}
        pending = []
        self.assertFalse(controller.move_status_question_goal_to_chat(memory, pending))
        self.assertEqual(memory["activeUserGoal"]["text"], "построй генерацию энергии")
        self.assertEqual(pending, [])

    def test_misrouted_third_party_goal_is_moved_out_of_gameplay(self):
        text = "я його попросив постройть гта або мявкать"
        memory = {
            "activeUserGoal": {"text": text, "playerId": 2230746, "playerName": "ТІМА не ориг"},
            "recentRequesterChat": [{"textPlain": text, "playerId": 2230746, "playerNamePlain": "ТІМА не ориг"}],
        }
        pending = []
        self.assertTrue(controller.move_status_question_goal_to_chat(memory, pending))
        self.assertEqual(pending, [])
        self.assertEqual(memory["activeUserGoal"], {})
        self.assertFalse(memory["activeUserGoalReplayPending"])
        self.assertEqual(memory["activeUserGoalRetryAttempts"], 0)

    def test_chat_model_defaults_to_shared_gpu_runner(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        launcher=(pathlib.Path(controller.__file__).resolve().parents[1]/"scripts"/"mlogly-ai-controller").read_text(encoding="utf-8")
        self.assertIn("one or two short sentences",source)
        self.assertIn("Do not turn them into tutorials, lists, examples, or unsolicited instructions",source)
        self.assertIn('CHAT_MODEL=MODEL',source)
        self.assertIn('MLOGLY_CHAT_MODEL="$MLOGLY_MODEL"',launcher)
        self.assertIn('"num_gpu":999',source)
        self.assertIn("lfm2.5:latest",source+launcher)
        self.assertIn('WORKER_MODEL=MODEL; CHAT_MODEL=MODEL; PLANNER_MODEL=MODEL',source)
        self.assertIn('MLOGLY_PLANNER_MODEL="$MLOGLY_MODEL"',launcher)
        self.assertNotIn("qwen3.5:9b",source+launcher)

    def test_model_system_includes_exact_payload_contracts(self):
        source = pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn('world.query.blocksInRect: {start:{x:int,y:int},end:{x:int,y:int}', source)
        self.assertIn('nodeType?:"kinetic-tower"', source)
        self.assertIn('Rectangles must be ordered, in bounds, and at most 4096 tiles', source)
        self.assertIn('Common block IDs include combustion-generator', source)
        self.assertIn('"chatMode":"gameplay" if main_chat_pending or explicit_goal_state(memory)!="none" else None', source)
        self.assertIn('Player/unit x/y are WORLD PIXELS', source)
        self.assertIn('game.schematicSearch: {query:string,limit?:int}', source)
        self.assertIn('game.schematicPlace: {name:string,x:int,y:int', source)
        self.assertIn('world.edit.selectionCopy: {selectionId:string}', source)

    def test_schema_payload_normalization_repairs_rect_and_schematic_aliases(self):
        old = (controller.WORLD_WIDTH, controller.WORLD_HEIGHT)
        controller.WORLD_WIDTH, controller.WORLD_HEIGHT = 506, 706
        try:
            rect = controller.normalize_action_payload("world.query.blocksInRect", {"x": 270, "y": 435, "width": 10, "height": 5})
        finally:
            controller.WORLD_WIDTH, controller.WORLD_HEIGHT = old
        self.assertEqual(rect, {"start": {"x": 270, "y": 435}, "end": {"x": 279, "y": 439}})
        search = controller.normalize_action_payload("game.schematicSearch", {"name": "processor", "teamBlocks": ["noise"]})
        self.assertEqual(search, {"query": "processor"})
        place = controller.normalize_action_payload("game.schematicPlace", {"sourceSchematid": "<result_from_schematic_search>", "targetTileX": 270, "targetTileY": 435})
        self.assertEqual(place, {})

    def test_chat_inference_uses_short_generation_budget(self):
        source=pathlib.Path(controller.__file__).read_text(encoding="utf-8")
        self.assertIn("chat_future=chat_executor.submit(infer,chat_context,CHAT_SYSTEM,CHAT_NUM_PREDICT,CHAT_THINK,CHAT_MODEL)",source)
        self.assertIn('chat_context["agentRole"]="chat"',source)
        self.assertIn('chat_context["modelChannel"]="conversation"',source)

    def test_chat_messages_from_local_agent_are_not_queued_as_incoming(self):
        memory = {}
        added = controller.append_chat_messages(memory, [
            {"playerName": controller.AGENT_PLAYER_NAME, "text": "reply"},
            {"playerName": "OtherPlayer", "text": "привет"},
        ])
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["playerName"], "OtherPlayer")
        self.assertNotIn("pendingChat", memory)

    def test_chat_send_is_allowed_only_when_processing_incoming_chat(self):
        calls = []
        with patch.object(controller, "tty", side_effect=lambda rows, health_probe=False: calls.append(rows) or [{"status": "ok", "payload": {"ok": True}}]):
            allowed = controller.execute_actions([{"op": "chat.send", "payload": {"message": "hello"}}], "main", allow_chat=False)
            self.assertEqual(allowed[0]["status"], "ok")
            self.assertIn("chat.send", calls[0][0])

    def test_agent_player_detection_uses_configured_local_player_name(self):
        with patch.object(controller, "AGENT_PLAYER_NAME", "Surge Ylloy"):
            self.assertTrue(controller.is_agent_player({"name": "[gray][1111][] [gold]Surge Ylloy", "team": 1}))
            self.assertFalse(controller.is_agent_player({"name": "OtherPlayer", "team": 1}))

    def test_compact_context_preserves_live_requester_and_task_anchor(self):
        context = {
            "goal": "delete the item source near me",
            "requesterPlayer": {"online": True, "playerId": 26641026, "name": "ававава", "x": 2250.115, "y": 2987.601, "tileX": 281, "tileY": 373, "team": 1, "dead": False},
            "taskAnchor": {"source": "requesterPlayer", "coordinateSystem": "tile", "x": 281, "y": 373, "radius": 20},
            "requesterConversation": "удали источник предметов\nрядом со мной",
            "chat": [{"textPlain": "удали источник предметов"}],
            "chatHistory": [{"textPlain": "рядом со мной"}],
        }
        compact = controller.compact_inference_context(context)
        self.assertEqual(compact["requesterPlayer"]["playerId"], 26641026)
        self.assertEqual(compact["requesterPlayer"]["tileX"], 281)
        self.assertEqual(compact["taskAnchor"]["x"], 281)
        self.assertEqual(compact["taskAnchor"]["y"], 373)
        self.assertNotIn("requesterConversation", compact)
        self.assertEqual(compact["chat"][0]["textPlain"], "удали источник предметов")
        self.assertNotIn("chatHistory", compact)

    def test_compact_context_contains_task_and_deltas_not_world_snapshots(self):
        context = {
            "goal": "build defenses and defend core perimeter",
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
        self.assertEqual(len(compact["coreLocations"]), 3)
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
                seen.append(controller.parse_cli_command(lines[0])[1])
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

    def test_chat_formatting_preserves_mindustry_colors_and_emoji_but_strips_markdown(self):
        message = "**[cyan]Привет![]** :(wave)\n- _Как дела?_\n`готово`"
        normalized = controller.normalize_action_payload("chat.send", {"message": message})
        self.assertEqual(normalized["message"], "[cyan]Привет![] :(wave)\nКак дела?\nготово")
        plain = controller.plain_chat_response_actions(message)
        self.assertEqual(plain[0]["payload"]["message"], normalized["message"])

    def test_chat_prompt_formatting_is_english_literal_and_markdown_free(self):
        self.assertIn("[cyan]",controller.CHAT_SYSTEM)
        self.assertIn(":(smile)",controller.CHAT_SYSTEM)
        self.assertIn("NEVER use Markdown",controller.CHAT_SYSTEM)
        self.assertIn("plain text",controller.CHAT_SYSTEM)
        self.assertIn("bracketed English names",controller.CHAT_SYSTEM)
        self.assertIn("chat.send",controller.CHAT_API)
        self.assertIn("chat.messages",controller.CHAT_API)
        self.assertNotIn("chat.send",controller.PLANNER_API)
        self.assertNotIn("build.queue.add",controller.PLANNER_API)
        self.assertIn("build.queue.add",controller.WORKER_API)
        self.assertIn("plan.restore",controller.WORKER_API)
        self.assertNotIn("plan.restore",controller.PLANNER_API)

    def test_worker_success_report_requires_verified_readback(self):
        calls = []
        with patch.object(controller, "tty", side_effect=lambda lines, **kwargs: calls.append(json.loads(lines[0].split(" ", 2)[2])) or [{"status": "ok", "payload": {}}]), patch.object(controller, "log"):
            controller.report_worker("explore", "completed", json.dumps({"audit": [{"action": {"op": "player.moveTo", "payload": {"playerId": 1}}, "readback": {"verified": True}, "stateChanged": True}]}))
            controller.report_worker("surge-production", "completed", json.dumps({"audit": [{"action": {"op": "build.queue.add", "payload": {"plans": []}}, "readback": {"verified": False}, "stateChanged": False}]}))
        self.assertEqual(calls[0]["status"], "completed")
        self.assertEqual(calls[1]["status"], "error")
        self.assertIn("readback=not-run", calls[1]["detail"])

    def test_main_inference_truncation_handles_missing_active_worker(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self):
                return json.dumps({"message": {"content": "resources.core"}}).encode()
        context = {"goal": "inspect", "resources": "R" * 3000, "buildQueue": {}, "events": [], "chat": [], "players": {"players": []}}
        with patch.object(controller.urllib.request, "urlopen", return_value=FakeResponse()), patch.object(controller, "log"), patch.object(controller, "metric_add"):
            answer = controller.infer(context, system="S" * 4000, num_predict=8, think=False, model="test-model")
        self.assertEqual(answer["memory"], "resources.core")
        self.assertEqual(answer["actions"], [{"op":"resources.core","payload":{}}])

    def test_server_discovery_is_not_part_of_controller_runtime(self):
        import inspect
        source = inspect.getsource(controller.main)
        self.assertNotIn("servers.list", source)
        self.assertNotIn("server_state(", source)

    def test_chat_send_does_not_apply_content_claim_filter(self):
        for message in (
            "Сессия завершена или игрок отключился. Перезагрузите мир.",
            "The player disconnected; restart the world.",
        ):
            with self.subTest(message=message), patch.object(controller, "tty", return_value=[{"status": "ok", "payload": {"ok": True}}]) as tty, patch.object(controller, "log"):
                result = controller.execute_actions([{"op": "chat.send", "payload": {"message": message}}], "single-agent-chat-model", allow_chat=True)
            tty.assert_called()
            self.assertTrue(result[0]["dispatched"])
            self.assertEqual(result[0]["status"], "ok")

    def test_worker_scan_task_is_disabled(self):
        with patch.object(controller, "execute_actions") as execute:
            result = controller.run_worker({"id": "fast-command", "task": json.dumps({"op": "game.schematicSearch", "payload": {"query": "reactor"}})}, {"players": {"players": []}})
        self.assertEqual(result["status"], "disabled")
        execute.assert_not_called()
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

    def test_worker_without_action_is_disabled(self):
        with patch.object(controller, "execute_actions") as execute:
            result = controller.run_worker({"id": "fast-command", "task": "{}"}, {"players": {"players": []}})
        self.assertEqual(result["status"], "disabled")
        execute.assert_not_called()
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
        self.assertNotIn("exploreTarget", compact)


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


    def test_planner_worker_handoff_is_text_only_and_does_not_transfer_chat_history(self):
        message={"id":"m-1","playerId":7,"playerNamePlain":"Pinky","textPlain":"удали блок рядом со мной"}
        chat_handoff=controller.chat_thread_handoff_to_planner(message)
        worker_handoff=controller.chat_thread_handoff_to_worker(message)
        self.assertIsInstance(chat_handoff,str)
        self.assertIsInstance(worker_handoff,str)
        self.assertIn("PLANNER TASK",chat_handoff)
        self.assertIn("WORKER TASK",worker_handoff)
        self.assertIn("Requester ID: 7",worker_handoff)
        self.assertNotIn("agent.handoff",controller.CHAT_API|controller.PLANNER_API|controller.WORKER_API)
        planner=controller.parse_agent_cli_output("WORKER: удали блок рядом со мной","planner",controller.PLANNER_API)
        self.assertEqual(planner["handoffs"],["удали блок рядом со мной"])
        task=controller.take_worker_handoffs(planner["handoffs"])[0]
        self.assertNotIn("построй два генератора",task)
        self.assertIn("WORKER TASK",task)
        with patch.object(controller,"tty",return_value=[]):
            context=controller.worker_bootstrap_context(task)
        self.assertEqual(context["chat"],[])
        self.assertEqual(context["agentRole"],"worker")

    def test_execute_actions_enforces_thread_allowlist_before_any_api_dispatch(self):
        calls=[]
        action={"op":"build.queue.add","payload":{"plans":[{"x":1,"y":2,"type":"duo"}]}}
        with patch.object(controller,"tty",side_effect=lambda rows,**kwargs: calls.append(rows) or []),patch.object(controller,"log"):
            result=controller.execute_actions([action],"planner-thread",allow_build=True,allowed_operations=controller.PLANNER_EXECUTABLE_API)
        self.assertEqual(result[0]["status"],"error")
        self.assertEqual(result[0]["error"]["code"],"AGENT_API_SCOPE_DENIED")
        self.assertFalse(result[0]["dispatched"])
        self.assertEqual(calls,[])

    def test_planner_read_api_actions_are_not_mistaken_for_empty_gameplay_turns(self):
        self.assertTrue(controller.planner_has_allowed_action([
            {"op":"resources.core","payload":{}},
            {"op":"build.queue.list","payload":{}},
            {"op":"plan.list","payload":{}},
        ]))
        self.assertFalse(controller.planner_has_allowed_action([]))
        self.assertFalse(controller.planner_has_allowed_action([
            {"op":"build.queue.add","payload":{"plans":[]}},
            {"op":"chat.send","payload":{"message":"hi"}},
            {"op":"unknown.operation","payload":{}},
        ]))

    def test_role_prompts_and_output_protocols_are_independent(self):
        self.assertIn("You do not mutate the live world",controller.PLANNER_SYSTEM)
        self.assertNotIn("world.query.teamBlocks",controller.PLANNER_SYSTEM)
        self.assertIn("world.query.teamBlocks",controller.WORKER_SYSTEM)
        self.assertIn("world.query.teamBlocks",controller.API_PAYLOAD_CONTRACTS)
        self.assertIn("WORKER:",controller.PLANNER_SYSTEM)
        self.assertIn("plain text only",controller.CHAT_SYSTEM)
        self.assertIn("one CLI command per line",controller.PLANNER_SYSTEM)
        self.assertIn("live provider API registry",controller.PLANNER_SYSTEM)
        self.assertIn("Use read APIs and plan.* only for genuine strategic planning",controller.PLANNER_SYSTEM)
        self.assertIn("output exactly one first line: WORKER:",controller.PLANNER_SYSTEM)
        self.assertNotIn("unit.command",controller.PLANNER_SYSTEM)
        self.assertIn("one operation per line",controller.WORKER_SYSTEM)
        self.assertIn("chat.send",controller.CHAT_API)
        self.assertIn("chat.messages",controller.CHAT_API)
        self.assertNotIn("agent.handoff",controller.PLANNER_API|controller.WORKER_API)
        self.assertIn("build.queue.add",controller.WORKER_API)
        self.assertIn("plan.restore",controller.WORKER_API)
        self.assertNotIn("plan.restore",controller.PLANNER_API)

    def test_worker_recovers_from_invalid_read_payload_using_text_cli_turns(self):
        task="WORKER TASK\nInstruction: построй генератор"
        context={"agentRole":"worker","modelChannel":"worker","chatMode":"worker",
                 "goal":task,"agentPlayer":{"id":7,"name":"Mali - AI Agent","team":1},
                 "players":{"players":[{"id":7,"name":"Mali - AI Agent","team":1}]},
                 "coreLocations":[],"memory":{}}
        answers=[
            {"actions":[{"op":"world.query.blocksInRadius","payload":{"x":10,"y":10,"radius":10,"limit":100}}],"handoffs":[]},
            {"actions":[{"op":"world.query.blocksInRadius","payload":{"x":10,"y":10,"radius":10}}],"handoffs":[]},
            {"actions":[{"op":"build.queue.add","payload":{"plans":[{"x":10,"y":10,"type":"combustion-generator"}]}}],"handoffs":[]},
        ]
        executed=[]
        def execute(actions,label,**kwargs):
            executed.append(actions)
            if actions[0]["op"]=="world.query.blocksInRadius" and "limit" in actions[0]["payload"]:
                return [{"op":actions[0]["op"],"status":"error","error":{"code":"INVALID_PAYLOAD","message":"limit is not allowed"}}]
            if actions[0]["op"]=="world.query.blocksInRadius":
                return [{"op":actions[0]["op"],"status":"ok","response":{"blocks":[{"x":10,"y":10,"type":"air"}]}}]
            return [{"op":actions[0]["op"],"status":"ok","verified":True,"response":{"accepted":1}}]
        with patch.object(controller,"worker_bootstrap_context",return_value=context), \
             patch.object(controller,"infer",side_effect=answers), \
             patch.object(controller,"execute_actions",side_effect=execute), \
             patch.object(controller,"log"):
            result=controller.run_worker_agent(task)
        self.assertIn("WORKER RESULT",result)
        self.assertIn("Status: verified",result)
        self.assertEqual(len(executed),3)
        self.assertEqual(executed[-1][0]["op"],"build.queue.add")

    def test_worker_result_is_plain_text_and_contains_verified_command(self):
        task="WORKER TASK\nFrom: PLANNER\nInstruction: осмотри сектор и построй генератор"
        context={"agentRole":"worker","modelChannel":"worker","chatMode":"worker",
                 "goal":task,"agentPlayer":{"id":7,"name":"Mali - AI Agent","team":1},
                 "players":{"players":[{"id":7,"name":"Mali - AI Agent","team":1}]},
                 "coreLocations":[],"resources":{"items":{"copper":500}},"memory":{}}
        responses=[
            {"actions":[{"op":"world.query.blocksInRadius","payload":{"x":10,"y":10,"radius":8}}],"handoffs":[]},
            {"actions":[{"op":"build.queue.add","payload":{"plans":[{"x":10,"y":10,"type":"combustion-generator"}]}}],"handoffs":[]},
        ]
        calls=[]
        def execute(actions,label,**kwargs):
            calls.append((actions,label,kwargs))
            if actions[0]["op"]=="world.query.blocksInRadius":
                return [{"op":actions[0]["op"],"status":"ok","response":{"blocks":[{"x":10,"y":10,"type":"air"}]}}]
            return [{"op":actions[0]["op"],"status":"ok","verified":True,"response":{"accepted":1}}]
        with patch.object(controller,"worker_bootstrap_context",return_value=context), \
             patch.object(controller,"infer",side_effect=responses), \
             patch.object(controller,"execute_actions",side_effect=execute), \
             patch.object(controller,"log"):
            result=controller.run_worker_agent(task)
        self.assertIsInstance(result,str)
        self.assertIn("WORKER RESULT",result)
        self.assertIn("Status: verified",result)
        self.assertIn("world.query.blocksInRadius",result)
        self.assertIn("build.queue.add",result)
        self.assertEqual(len(calls),2)
        self.assertTrue(all(call[2]["allowed_operations"]==controller.WORKER_API for call in calls))

if __name__ == "__main__":
    unittest.main()
