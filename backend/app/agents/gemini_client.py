import json
import time
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from ..config import GEMINI_API_KEY, GEMINI_MAX_OUTPUT_TOKENS, GEMINI_MODEL, GEMINI_TIMEOUT


class GeminiServiceError(RuntimeError):
    pass


def _request_failure_message(status_code):
    if status_code == 400:
        return "Gemini rejected the request (HTTP 400). Check the model ID, API access, and structured-output support."
    if status_code in {401, 403}:
        return f"Gemini rejected API access (HTTP {status_code}). Check that the key is valid and Gemini API access is enabled for its project."
    if status_code == 404:
        return "Gemini could not find this model (HTTP 404). Check that the model ID is available to this API key."
    if status_code == 429:
        return "Gemini quota or rate limit was reached (HTTP 429). Check the account's quota and retry after reset or upgrade its plan."
    if status_code in {408, 500, 502, 503, 504}:
        return f"Gemini is temporarily unavailable (HTTP {status_code}). Try again later."
    if status_code is not None:
        return f"Gemini request failed with HTTP {status_code}."
    return "Gemini request failed without an HTTP status. Check backend network access and try again."


def _response_json_schema(response_model):
    unsupported_keys = {"default", "maxLength"}

    def filter_unsupported(value):
        if isinstance(value, dict):
            return {
                key: filter_unsupported(item)
                for key, item in value.items()
                if key not in unsupported_keys
            }
        if isinstance(value, list):
            return [filter_unsupported(item) for item in value]
        return value

    return filter_unsupported(response_model.model_json_schema())


@dataclass
class StructuredGeneration:
    output: BaseModel
    token_usage: dict | None


def gemini_status():
    if not GEMINI_API_KEY or not GEMINI_MODEL:
        return {
            "available": False,
            "mode": "deterministic_only",
            "model_configured": bool(GEMINI_MODEL),
            "api_key_configured": bool(GEMINI_API_KEY),
            "reason": "Set GEMINI_API_KEY and GEMINI_MODEL in backend/.env to enable Gemini.",
        }
    return {
        "available": True,
        "mode": "gemini_enabled",
        "model": GEMINI_MODEL,
        "timeout_seconds": GEMINI_TIMEOUT,
        "max_output_tokens": GEMINI_MAX_OUTPUT_TOKENS,
    }


def generate_structured(system_instruction: str, payload: dict, response_model: type[BaseModel]):
    if not GEMINI_API_KEY or not GEMINI_MODEL:
        raise GeminiServiceError("Gemini is not configured; deterministic investigation is still available.")
    try:
        from google import genai
    except ImportError as exc:
        raise GeminiServiceError("The google-genai package is not installed.") from exc

    try:
        client = genai.Client(api_key=GEMINI_API_KEY)
    except Exception as exc:
        raise GeminiServiceError(f"Gemini client initialization failed ({type(exc).__name__}).") from exc
    contents = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(contents) > 50000:
        raise GeminiServiceError("Investigation evidence exceeds the configured Gemini input limit.")

    for attempt in range(3):
        try:
            response = client.interactions.create(
                model=GEMINI_MODEL,
                input=contents,
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_format=_response_json_schema(response_model),
                generation_config={"max_output_tokens": GEMINI_MAX_OUTPUT_TOKENS},
                store=False,
                timeout=GEMINI_TIMEOUT,
            )
            text = response.output_text
            if not text:
                raise GeminiServiceError("Gemini returned an empty structured response.")
            output = response_model.model_validate_json(text)
            usage = getattr(response, "usage_metadata", None)
            if usage is None:
                usage = getattr(response, "usage", None)
            token_usage = None
            if usage is not None:
                token_usage = {
                    key: value for key, value in {
                        "prompt_tokens": getattr(usage, "total_input_tokens", None)
                        or getattr(usage, "prompt_token_count", None),
                        "output_tokens": getattr(usage, "total_output_tokens", None)
                        or getattr(usage, "candidates_token_count", None),
                        "total_tokens": getattr(usage, "total_tokens", None)
                        or getattr(usage, "total_token_count", None),
                    }.items() if value is not None
                } or None
            return StructuredGeneration(output=output, token_usage=token_usage)
        except ValidationError as exc:
            raise GeminiServiceError("Gemini returned JSON that did not match the required schema.") from exc
        except GeminiServiceError:
            raise
        except Exception as exc:
            status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            try:
                status_code = int(status_code) if status_code is not None else None
            except (TypeError, ValueError):
                status_code = None
            if status_code is not None and status_code not in {408, 500, 502, 503, 504}:
                raise GeminiServiceError(_request_failure_message(status_code)) from exc
            if attempt == 2:
                raise GeminiServiceError(_request_failure_message(status_code)) from exc
            time.sleep(0.35 * (2 ** attempt))
    raise GeminiServiceError("Gemini request failed after the configured retry limit.")
