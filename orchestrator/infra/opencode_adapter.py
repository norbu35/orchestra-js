from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from infra.llm_client import AgentResponse, LLMClient

logger = logging.getLogger("orchestrator.opencode")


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
        self.base_url = base_url
        from opencode_ai import Opencode

        # Disable SDK-level retries: chat/message creation is not idempotent and
        # retries can create duplicate user messages (duplicate prompts) in a
        # single session. Orchestrator-level phase retries handle resiliency.
        self.client = Opencode(base_url=base_url, timeout=timeout, max_retries=0)
        self.directory = directory
        self.model_provider = model_provider or ""
        self.model_id = model_id or ""
        self.wait_seconds = wait_seconds
        self.timeout = timeout
        logger.info(f"OpencodeAdapter initialized: url={base_url}, timeout={timeout}, wait={wait_seconds}s")

    def run_agent(
        self,
        agent: str,
        payload: dict[str, Any],
        prompt: str | None = None,
        directory: str | None = None,
        model_provider: str | None = None,
        model_id: str | None = None,
    ) -> AgentResponse:
        task_id = payload.get("id", "unknown")
        try:
            effective_provider = model_provider or self.model_provider
            effective_model_id = model_id or self.model_id
            prompt_text = prompt or ""

            logger.debug(f"Task {task_id}: Running agent {agent} with provider={effective_provider}, model={effective_model_id}")

            # Prepend agent mention if not present
            if agent:
                trimmed = prompt_text.lstrip()
                if not trimmed.startswith(f"@{agent}"):
                    prompt_text = f"@{agent}\n\n{prompt_text}"
                    logger.debug(f"Task {task_id}: Added agent mention @{agent}")

            # Prepare query parameters
            query: dict[str, Any] | None = None
            effective_directory = directory or self.directory
            if effective_directory:
                try:
                    Path(effective_directory).expanduser().mkdir(parents=True, exist_ok=True)
                except Exception as exc:
                    logger.warning(f"Task {task_id}: Failed to ensure directory exists: {effective_directory}: {exc}")
                query = {"directory": effective_directory}
            if agent:
                query = (query or {}) | {"agent": agent}

            # Prepare session creation body
            task_title = payload.get("title", "")
            create_body = {"title": f"Task {task_id}: {task_title}"}
            if agent:
                create_body["agent"] = agent
            if effective_directory:
                create_body["directory"] = effective_directory
            if effective_provider and effective_model_id:
                create_body["model"] = {
                    "providerID": effective_provider,
                    "modelID": effective_model_id,
                }
                logger.info(f"Task {task_id}: Creating session with model {effective_provider}/{effective_model_id}")

            # Create session
            logger.debug(f"Task {task_id}: Creating OpenCode session...")
            session_start = time.time()
            session = self.client.session.create(
                extra_body=create_body,
                extra_query=query,
            )
            session_duration = time.time() - session_start
            session_id = _get_attr(session, ["id"])
            if not session_id:
                logger.error(f"Task {task_id}: Failed to create OpenCode session - no session ID returned")
                return AgentResponse(ok=False, error="failed to create session")

            logger.info(f"Task {task_id}: Session created successfully: {session_id} (took {session_duration:.2f}s)")

            if not effective_provider or not effective_model_id:
                logger.error(f"Task {task_id}: Missing model configuration")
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
            thinking_enabled = False
            if provider_key == "zai-coding-plan" and model_key == "glm-4.7":
                chat_extra_body["thinking"] = {"type": "enabled", "clear_thinking": False}
                thinking_enabled = True
            if provider_key == "minimax" and "minimax-m2" in model_key:
                chat_extra_body["thinking"] = {"type": "enabled"}
                chat_extra_body["reasoning_split"] = True
                thinking_enabled = True

            # Add reasoning effort for OpenAI models (especially gpt-5.2-pro)
            if provider_key == "openai" and model_key == "gpt-5.2-pro":
                chat_extra_body["reasoningEffort"] = "xhigh"
                logger.debug(f"Task {task_id}: Set reasoningEffort=xhigh for gpt-5.2-pro")

            if thinking_enabled:
                logger.debug(f"Task {task_id}: Thinking capability enabled for {provider_key}/{model_key}")

            prompt_length = len(prompt_text)
            logger.info(f"Task {task_id}: Sending chat message to session {session_id} (prompt: {prompt_length} chars)")

            chat_start = time.time()
            response = None
            try:
                raw_response = self.client.session.with_raw_response.chat(
                    session_id,
                    provider_id=effective_provider,
                    model_id=effective_model_id,
                    parts=[{"type": "text", "text": prompt_text}],
                    extra_body=chat_extra_body if chat_extra_body else None,
                    extra_query=query,
                    timeout=min(30, self.timeout),
                )
                response_text = raw_response.http_response.text
                if response_text and response_text.strip():
                    try:
                        response = json.loads(response_text)
                    except json.JSONDecodeError:
                        logger.debug(f"Task {task_id}: Chat response not JSON, will poll for results")
                else:
                    logger.debug(f"Task {task_id}: Chat API returned empty response, will poll for results")
            except Exception as e:
                logger.debug(f"Task {task_id}: Chat API exception (will poll for results): {e}")
            chat_duration = time.time() - chat_start
            logger.debug(f"Task {task_id}: Chat response received in {chat_duration:.2f}s")

            # Retrieve latest message (immediate or poll)
            latest = None
            if response is not None:
                latest = _latest_from_response(response)
            if latest is None:
                latest = self._poll_latest_message(session_id, query, task_id)

            poll_count = 0
            if latest is None:
                logger.warning(f"Task {task_id}: No immediate response, polling for results...")
                latest = self._poll_latest_message(session_id, query, task_id, max_polls=10)
                poll_count = 10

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

            timed_out = latest is None
            if timed_out:
                logger.warning(f"Task {task_id}: Agent response timed out after {self.wait_seconds}s")
            else:
                msg_id = latest.get("message_id", "unknown") if latest else "unknown"
                msg_length = len(latest.get("text", "")) if latest else 0
                logger.info(f"Task {task_id}: Response received - msg_id={msg_id}, length={msg_length} chars")

            result = {
                "status": "ok",
                "agent": agent,
                "task_id": task_id,
                "session_id": session_id,
                "model": model_info,
                "prompt": prompt_text,
                "response": response_payload,
                "latest_message": latest,
                "error": None,
                "timed_out": timed_out,
            }
            try:
                return AgentResponse(ok=True, text=json.dumps(result))
            except (TypeError, ValueError) as e:
                logger.error(f"Task {task_id}: Failed to serialize response: {e}")
                return AgentResponse(ok=False, error=f"failed to serialize response: {e}")
        except Exception as exc:
            logger.exception(f"Task {task_id}: OpenCode error: {exc}")
            return AgentResponse(ok=False, error=str(exc))

    def _poll_latest_message(
        self,
        session_id: str,
        query: dict[str, Any] | None,
        task_id: str,
        max_polls: int = 240,
    ) -> dict[str, Any] | None:
        deadline = time.time() + self.wait_seconds
        poll_interval = 0.5
        poll_count = 0
        last_message_count = 0
        last_text_len = 0

        logger.debug(f"Task {task_id}: Starting polling for session {session_id}")

        while time.time() < deadline and poll_count < max_polls:
            messages = None
            poll_error = None
            try:
                messages = self.client.session.messages(
                    session_id,
                    extra_query=(query or {}) | {"limit": 50},
                )
            except Exception as e:
                poll_error = str(e)
                try:
                    raw = self.client.session.with_raw_response.messages(
                        session_id,
                        extra_query=(query or {}) | {"limit": 50},
                    )
                    messages = raw.http_response.json()
                except Exception:
                    messages = None

            if messages is None:
                if poll_error:
                    logger.debug(f"Task {task_id}: Poll #{poll_count} error: {poll_error}")
                else:
                    logger.debug(f"Task {task_id}: Poll #{poll_count}: no messages yet")

            items = _extract_items(messages)
            assistant = _latest_assistant_message(items)
            
            # Check for activity in the raw items (even if incomplete)
            latest_any = _get_latest_assistant_any_status(items)
            current_text_len = len(_extract_message_text(latest_any)) if latest_any else 0
            current_count = len(items)

            activity_detected = False
            if current_count != last_message_count:
                activity_detected = True
            elif current_text_len > last_text_len:
                activity_detected = True

            if activity_detected:
                if current_count != last_message_count:
                    logger.debug(f"Task {task_id}: Poll #{poll_count}: {current_count} messages (assistant: {'yes' if assistant else 'no'})")
                else:
                    logger.debug(f"Task {task_id}: Poll #{poll_count}: content growing ({last_text_len} -> {current_text_len} chars)")
                
                last_message_count = current_count
                last_text_len = current_text_len
                # Extend deadline if we see activity
                deadline = time.time() + self.wait_seconds
                logger.debug(f"Task {task_id}: Activity detected, extending deadline by {self.wait_seconds}s")

            if assistant:
                msg_id = assistant.get("message_id", "unknown")
                msg_length = len(assistant.get("text", ""))
                logger.info(f"Task {task_id}: Polling complete - found assistant message {msg_id} ({msg_length} chars)")
                return assistant

            poll_count += 1
            time.sleep(poll_interval)

        logger.warning(f"Task {task_id}: Polling timed out after {poll_count} polls ({self.wait_seconds}s)")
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
    newest = assistants[-1]
    if _has_incomplete_tool_call(newest):
        return None
    completed = _get_nested(newest, ["info", "time", "completed"])
    if not completed:
        return None

    latest = dict(newest)
    latest["message_id"] = _get_nested(newest, ["info", "id"])
    latest["created"] = _get_nested(newest, ["info", "time", "created"])
    latest["text"] = _extract_message_text(newest)
    latest["providerID"] = _get_nested(newest, ["info", "providerID"]) or _get_nested(
        newest, ["info", "model", "providerID"]
    )
    latest["modelID"] = _get_nested(newest, ["info", "modelID"]) or _get_nested(
        newest, ["info", "model", "modelID"]
    )
    latest["completed"] = completed
    return latest


