import json

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from app.agents import ai_provider, anthropic_client


class OutputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: str


def configure_provider(monkeypatch):
    monkeypatch.setattr(anthropic_client, "ANTHROPIC_API_KEY", "test-only-anthropic-key")
    monkeypatch.setattr(anthropic_client, "ANTHROPIC_MODEL", "claude-test-model")
    monkeypatch.setattr(anthropic_client, "ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1")
    monkeypatch.setattr(anthropic_client, "AI_ENABLED", True)


def test_anthropic_status_does_not_expose_api_key(monkeypatch):
    configure_provider(monkeypatch)
    status = anthropic_client.ai_status()
    assert status["available"] is True
    assert status["provider"] == "anthropic"
    assert "test-only-anthropic-key" not in json.dumps(status)


def test_anthropic_structured_request_uses_messages_api(monkeypatch):
    configure_provider(monkeypatch)
    captured = {}
    output = {"result": "supported"}

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            captured.update({"url": url, **kwargs})
            request = httpx.Request("POST", url)
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": json.dumps(output)}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 11, "output_tokens": 7},
                },
                request=request,
            )

    monkeypatch.setattr(anthropic_client.httpx, "Client", Client)
    result = anthropic_client.generate_structured(
        "Analyse evidence",
        {"investigation_id": "i-1", "evidence_records": []},
        OutputModel,
    )

    assert result.output.result == "supported"
    assert result.token_usage == {
        "prompt_tokens": 11,
        "output_tokens": 7,
        "total_tokens": 18,
    }
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"]["x-api-key"] == "test-only-anthropic-key"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert "Authorization" not in captured["headers"]
    assert captured["json"]["model"] == "claude-test-model"
    assert captured["json"]["system"] == "Analyse evidence"
    assert "JSON Schema" in captured["json"]["messages"][0]["content"]


@pytest.mark.parametrize("status_code,detail", [
    (401, "authentication failed"),
    (403, "authentication failed"),
    (429, "quota or rate limit"),
    (402, "billing or credits"),
])
def test_anthropic_http_errors_are_sanitized(monkeypatch, status_code, detail):
    configure_provider(monkeypatch)

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            request = httpx.Request("POST", url)
            return httpx.Response(
                status_code,
                json={"error": "provider-secret-detail"},
                request=request,
            )

    monkeypatch.setattr(anthropic_client.httpx, "Client", Client)
    with pytest.raises(anthropic_client.AIServiceError, match=detail) as error:
        anthropic_client.generate_structured("system", {}, OutputModel)
    assert "provider-secret-detail" not in str(error.value)
    assert "test-only-anthropic-key" not in str(error.value)


def test_provider_dispatch_selects_anthropic(monkeypatch):
    monkeypatch.setattr(ai_provider, "AI_PROVIDER", "anthropic")
    monkeypatch.setattr(
        anthropic_client,
        "ai_status",
        lambda: {"provider": "anthropic", "available": True},
    )
    assert ai_provider.ai_status()["provider"] == "anthropic"
