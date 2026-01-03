"""Token extraction helpers for agent responses."""

import json
from typing import Any


def extract_token_info(response_text: str | None) -> dict[str, int]:
    """Extract token usage from agent response if available."""
    if not response_text:
        return {}
    try:
        parsed = json.loads(response_text)
    except json.JSONDecodeError:
        return {}
    
    result: dict[str, int] = {}
    
    # Try common paths for token info
    if isinstance(parsed, dict):
        # Path 1: tokens at top level
        if isinstance(parsed.get("tokens"), dict):
            tokens = parsed.get("tokens")
            if isinstance(tokens, dict):
                input_tokens: Any = tokens.get("input", tokens.get("prompt"))
                output_tokens: Any = tokens.get("output", tokens.get("completion"))
                if isinstance(input_tokens, (int, float)):
                    result["tokens_in"] = int(input_tokens)
                if isinstance(output_tokens, (int, float)):
                    result["tokens_out"] = int(output_tokens)
        
        # Path 2: response.info.tokens
        if "info" in parsed and isinstance(parsed["info"], dict):
            info = parsed["info"]
            if "tokens" in info and isinstance(info["tokens"], dict):
                tokens = info["tokens"]
                input_tokens: Any = tokens.get("input", tokens.get("prompt"))
                output_tokens: Any = tokens.get("output", tokens.get("completion"))
                if isinstance(input_tokens, (int, float)):
                    result["tokens_in"] = int(input_tokens)
                if isinstance(output_tokens, (int, float)):
                    result["tokens_out"] = int(output_tokens)
    
    return result
