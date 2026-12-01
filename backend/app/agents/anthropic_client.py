import json
import time

import httpx
from pydantic import BaseModel, ValidationError

from ..config import (
    AI_ENABLED,
    AI_MAX_OUTPUT_TOKENS,
    AI_TIMEOUT_SECONDS,
    ANTHROPIC_API_KEY,
    ANTHROPIC_BASE_URL,
    ANTHROPIC_MODEL,
)
from .ai_client import AIServiceError, StructuredGeneration


def ai_status():
    configured = bool(ANTHROPIC_API_KEY and ANTHROPIC_MODEL)
    if not AI_ENABLED:
        return {
            "available": False,
            "configured": configured,
            "connection_verified": False,
            "generation_successful": False,
            "provider": "anthropic",
            "model": ANTHROPIC_MODEL or None,
            "mode": "deterministic_only",
            "reason": "AI_ENABLED=false; deterministic investigation remains available.",
        }
    if not configured:
        return {
            "available": False,
            "configured": False,
            "connection_verified": False,
            "generation_successful": False,
            "provider": "anthropic",
            "model": ANTHROPIC_MODEL or None,
            "mode": "deterministic_only",
            "reason": "Set ANTHROPIC_API_KEY and ANTHROPIC_MODEL in backend/.env to enable Claude API.",
        }
    return {
        "available": True,
        "configured": True,
        "connection_verified": False,
        "generation_successful": False,
        "provider": "anthropic",
        "model": ANTHROPIC_MODEL,
        "mode": "anthropic_enabled",
        "timeout_seconds": AI_TIMEOUT_SECONDS,
        "max_output_tokens": AI_MAX_OUTPUT_TOKENS,
        "reason": None,
    }


def _url(path):
    base = ANTHROPIC_BASE_URL.rstrip("/")
    if base.endswith(path):
        return base
    if path.startswith("/v1/") and base.endswith("/v1"):
        return base + path[3:]
    return base + path


def _headers():
    return {
        "x-api-key": ANTHROPIC_API_KEY,
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
        "User-Agent": "SENTINEL-TRACE/1.0",
    }


def verify_connection():
    status = ai_status()
    if not status["configured"]:
        return status
    try:
        with httpx.Client(timeout=min(AI_TIMEOUT_SECONDS, 15), trust_env=False) as client:
            response = client.get(_url("/v1/models"), headers=_headers())
    except httpx.TimeoutException:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "connection_failed",
            "reason": "Anthropic model discovery timed out.",
        })
        return status
    except httpx.HTTPError:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "connection_failed",
            "reason": "Could not reach the Anthropic API.",
        })
        return status
    if response.status_code in {401, 403}:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "authentication_failed",
            "reason": f"Anthropic authentication failed (HTTP {response.status_code}).",
        })
    elif response.status_code == 402:
        status.update({
            "available": False,
            "connection_verified": True,
            "mode": "billing_required",
            "reason": "Anthropic API billing or credits are required (HTTP 402).",
        })
    elif response.status_code == 429:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "quota_exhausted",
            "reason": "Anthropic API quota or rate limit was reached (HTTP 429).",
        })
    elif response.status_code >= 400:
        status.update({
            "available": False,
            "connection_verified": False,
            "mode": "provider_error",
            "reason": f"Anthropic model discovery failed (HTTP {response.status_code}).",
        })
    else:
        status.update({"connection_verified": True, "reason": None})
    return status


def generate_structured(
    system_instruction: str,
    payload: dict,
    response_model: type[BaseModel],
):
    status = ai_status()
    if not status["available"]:
        raise AIServiceError(status["reason"] or "Claude API is not configured.")

    evidence_text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(evidence_text) > 50000:
        raise AIServiceError("Investigation evidence exceeds the configured AI input limit.")

    schema_text = json.dumps(response_model.model_json_schema(), ensure_ascii=False)
    user_instruction = (
        "Return one valid JSON object that matches this JSON Schema exactly. "
        "Cite only event IDs supplied in evidence_records. "
        "Do not add code fences or explanatory text.\n"
        "JSON Schema:\n" + schema_text + "\n"
        "Evidence payload:\n" + evidence_text
    )
    body = {
        "model": ANTHROPIC_MODEL,
        "max_tokens": AI_MAX_OUTPUT_TOKENS,
        "temperature": 0,
        "system": system_instruction,
        "messages": [{"role": "user", "content": user_instruction}],
    }

    for attempt in range(3):
        try:
            with httpx.Client(timeout=AI_TIMEOUT_SECONDS, trust_env=False) as client:
                response = client.post(
                    _url("/v1/messages"),
                    headers=_headers(),
                    json=body,
                )
        except httpx.TimeoutException:
            if attempt == 2:
                raise AIServiceError("Anthropic request timed out.")
            time.sleep(0.35 * (2 ** attempt))
            continue
        except httpx.HTTPError as exc:
            raise AIServiceError(
                f"Anthropic connection failed: {type(exc).__name__}."
            ) from exc

        if response.status_code in {401, 403}:
            raise AIServiceError(
                f"Anthropic authentication failed (HTTP {response.status_code})."
            )
        if response.status_code == 402:
            raise AIServiceError(
                "Anthropic API billing or credits are required (HTTP 402)."
            )
        if response.status_code == 429:
            raise AIServiceError("Anthropic API quota or rate limit was reached (HTTP 429).")
        if response.status_code >= 500:
            if attempt == 2:
                raise AIServiceError(
                    f"Anthropic service is temporarily unavailable (HTTP {response.status_code})."
                )
            time.sleep(0.35 * (2 ** attempt))
            continue
        if response.status_code >= 400:
            raise AIServiceError(
                f"Anthropic rejected the request (HTTP {response.status_code}). "
                "Check the API model and endpoint."
            )

        try:
            envelope = response.json()
            blocks = envelope["content"]
            content = "".join(
                block.get("text", "")
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            )
            if not content:
                raise AIServiceError("Anthropic returned an empty response.")
            if envelope.get("stop_reason") == "max_tokens":
                raise AIServiceError("Anthropic response exceeded the configured output limit.")
            output = response_model.model_validate_json(content)
        except (KeyError, TypeError, json.JSONDecodeError, ValidationError) as exc:
            raise AIServiceError(
                "Anthropic returned malformed JSON or data that did not match the required schema."
            ) from exc

        usage = envelope.get("usage") or {}
        input_tokens = usage.get("input_tokens")
        output_tokens = usage.get("output_tokens")
        token_usage = {
            key: value
            for key, value in {
                "prompt_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": (
                    input_tokens + output_tokens
                    if input_tokens is not None and output_tokens is not None
                    else None
                ),
            }.items()
            if value is not None
        } or None
        return StructuredGeneration(output=output, token_usage=token_usage)

    raise AIServiceError("Anthropic request failed after the configured retry limit.")
