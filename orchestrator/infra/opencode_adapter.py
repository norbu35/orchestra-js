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
            
            # Prepend agent mention if not present
            if agent:
                trimmed = prompt_text.lstrip()
                if not trimmed.startswith(f"@{agent}"):
                    prompt_text = f"@{agent}\n\n{prompt_text}"
            
            # Prepare query parameters
            query: dict[str, Any] | None = None
            effective_directory = directory or self.directory
            if effective_directory:
                query = {"directory": effective_directory}
            if agent:
                query = (query or {}) | {"agent": agent}
            
            # Prepare session creation body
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
            
            # Create session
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

            # Send chat message
            chat_extra_body: dict[str, Any] = {}
            if agent:
                chat_extra_body["agent"] = agent

            # Add thinking capability params
            provider_key = (effective_provider or "").lower()
            model_key = (effective_model_id or "").lower()
            if provider_key == "zai-coding-plan" and model_key == "glm-4.7":
                chat_extra_body["thinking"] = {"type": "enabled", "clear_thinking": False}
            if provider_key == "minimax" and "minimax-m2" in model_key:
                chat_extra_body["thinking"] = {"type": "enabled"}
                chat_extra_body["reasoning_split"] = True

            response = self.client.session.chat(
                session_id,
                provider_id=effective_provider,
                model_id=effective_model_id,
                parts=[{"type": "text", "text": prompt_text}],
                extra_body=chat_extra_body if chat_extra_body else None,
                extra_query=query,
            )

            # Retrieve latest message (immediate or poll)
            latest = _latest_from_response(response) or self._poll_latest_message(session_id, query)
            model_info = {
                "providerID": effective_provider,
                "modelID": effective_model_id,
            }
            latest_provider = _get_latest_model(latest, "providerID")
            latest_model = _get_latest_model(latest, "modelID")
            if latest_provider and latest_model:
                model_info = {"providerID": latest_provider, "modelID": latest_model}

            response_payload = _to_dict(response)
            if isinstance(latest, dict) and latest.get("parts"):
                response_payload = latest

            result = {
                "status": "ok",
                "agent": agent,
                "task_id": payload.get("id"),
                "session_id": session_id,
                "model": model_info,
                "prompt": prompt_text,
                "response": response_payload,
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
            messages = None
            try:
                messages = self.client.session.messages(
                    session_id,
                    extra_query=(query or {}) | {"limit": 50},
                )
            except Exception:
                try:
                    raw = self.client.session.with_raw_response.messages(
                        session_id,
                        extra_query=(query or {}) | {"limit": 50},
                    )
                    messages = raw.http_response.json()
                except Exception:
                    messages = None
            items = _extract_items(messages)
            assistant = _latest_assistant_message(items)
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


def _latest_assistant_message(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    assistants = [item for item in items if _get_nested(item, ["info", "role"]) == "assistant"]
    if not assistants:
        return None
    assistants.sort(key=lambda m: _get_nested(m, ["info", "time", "created"]) or 0)
    last = assistants[-1]
    parts = last.get("parts", [])
    text = "\n".join(
        part.get("text", "") for part in parts if isinstance(part, dict) and part.get("type") == "text"
    )
    completed = _get_nested(last, ["info", "time", "completed"])
    latest = dict(last)
    latest["message_id"] = _get_nested(last, ["info", "id"])
    latest["created"] = _get_nested(last, ["info", "time", "created"])
    latest["text"] = text
    latest["providerID"] = _get_nested(last, ["info", "providerID"]) or _get_nested(last, ["info", "model", "providerID"])
    latest["modelID"] = _get_nested(last, ["info", "modelID"]) or _get_nested(last, ["info", "model", "modelID"])
    latest["completed"] = completed
    return latest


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


def _get_latest_model(latest: dict[str, Any] | None, key: str) -> str | None:
    if not latest or not isinstance(latest, dict):
        return None
    value = latest.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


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
