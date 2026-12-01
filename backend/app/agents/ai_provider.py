from ..config import AI_PROVIDER
from . import anthropic_client, opencode_client
from .ai_client import AIServiceError


def _selected_provider():
    providers = {
        "anthropic": anthropic_client,
        "opencode": opencode_client,
    }
    try:
        return providers[AI_PROVIDER]
    except KeyError as exc:
        raise AIServiceError(
            "AI_PROVIDER must be either 'anthropic' or 'opencode'."
        ) from exc


def ai_status():
    try:
        return _selected_provider().ai_status()
    except AIServiceError as exc:
        return {
            "available": False,
            "configured": False,
            "connection_verified": False,
            "generation_successful": False,
            "provider": AI_PROVIDER,
            "model": None,
            "mode": "unsupported_provider",
            "reason": str(exc),
        }


def verify_connection():
    return _selected_provider().verify_connection()


def generate_structured(system_instruction, payload, response_model):
    return _selected_provider().generate_structured(
        system_instruction, payload, response_model,
    )
