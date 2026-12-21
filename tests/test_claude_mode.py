"""Claude mode without network or a key: the real SDK call runs against a fake HTTP transport.

Checks the request ClaimLens sends (model, structured output, effort, cached system prompt) and that
the response is verified (quotes must be in the text), normalised and cached.
"""
import json

import anthropic
try:  # newer SDKs use httpx2; older ones httpx
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx
import pytest

from app import ai
from app.config import settings

WITNESS = ("I was waiting to cross at about 18:40. The road was dry and the van "
           "drove into the back of the car. It was a rear impact.")


@pytest.fixture
def fake_claude(monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        facts = [
            {"field": "weather", "value": "Dry road", "quote": "The road was dry"},
            {"field": "event_time", "value": "18:40", "quote": "about 18:40"},
            {"field": "impact_direction", "value": "rear", "quote": "a rear impact"},
            {"field": "vehicle_speed", "value": "30 mph", "quote": "going about 30"},  # not in the text
            {"field": "fraud_score", "value": "high", "quote": "rear impact"},           # not an allowed field
        ]
        return httpx.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": settings.extract_model,
            "content": [{"type": "text", "text": json.dumps({"facts": facts})}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 420, "output_tokens": 95},
        })

    client = anthropic.Anthropic(api_key="dummy-for-offline-test",
                                 http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(ai, "_client", lambda: client)
    monkeypatch.setattr(ai, "settings", type(settings)(**{**settings.__dict__, "ai_mode": "claude"}))
    return seen


def test_claude_request_and_verification(client, fake_claude):  # `client` starts the app and database
    from app.db import session_scope

    with session_scope() as s:
        facts, prov = ai.extract_text_facts(s, WITNESS, "sha-witness-claude-1")

    # One request, shaped as intended
    assert len(fake_claude) == 1
    body = fake_claude[0]
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "temperature" not in body and "thinking" not in body

    # Invented quote and unknown field dropped; values normalised; spans point at the quote
    got = {f["field"]: f for f in facts}
    assert set(got) == {"weather", "event_time", "impact_direction"}
    assert got["weather"]["value"] == "dry"
    start, end = got["weather"]["locator"]["char_span"]
    assert WITNESS[start:end] == "The road was dry"
    assert prov["model"] == "claude-haiku-5-5" and prov["dropped_uncited"] == 2 and prov["cache_hit"] is False

    # Same file again: served from cache, no second call
    with session_scope() as s:
        _, prov2 = ai.extract_text_facts(s, WITNESS, "sha-witness-claude-1")
    assert prov2["cache_hit"] is True and len(fake_claude) == 1


def test_claude_refusal_yields_no_facts(client, monkeypatch):
    def handler(request):
        return httpx.Response(200, json={
            "id": "msg_r", "type": "message", "role": "assistant", "model": settings.extract_model,
            "content": [], "stop_reason": "refusal", "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 0}})

    c = anthropic.Anthropic(api_key="dummy-for-offline-test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(ai, "_client", lambda: c)
    monkeypatch.setattr(ai, "settings", type(settings)(**{**settings.__dict__, "ai_mode": "claude"}))
    from app.db import session_scope

    with session_scope() as s:
        facts, prov = ai.extract_text_facts(s, WITNESS, "sha-witness-refusal")
    assert facts == [] and prov["dropped_uncited"] == 0


def test_sample_case_in_claude_mode(client, monkeypatch):
    """Whole sample case with model-style wording: the weather clash is still found, nothing extra."""
    import re

    from tests.conftest import auth

    def handler(request):
        doc = json.loads(request.content)["messages"][0]["content"]
        facts = []
        if m := re.search(r"road was dry|raining[^.]*", doc):
            facts.append({"field": "weather", "value": "Dry, clear" if "dry" in m.group(0) else "Raining heavily",
                          "quote": m.group(0)})
        if m := re.search(r"(?:about |at )?\d{1,2}:\d{2}", doc):
            facts.append({"field": "event_time", "value": m.group(0).replace("about ", "approx. "), "quote": m.group(0)})
        return httpx.Response(200, json={
            "id": "msg_s", "type": "message", "role": "assistant", "model": settings.extract_model,
            "content": [{"type": "text", "text": json.dumps({"facts": facts})}],
            "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 300, "output_tokens": 60}})

    c = anthropic.Anthropic(api_key="dummy-for-offline-test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(ai, "_client", lambda: c)
    monkeypatch.setattr(ai, "settings", type(settings)(**{**settings.__dict__, "ai_mode": "claude",
                                                         "prompt_version": "extract-e2e"}))
    ada = auth(client, "ada")
    case = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    st = client.get(f"/cases/{case}", headers=ada).json()
    weather = sorted(f["value"] for f in st["facts"] if f["field"] == "weather")
    assert weather == ["dry", "rain"]
    keys = {i["key"] for i in client.get(f"/cases/{case}/issues", headers=ada).json()}
    assert "narrative:weather" in keys
    assert {k.split(":")[0] for k in keys} <= {"temporal", "arith", "quantum-parts", "narrative", "duplicate", "gap"}
