import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("mlogly_controller", ROOT / "scripts/mlogly-ai-controller.py")
controller = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(controller)


class ControllerReliabilityTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
