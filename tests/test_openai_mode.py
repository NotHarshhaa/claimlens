"""OpenAI extraction path, tested offline with a fake HTTP transport: request shape, quote checks and the key."""
import json

import httpx
import pytest

from app import ai
from app.config import settings

WITNESS = "It had been raining all evening. I heard a bang around 18:45 and saw the van behind the car."


@pytest.fixture
def fake_openai(monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append({"url": str(request.url), "auth": request.headers.get("authorization"), "body": json.loads(request.content)})
        facts = [{"field": "weather", "value": "wet", "quote": "raining"},                  # real quote, wording mapped
                 {"field": "event_time", "value": "18:45", "quote": "18:45"},
                 {"field": "location", "value": "the junction", "quote": "at the junction"}]  # not in the text: dropped
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": json.dumps({"facts": facts})}}],
                                         "usage": {"prompt_tokens": 210, "completion_tokens": 60}})

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    monkeypatch.setattr(ai, "_openai_client", lambda: httpx.Client(
        base_url="https://api.openai.com/v1", headers={"Authorization": "Bearer sk-test-not-a-real-key"},
        transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(ai, "settings", type(settings)(**{**settings.__dict__, "ai_mode": "openai"}))
    return seen


def test_openai_request_and_verification(client, fake_openai):
    from app.db import session_scope

    with session_scope() as s:
        facts, prov = ai.extract_text_facts(s, WITNESS, "sha-witness-openai-1")
    assert len(fake_openai) == 1
    req = fake_openai[0]
    assert req["url"].endswith("/chat/completions") and req["auth"] == "Bearer sk-test-not-a-real-key"
    assert req["body"]["model"] == "gpt-4.1-mini" and req["body"]["response_format"] == {"type": "json_object"}
    assert "<document>" in req["body"]["messages"][1]["content"] and "facts" in req["body"]["messages"][0]["content"]
    assert {f["field"]: f["value"] for f in facts} == {"weather": "rain", "event_time": "18:45"}   # "wet" -> rain; invented quote dropped
    assert prov["model"] == "gpt-4.1-mini" and prov["dropped_uncited"] == 1

    with session_scope() as s:                      # same file again: served from the cache, no second request
        ai.extract_text_facts(s, WITNESS, "sha-witness-openai-1")
    assert len(fake_openai) == 1


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY is not set"):
        ai._openai_client()
