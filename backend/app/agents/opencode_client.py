import json
import time

import httpx
from pydantic import BaseModel, ValidationError

from ..config import (
    AI_ENABLED,
    AI_MAX_OUTPUT_TOKENS,
    AI_TIMEOUT_SECONDS,
    OPENCODE_API_KEY,
    OPENCODE_BASE_URL,
    OPENCODE_MODEL,
)
from .ai_client import AIServiceError, StructuredGeneration


def ai_status():
    configured = bool(OPENCODE_API_KEY and OPENCODE_MODEL)
    if not AI_ENABLED:
        return {
            "available": False,
            "configured": configured,
            "connection_verified": False,
            "generation_successful": False,
            "provider": "opencode",
            "model": OPENCODE_MODEL or None,
            "mode": "deterministic_only",
            "reason": "AI_ENABLED=false; deterministic investigation remains available.",
        }
    if not configured:
        return {
            "available": False,
            "configured": False,
            "connection_verified": False,
            "generation_successful": False,
            "provider": "opencode",
            "model": OPENCODE_MODEL or None,
            "mode": "deterministic_only",
            "reason": "Set OPENCODE_API_KEY and OPENCODE_MODEL in backend/.env to enable OpenCode.",
        }
    return {
        "available": True,
        "configured": True,
        "connection_verified": False,
        "generation_successful": False,
        "provider": "opencode",
        "model": OPENCODE_MODEL,
        "mode": "opencode_enabled",
        "timeout_seconds": AI_TIMEOUT_SECONDS,
        "max_output_tokens": AI_MAX_OUTPUT_TOKENS,
        "reason": None,
    }


def _chat_completions_url():
    base = OPENCODE_BASE_URL.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def verify_connection():
    status = ai_status()
    if not status["configured"]:
        return status
    try:
        with httpx.Client(timeout=min(AI_TIMEOUT_SECONDS, 15), trust_env=False) as client:
            response = client.get(
                OPENCODE_BASE_URL.rsplit("/openai/v1", 1)[0] + "/v1/models",
                headers={"Authorization": f"Bearer {OPENCODE_API_KEY}"},
            )
    except httpx.TimeoutException:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "connection_failed",
            "reason": "OpenCode model discovery timed out.",
        })
        return status
    except httpx.HTTPError:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "connection_failed",
            "reason": "Could not reach the OpenCode inference service.",
        })
        return status
    if response.status_code in {401, 403}:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "authentication_failed",
            "reason": f"OpenCode authentication failed (HTTP {response.status_code}).",
        })
    elif response.status_code == 402:
        status.update({
            "available": False,
            "connection_verified": True,
            "mode": "billing_required",
            "reason": "OpenCode requires account credit or a subscribed plan (HTTP 402).",
        })
    elif response.status_code == 429:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "quota_exhausted",
            "reason": "OpenCode quota or rate limit was reached (HTTP 429).",
        })
    elif response.status_code >= 400:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "provider_error",
            "reason": f"OpenCode model discovery failed (HTTP {response.status_code}).",
        })
    else:
        status.update({"connection_verified": True, "reason": None})
    return status


def generate_structured(system_instruction: str, payload: dict, response_model: type[BaseModel]):
    status = ai_status()
    if not status["available"]:
        raise AIServiceError(status["reason"] or "OpenCode AI is not configured.")
    evidence_text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(evidence_text) > 50000:
        raise AIServiceError("Investigation evidence exceeds the configured AI input limit.")
    user_instruction = (
        "Return one valid JSON object that exactly matches the requested JSON schema. "
        "Cite only event IDs supplied in evidence_records. "
        "Do not add code fences or explanatory text.\n"
        "Evidence payload:\n" + evidence_text
    )
    body = {
        "model": OPENCODE_MODEL,
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_instruction},
        ],
        "max_tokens": AI_MAX_OUTPUT_TOKENS,
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    for attempt in range(3):
        try:
            with httpx.Client(timeout=AI_TIMEOUT_SECONDS, trust_env=False) as client:
                response = client.post(
                    _chat_completions_url(),
                    headers={
                        "Authorization": f"Bearer {OPENCODE_API_KEY}",
                        "Content-Type": "application/json",
                        "User-Agent": "Sentinel-Trace/1.0",
                    },
                    json=body,
                )
        except httpx.TimeoutException:
            if attempt == 2:
                raise AIServiceError("OpenCode request timed out.")
            time.sleep(0.35 * (2 ** attempt))
            continue
        except httpx.HTTPError as exc:
            raise AIServiceError(f"OpenCode connection failed: {type(exc).__name__}.") from exc
        if response.status_code in {401, 403}:
            raise AIServiceError(
                f"OpenCode authentication failed (HTTP {response.status_code})."
            )
        if response.status_code == 429:
            raise AIServiceError("OpenCode quota or rate limit was reached (HTTP 429).")
        if response.status_code == 402:
            raise AIServiceError(
                "OpenCode inference requires available account credit or a subscribed plan (HTTP 402)."
            )
        if response.status_code >= 500:
            if attempt == 2:
                raise AIServiceError(
                    f"OpenCode service is temporarily unavailable (HTTP {response.status_code})."
                )
            time.sleep(0.35 * (2 ** attempt))
            continue
        if response.status_code >= 400:
            raise AIServiceError(
                f"OpenCode rejected the request (HTTP {response.status_code}). "
                "Check the model and inference endpoint."
            )
        try:
            envelope = response.json()
            content = envelope["choices"][0]["message"]["content"]
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                )
            if not content:
                raise AIServiceError("OpenCode returned an empty response.")
            output = response_model.model_validate_json(content)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError, ValidationError) as exc:
            raise AIServiceError(
                "OpenCode returned malformed JSON or data that did not match the required schema."
            ) from exc
        usage = envelope.get("usage")
        token_usage = None
        if usage:
            token_usage = {
                key: value for key, value in {
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "output_tokens": usage.get("completion_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                }.items() if value is not None
            } or None
        return StructuredGeneration(output=output, token_usage=token_usage)
    raise AIServiceError("OpenCode request failed after the configured retry limit.")
