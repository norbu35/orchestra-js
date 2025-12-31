from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class AgentResponse:
    ok: bool
    text: str | None = None
    error: str | None = None
    body: str | None = None


class LLMClient(Protocol):
    def run_agent(self, agent: str, payload: dict[str, Any], prompt: str | None = None) -> AgentResponse:
        ...
