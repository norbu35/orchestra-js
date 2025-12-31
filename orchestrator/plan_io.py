from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def load_plan(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(str(path))
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("plan must be a YAML mapping")
    return data


def parse_plan_text(text: str) -> dict[str, Any] | None:
    try:
        data = yaml.safe_load(text)
    except Exception:
        return None
    return data if isinstance(data, dict) else None