def _get_latest_assistant_any_status(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    assistants = [item for item in items if _get_nested(item, ["info", "role"]) == "assistant"]
    if not assistants:
        return None
    assistants.sort(key=lambda m: _get_nested(m, ["info", "time", "created"]) or 0)
    return assistants[-1]


def _has_incomplete_tool_call(message: dict[str, Any]) -> bool:
    parts = message.get("parts")
    if not isinstance(parts, list):
        return False
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("type") != "tool":
            continue
        state = part.get("state")
        if not isinstance(state, dict):
            return True
        status = state.get("status")
        if status is None:
            return True
        if status == "completed":
            continue
        if status == "failed" or status == "error" or status == "cancelled":
            return True
    return False

def _extract_message_text(message: dict[str, Any]) -> str:
    parts = message.get("parts")
    text = _extract_text_from_content(parts)
    if text:
        return text

    content = message.get("content")
    text = _extract_text_from_content(content)
    if text:
        return text

    for key in ("text", "data"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            nested = value.get("text") or value.get("content")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()

    return ""

def _extract_text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, dict):
        candidate = content.get("text") or content.get("content") or content.get("data")
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
        if isinstance(candidate, list):
            return _extract_text_from_content(candidate)
    if isinstance(content, list):
        chunks: list[str] = []
        for part in content:
            if isinstance(part, str):
                if part.strip():
                    chunks.append(part.strip())
                continue
            if not isinstance(part, dict):
                continue
            if part.get("type") in {"text", "reasoning"}:
                value = part.get("text")
                if isinstance(value, str) and value.strip():
                    chunks.append(value.strip())
                continue
            candidate = part.get("content") or part.get("text") or part.get("data")
            if isinstance(candidate, str) and candidate.strip():
                chunks.append(candidate.strip())
                continue
            if isinstance(candidate, dict):
                nested = candidate.get("text") or candidate.get("content")
                if isinstance(nested, str) and nested.strip():
                    chunks.append(nested.strip())
        return "\n".join(chunks).strip()
    return ""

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
    if isinstance(obj, str):
        text = obj.strip()
        if text:
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
            except (json.JSONDecodeError, ValueError):
                pass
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
