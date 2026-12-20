#!/usr/bin/env python3
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

MODULE_PATH = Path(__file__).with_name("agent-tty.py")
spec = importlib.util.spec_from_file_location("agent_tty", MODULE_PATH)
agent_tty = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent_tty)


def args(**overrides):
    values = dict(
        since=None, no_auto_since=True, idempotency_key=None, auto_ack=False,
        quiet=False, pretty=False, full=False, raw=False, delta=False,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.session_file = Path(self.temp.name) / "agent-api-session.json"
        self.session_file.write_text(json.dumps({"snapshotId": "cursor-before"}))
        self.file_patch = patch.object(agent_tty, "SESSION_FILE", self.session_file)
        self.file_patch.start()

    def tearDown(self):
        self.file_patch.stop()
        self.temp.cleanup()

    def test_null_delta_bootstrap_does_not_change_cursor_and_exits_zero(self):
        client = agent_tty.Client.__new__(agent_tty.Client)
        client.args = args()
        client.timeout = 1
        client.operation_schemas = {}
        client._request = lambda op, payload, meta=None: {
            "status": "ok",
            "payload": {"alive": True},
            "meta": {
                "delta": None,
                "bootstrapRequired": True,
                "bootstrapHint": "run snapfull",
            },
        }
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = agent_tty.run(client, "ping", client.args)
        self.assertEqual(code, 0)
        self.assertIn("run snapfull", stderr.getvalue())
        self.assertEqual(json.loads(self.session_file.read_text())["snapshotId"], "cursor-before")

    def test_full_and_delta_output_accept_null_delta(self):
        for flag in ("full", "delta"):
            client = agent_tty.Client.__new__(agent_tty.Client)
            client.args = args(**{flag: True})
            client.timeout = 1
            client.operation_schemas = {}
            client._request = lambda op, payload, meta=None: {
                "status": "ok", "payload": {"alive": True},
                "meta": {"delta": None, "bootstrapRequired": True},
            }
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = agent_tty.run(client, "ping", client.args)
            self.assertEqual(code, 0)
            self.assertIn("bootstrap required", stderr.getvalue())
            self.assertEqual(json.loads(stdout.getvalue()), None if flag == "delta" else {
                "status": "ok", "payload": {"alive": True},
                "meta": {"delta": None, "bootstrapRequired": True},
            })


if __name__ == "__main__":
    unittest.main()
