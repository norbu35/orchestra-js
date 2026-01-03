import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORCHESTRATOR_SRC = ROOT / "orchestrator"
sys.path.insert(0, str(ORCHESTRATOR_SRC))

from planning.plan_io import parse_plan_text  # noqa: E402
from planning.plan_repair import extract_yaml_from_text  # noqa: E402


class TestExtractYamlFromText(unittest.TestCase):
    def test_prefers_explicit_yaml_block_over_other_fences(self) -> None:
        text = """
Here is a JSON preview:

```json
{"tasks":[{"id":"T1","test_names":[]}]}
```

And here is the YAML you asked for:

```yaml
tasks:
  - id: T1
    test_names: []
```
"""
        extracted = extract_yaml_from_text(text)
        self.assertIsNotNone(extracted)
        self.assertIn("tasks:", extracted or "")

    def test_accepts_json_block_body_without_language_prefix(self) -> None:
        text = """```json
{"tasks":[{"id":"T1","test_names":[]}]}
```"""
        extracted = extract_yaml_from_text(text)
        self.assertIsNotNone(extracted)
        payload = parse_plan_text(extracted or "")
        self.assertIsInstance(payload, dict)
        assert isinstance(payload, dict)
        self.assertIn("tasks", payload)

    def test_accepts_yml_language_tag(self) -> None:
        text = """```yml
tasks:
  - id: T1
    test_names: []
```"""
        extracted = extract_yaml_from_text(text)
        self.assertIsNotNone(extracted)
        self.assertIn("tasks:", extracted or "")


if __name__ == "__main__":
    unittest.main()

