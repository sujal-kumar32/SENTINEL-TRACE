"""Backward-compatible Gemini-named provider exports.

OpenCode is the runtime provider. This module retains names used by existing
tests and integrations while delegating status to the provider-neutral client.
"""

import json
import time

from pydantic import BaseModel, ValidationError

from ..config import (
    GEMINI_API_KEY,
    GEMINI_MAX_OUTPUT_TOKENS,
    GEMINI_MODEL,
    GEMINI_TIMEOUT,
)
from .ai_client import AIServiceError as GeminiServiceError
from .ai_client import StructuredGeneration
from .opencode_client import ai_status, generate_structured as opencode_generate


def gemini_status():
    status = ai_status()
    status["legacy_name"] = "Gemini compatibility alias"
    return status


def _response_format(response_model):
    schema = response_model.model_json_schema()

    def strip(value):
        if isinstance(value, dict):
            return {
                key: strip(item)
                for key, item in value.items()
                if key not in {"default", "maxLength"}
            }
        if isinstance(value, list):
            return [strip(item) for item in value]
        return value

    result = strip(schema)
    result["additionalProperties"] = False
    return result


def generate_structured(system_instruction: str, payload: dict, response_model: type[BaseModel]):
    # Tests and legacy deployments may still configure GEMINI_* locally.
    if GEMINI_API_KEY and GEMINI_MODEL:
        try:
            from google import genai
            client = genai.Client(api_key=GEMINI_API_KEY)
            for attempt in range(3):
                try:
                    response = client.interactions.create(
                        model=GEMINI_MODEL,
                        input=json.dumps(payload, ensure_ascii=False),
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_format=_response_format(response_model),
                        store=False,
                        timeout=GEMINI_TIMEOUT,
                    )
                    text = response.output_text
                    if not text:
                        raise GeminiServiceError("Provider returned an empty structured response.")
                    output = response_model.model_validate_json(text)
                    usage = getattr(response, "usage_metadata", None) or getattr(response, "usage", None)
                    token_usage = None
                    if usage is not None:
                        token_usage = {
                            key: value for key, value in {
                                "prompt_tokens": getattr(usage, "total_input_tokens", None),
                                "output_tokens": getattr(usage, "total_output_tokens", None),
                                "total_tokens": getattr(usage, "total_tokens", None),
                            }.items() if value is not None
                        } or None
                    return StructuredGeneration(output=output, token_usage=token_usage)
                except ValidationError as exc:
                    raise GeminiServiceError("Provider returned JSON that did not match the required schema.") from exc
                except GeminiServiceError:
                    raise
                except Exception as exc:
                    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                    try:
                        status_code = int(status_code) if status_code is not None else None
                    except (TypeError, ValueError):
                        status_code = None
                    if status_code is not None and status_code not in {408, 500, 502, 503, 504}:
                        if status_code == 429:
                            raise GeminiServiceError(
                                "Provider quota or rate limit was reached (HTTP 429)."
                            ) from exc
                        raise GeminiServiceError(
                            f"Provider rejected API access (HTTP {status_code})."
                        ) from exc
                    if attempt == 2:
                        raise GeminiServiceError(
                            "Provider request failed due to backend network access or timeout."
                        )
                    time.sleep(0.35 * (2 ** attempt))
        except ImportError as exc:
            raise GeminiServiceError("The legacy google-genai package is not installed.") from exc
    return opencode_generate(system_instruction, payload, response_model)
