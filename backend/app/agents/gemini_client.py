import json
import time
from dataclasses import dataclass

from pydantic import BaseModel, ValidationError

from ..config import GEMINI_API_KEY, GEMINI_MAX_OUTPUT_TOKENS, GEMINI_MODEL, GEMINI_TIMEOUT


class GeminiServiceError(RuntimeError):
    pass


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
        from google.genai import types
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
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=response_model,
                    max_output_tokens=GEMINI_MAX_OUTPUT_TOKENS,
                    http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT * 1000),
                ),
            )
            text = response.text
            if not text:
                raise GeminiServiceError("Gemini returned an empty structured response.")
            output = response_model.model_validate_json(text)
            usage = getattr(response, "usage_metadata", None)
            token_usage = None
            if usage is not None:
                token_usage = {
                    key: value for key, value in {
                        "prompt_tokens": getattr(usage, "prompt_token_count", None),
                        "output_tokens": getattr(usage, "candidates_token_count", None),
                        "total_tokens": getattr(usage, "total_token_count", None),
                    }.items() if value is not None
                } or None
            return StructuredGeneration(output=output, token_usage=token_usage)
        except ValidationError as exc:
            raise GeminiServiceError("Gemini returned JSON that did not match the required schema.") from exc
        except GeminiServiceError:
            raise
        except Exception as exc:
            status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            if status_code is not None and status_code not in {408, 429, 500, 502, 503, 504}:
                raise GeminiServiceError(f"Gemini request was rejected ({type(exc).__name__}).") from exc
            if attempt == 2:
                raise GeminiServiceError(f"Gemini request failed ({type(exc).__name__}).") from exc
            time.sleep(0.35 * (2 ** attempt))
    raise GeminiServiceError("Gemini request failed after the configured retry limit.")
