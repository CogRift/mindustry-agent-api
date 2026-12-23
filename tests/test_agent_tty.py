import importlib.util
import os
import threading
from types import SimpleNamespace
import tempfile
import pathlib
import unittest
from unittest.mock import patch

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "agent-tty.py"
SPEC = importlib.util.spec_from_file_location("agent_tty", SCRIPT)
agent_tty = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent_tty)


class FakeClient:
    def call(self, op, payload, meta=None):
        if op == "core.getCapabilities":
            return {"status": "ok", "payload": {"operationSchemas": {
                "world.query.tile": {"payloadSchema": {"properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}}},
                "commands.validateCommand": {"payloadSchema": {"properties": {"code": {"type": "string"}}}}
            }}}
        if op == "commands.listCommands":
            return {"status": "ok", "payload": {"commands": [
                {"commandId": "print", "displayName": "Print", "arguments": [{"name": "value", "type": "expression"}]}
            ]}}
        if op == "commands.getCommandArgs":
            return {"status": "ok", "payload": {"command": {
                "commandId": payload["commandId"], "arguments": [{"name": "value", "type": "expression"}]
            }}}
        raise AssertionError(op)


class TaskClient(agent_tty.Client):
    def __init__(self, final_state):
        self.timeout = 1
        self.url = "http://127.0.0.1/test"
        self.args = SimpleNamespace(no_auto_since=True, idempotency_key=None, running_after=0.05,
                                     task_timeout=5.0, quiet=True, pretty=False)
        self.token = "test-token"
        self.schema_lock = threading.Lock()
        self.final_state = final_state
        self.requests = []

    def _request(self, op, payload, meta=None):
        self.requests.append((op, payload, meta or {}))
        if op == "core.getCapabilities":
            return {"status": "ok", "payload": {"operationSchemas": {}}, "meta": {}}
        if op == "world.query.tile":
            return {"status": "partial", "payload": {"taskId": "task-1", "state": "RUNNING"}, "meta": {}}
        if op == "core.getTaskStatus":
            task = {"taskId": "task-1", "state": self.final_state, "stillRunning": self.final_state == "TIMEOUT"}
            if self.final_state == "SUCCEEDED": task["result"] = {"answer": 42}
            return {"status": "ok", "payload": {"task": task}, "meta": {}}
        raise AssertionError(op)


class IdempotentOperationClient(TaskClient):
    def __init__(self, final_state):
        super().__init__(final_state)
        self.args.task_timeout = 5.0

    def _request(self, op, payload, meta=None):
        self.requests.append((op, payload, meta or {}))
        if op == "core.getCapabilities":
            return {"status": "ok", "payload": {"operationSchemas": {}}, "meta": {}}
        if op == "world.edit.place":
            return {"status": "partial", "payload": {"operationId": "operation-1", "state": "RUNNING"}, "meta": {}}
        if op == "core.getOperationStatus":
            operation = {"operationId": "operation-1", "state": self.final_state}
            if self.final_state == "COMPLETED": operation["payload"] = {"placed": 1}
            return {"status": "ok", "payload": {"operation": operation}, "meta": {}}
        raise AssertionError(op)


class AgentTtyHelpTests(unittest.TestCase):
    def test_help_command_parsing(self):
        self.assertEqual(agent_tty.parse("help")[1]["query"], [])
        self.assertEqual(agent_tty.parse("help world.query.tile payload.x")[1]["query"],
                         ["world.query.tile", "payload.x"])
        self.assertEqual(agent_tty.parse("help command print value")[1]["query"],
                         ["command", "print", "value"])

    def test_task_status_and_cancel_alias_parsing(self):
        self.assertEqual(agent_tty.parse("task 123"), ("core.getTaskStatus", {"taskId": "123"}))
        self.assertEqual(agent_tty.parse("cancel 123"), ("core.cancelTask", {"taskId": "123"}))
        self.assertEqual(agent_tty.parse("operation 123"), ("core.getOperationStatus", {"operationId": "123"}))

    def test_nested_operation_schema_help(self):
        result = agent_tty.help_result(FakeClient(), ["world.query.tile", "payload.x"])
        self.assertEqual(result["schema"], {"type": "integer"})

    def test_operation_help_is_case_insensitive(self):
        result = agent_tty.help_result(FakeClient(), ["commands.validateCommand", "payload.code"])
        self.assertEqual(result["operation"], "commands.validateCommand")
        self.assertEqual(result["schema"], {"type": "string"})

    def test_nested_command_argument_help(self):
        result = agent_tty.help_result(FakeClient(), ["command", "print", "value"])
        self.assertEqual(result["argument"], {"name": "value", "type": "expression"})

    def test_async_call_polls_and_returns_completed_result(self):
        client = TaskClient("SUCCEEDED")
        result = client.call("world.query.tile", {"x": 1})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["payload"], {"answer": 42})
        request = next(item for item in client.requests if item[0] == "world.query.tile")
        self.assertIs(request[2]["async"], True)
        self.assertEqual(request[2]["asyncThresholdMs"], 50)
        self.assertEqual(request[2]["timeoutMs"], 5000)
        self.assertEqual(client.requests[-1][0], "core.getTaskStatus")

    def test_async_timeout_preserves_task_id_and_running_state(self):
        client = TaskClient("TIMEOUT")
        result = client.call("world.query.tile", {"x": 1})
        self.assertEqual(result["status"], "timeout")
        self.assertEqual(result["payload"]["taskId"], "task-1")
        self.assertIs(result["payload"]["stillRunning"], True)

    def test_idempotent_mutation_replay_polls_operation_status(self):
        client = IdempotentOperationClient("COMPLETED")
        result = client.call("world.edit.place", {"blocks": []})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["payload"], {"placed": 1})
        self.assertEqual(client.requests[-1][0], "core.getOperationStatus")

    def test_idempotent_mutation_timeout_keeps_operation_id(self):
        client = IdempotentOperationClient("RUNNING")
        client.args.task_timeout = 0.1
        result = client.call("world.edit.place", {"blocks": []})
        self.assertEqual(result["status"], "timeout")
        self.assertEqual(result["payload"]["operationId"], "operation-1")
        self.assertTrue(result["payload"]["stillRunning"])

    def test_explicit_environment_token_overrides_default_token_file(self):
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8") as token_file:
            token_file.write("file-token")
            token_file.flush()
            with patch.object(agent_tty, "TOKEN_FILE", pathlib.Path(token_file.name)), patch.dict(os.environ, {"AGENT_TOKEN": "explicit-token"}):
                client = agent_tty.Client(1)
        self.assertEqual(client.token, "explicit-token")

    def test_unknown_help_target_returns_suggestions(self):
        result = agent_tty.help_result(FakeClient(), ["world.query.tiel"])
        self.assertEqual(result["error"], "HELP_TARGET_NOT_FOUND")
        self.assertIn("world.query.tile", result["suggestions"])


if __name__ == "__main__":
    unittest.main()
