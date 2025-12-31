from __future__ import annotations

import json
import time
from typing import Any

from opencode_ai import Opencode

from infra.llm_client import AgentResponse, LLMClient


class OpencodeAdapter(LLMClient):
    def __init__(
        self,
        base_url: str,
        directory: str | None = None,
        model_provider: str | None = None,
        model_id: str | None = None,
        wait_seconds: int = 120,
        timeout: int = 600,
    ) -> None:
        self.client = Opencode(base_url=base_url, timeout=timeout)
        self.directory = directory
        self.model_provider = model_provider or ""
        self.model_id = model_id or ""
        self.wait_seconds = wait_seconds

    def run_agent(
        self,
        agent: str,
        payload: dict[str, Any],
        prompt: str | None = None,
        directory: str | None = None,
        model_provider: str | None = None,
        model_id: str | None = None,
    ) -> AgentResponse:
        try:
            effective_provider = model_provider or self.model_provider
            effective_model_id = model_id or self.model_id
            prompt_text = prompt or ""
            if agent:
                trimmed = prompt_text.lstrip()
                if not trimmed.startswith(f"@{agent}"):
                    prompt_text = f"@{agent}\n\n{prompt_text}"
            query: dict[str, Any] | None = None
            effective_directory = directory or self.directory
            if effective_directory:
                query = {"directory": effective_directory}
            if agent:
                query = (query or {}) | {"agent": agent}
            create_body = {"title": f"Task {payload.get('id', '')}: {payload.get('title', '')}"}
            if agent:
                create_body["agent"] = agent
            if effective_directory:
                create_body["directory"] = effective_directory
            if effective_provider and effective_model_id:
                create_body["model"] = {
                    "providerID": effective_provider,
                    "modelID": effective_model_id,
                }
            session = self.client.session.create(
                extra_body=create_body,
                extra_query=query,
            )
            session_id = _get_attr(session, ["id"])
            if not session_id:
                return AgentResponse(ok=False, error="failed to create session")

            if not effective_provider or not effective_model_id:
                return AgentResponse(
                    ok=False,
                    error="missing model configuration; set OPENCODE_MODEL_PROVIDER/OPENCODE_MODEL_ID or OPENCODE_MODEL_POOL",
                )

            response = self.client.session.chat(
                session_id,
                provider_id=effective_provider,
                model_id=effective_model_id,
                parts=[{"type": "text", "text": prompt_text}],
                extra_body={"agent": agent} if agent else None,
                extra_query=query,
            )

            latest = _latest_from_response(response) or self._poll_latest_message(session_id, query)

            result = {
                "status": "ok",
                "agent": agent,
                "task_id": payload.get("id"),
                "session_id": session_id,
                "model": {"providerID": effective_provider, "modelID": effective_model_id},
                "prompt": prompt_text,
                "response": _to_dict(response),
                "latest_message": latest,
                "error": None,
                "timed_out": latest is None,
            }
            return AgentResponse(ok=True, text=json.dumps(result))
        except Exception as exc:
            return AgentResponse(ok=False, error=str(exc))

    def _poll_latest_message(self, session_id: str, query: dict[str, Any] | None) -> dict[str, Any] | None:
        deadline = time.time() + self.wait_seconds
        while time.time() < deadline:
            try:
                messages = self.client.session.messages(
                    session_id,
                    extra_query=(query or {}) | {"limit": 50},
                )
            except Exception:
                messages = None
            items = _extract_items(messages)
            assistant = _latest_completed_assistant(items)
            if assistant:
                return assistant
            time.sleep(0.5)
        return None


def _extract_items(messages: Any) -> list[dict[str, Any]]:
    if messages is None:
        return []
    if isinstance(messages, dict):
        items = messages.get("data") or messages.get("items")
        if isinstance(items, list):
            return [_to_dict(item) for item in items]
    data = _get_attr(messages, ["data"])
    if isinstance(data, list):
        return [_to_dict(item) for item in data]
    if isinstance(messages, list):
        return [_to_dict(item) for item in messages]
    return []


def _latest_completed_assistant(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    assistants = [item for item in items if _get_nested(item, ["info", "role"]) == "assistant"]
    if not assistants:
        return None
    assistants.sort(key=lambda m: _get_nested(m, ["info", "time", "created"]) or 0)
    last = assistants[-1]
    if _get_nested(last, ["info", "time", "completed"]):
        parts = last.get("parts", [])
        text = "\n".join(
            part.get("text", "") for part in parts if isinstance(part, dict) and part.get("type") == "text"
        )
        return {
            "message_id": _get_nested(last, ["info", "id"]),
            "created": _get_nested(last, ["info", "time", "created"]),
            "text": text,
        }
    return None


def _latest_from_response(response: Any) -> dict[str, Any] | None:
    data = _to_dict(response)
    info = _get_nested(data, ["info"])
    if not isinstance(info, dict):
        return None
    if not _get_nested(info, ["time", "completed"]):
        return None
    parts = data.get("parts", [])
    if not isinstance(parts, list):
        parts = []
    text = "\n".join(
        part.get("text", "")
        for part in parts
        if isinstance(part, dict) and part.get("type") == "text"
    )
    return {
        "message_id": info.get("id"),
        "created": _get_nested(info, ["time", "created"]),
        "text": text,
    }


def _to_dict(obj: Any) -> dict[str, Any]:
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "to_dict"):
        return obj.to_dict()  # type: ignore[no-any-return]
    if hasattr(obj, "model_dump"):
        return obj.model_dump()  # type: ignore[no-any-return]
    return {}


def _get_attr(obj: Any, path: list[str]) -> Any:
    data = _to_dict(obj)
    return _get_nested(data, path)


def _get_nested(data: dict[str, Any], path: list[str]) -> Any:
    current: Any = data
    for key in path:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current
