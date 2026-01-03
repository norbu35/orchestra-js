import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORCHESTRATOR_SRC = ROOT / "orchestrator"
sys.path.insert(0, str(ORCHESTRATOR_SRC))

from infra.opencode_adapter import _latest_assistant_message  # noqa: E402


class TestLatestAssistantMessagePolling(unittest.TestCase):
    def test_returns_none_when_newest_message_not_completed_even_with_text(self) -> None:
        items = [
            {
                "info": {"role": "assistant", "id": "msg_1", "time": {"created": 1}},
                "parts": [{"type": "text", "text": "working..."}],
            }
        ]
        self.assertIsNone(_latest_assistant_message(items))

    def test_returns_none_when_newest_has_incomplete_tool_call(self) -> None:
        items = [
            {
                "info": {"role": "assistant", "id": "msg_1", "time": {"created": 1, "completed": 2}},
                "parts": [{"type": "tool", "state": {"status": "running"}}],
            }
        ]
        self.assertIsNone(_latest_assistant_message(items))

    def test_returns_none_when_newer_incomplete_message_exists(self) -> None:
        items = [
            {
                "info": {"role": "assistant", "id": "msg_1", "time": {"created": 1, "completed": 2}},
                "parts": [{"type": "text", "text": "done"}],
            },
            {
                "info": {"role": "assistant", "id": "msg_2", "time": {"created": 3}},
                "parts": [{"type": "text", "text": "starting..."}],
            },
        ]
        self.assertIsNone(_latest_assistant_message(items))

    def test_returns_latest_completed_assistant_message(self) -> None:
        items = [
            {
                "info": {"role": "assistant", "id": "msg_1", "time": {"created": 1, "completed": 2}},
                "parts": [{"type": "text", "text": "final"}],
            }
        ]
        latest = _latest_assistant_message(items)
        self.assertIsNotNone(latest)
        assert latest is not None
        self.assertEqual(latest.get("message_id"), "msg_1")
        self.assertEqual(latest.get("text"), "final")
        self.assertEqual(latest.get("completed"), 2)


if __name__ == "__main__":
    unittest.main()

