import json

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from app.agents import opencode_client


class OutputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: str


def test_opencode_missing_key_is_deterministic_only(monkeypatch):
    monkeypatch.setattr(opencode_client, "OPENCODE_API_KEY", None)
    status = opencode_client.ai_status()
    assert status["available"] is False
    assert status["mode"] == "deterministic_only"


def test_opencode_structured_request_and_schema(monkeypatch):
    monkeypatch.setattr(opencode_client, "OPENCODE_API_KEY", "test-key")
    monkeypatch.setattr(opencode_client, "OPENCODE_MODEL", "test-model")
    monkeypatch.setattr(opencode_client, "OPENCODE_BASE_URL", "https://opencode.ai/inference/openai/v1")
    monkeypatch.setattr(opencode_client, "AI_ENABLED", True)
    captured = {}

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
                    "choices": [{"message": {"content": json.dumps({"result": "supported"})}}],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
                },
                request=request,
            )

    monkeypatch.setattr(opencode_client.httpx, "Client", Client)
    result = opencode_client.generate_structured(
        "Analyse evidence",
        {"investigation_id": "i-1", "evidence_records": []},
        OutputModel,
    )
    assert result.output.result == "supported"
    assert result.token_usage["total_tokens"] == 18
    assert captured["url"].endswith("/chat/completions")
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["model"] == "test-model"
    assert captured["json"]["response_format"]["type"] == "json_object"


@pytest.mark.parametrize("status_code,detail", [
    (401, "authentication failed"),
    (403, "authentication failed"),
    (429, "quota or rate limit"),
    (402, "credit or a subscribed plan"),
])
def test_opencode_http_errors(monkeypatch, status_code, detail):
    monkeypatch.setattr(opencode_client, "OPENCODE_API_KEY", "test-key")
    monkeypatch.setattr(opencode_client, "OPENCODE_MODEL", "test-model")
    monkeypatch.setattr(opencode_client, "AI_ENABLED", True)

    class Client:
        def __init__(self, *args, **kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def post(self, url, **kwargs):
            request = httpx.Request("POST", url)
            return httpx.Response(status_code, json={"error": "private detail"}, request=request)

    monkeypatch.setattr(opencode_client.httpx, "Client", Client)
    with pytest.raises(opencode_client.AIServiceError, match=detail):
        opencode_client.generate_structured("system", {}, OutputModel)
