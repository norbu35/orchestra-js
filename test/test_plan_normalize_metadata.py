import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORCHESTRATOR_SRC = ROOT / "orchestrator"
sys.path.insert(0, str(ORCHESTRATOR_SRC))

from planning.plan_validation import normalize_plan  # noqa: E402


class TestNormalizePlanMetadata(unittest.TestCase):
    def test_normalizes_open_questions_and_risks(self) -> None:
        plan = {
            "protocol_version": 1,
            "tasks": [
                {"id": "T001", "title": "Setup", "description": "Project setup", "estimate_days": 1, "depends_on": []}
            ],
            "open_questions": [
                {
                    "id": "Q1",
                    "question": "What is the OTP provider for prod?",
                    "context": "Design mentions a mock provider.",
                    "proposed_answer": "Add an interface and swap later.",
                    "priority": "high",
                    "blocking": False,
                }
            ],
            "risks": [
                {
                    "risk": "PII exposure via misconfigured MinIO bucket.",
                    "impact": "critical",
                    "probability": "low",
                    "mitigation": "Use private bucket + presigned URLs.",
                }
            ],
        }

        normalized = normalize_plan(plan, manifest=None)

        open_questions = normalized.get("open_questions")
        self.assertIsInstance(open_questions, list)
        self.assertEqual(len(open_questions), 1)
        oq = open_questions[0]
        self.assertIsInstance(oq, dict)
        self.assertTrue(str(oq.get("source", "")).strip())
        self.assertTrue(str(oq.get("impact", "")).strip())
        self.assertTrue(str(oq.get("proposed_resolution", "")).strip())
        self.assertIn(str(oq.get("priority")), {"high", "medium", "low"})

        risks = normalized.get("risks")
        self.assertIsInstance(risks, list)
        self.assertEqual(len(risks), 1)
        r0 = risks[0]
        self.assertIsInstance(r0, dict)
        self.assertEqual(r0.get("impact"), "high")
        self.assertEqual(r0.get("task_id"), "T001")


if __name__ == "__main__":
    unittest.main()

