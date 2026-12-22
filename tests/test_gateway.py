"""A gateway such as LiteLLM: models that wrap their JSON, or do not take response_format."""
import json

import httpx
import pytest

from app import ai


@pytest.mark.parametrize("text", ['{"a": {"b": 1}}', '```json\n{"a": {"b": 1}}\n```', 'Here it is:\n{"a": {"b": 1}}\nDone.'])
def test_json_is_found_inside_a_wrapped_reply(text):
    assert json.loads(ai.only_json(text)) == {"a": {"b": 1}}


def test_text_without_json_is_left_alone():
    assert ai.only_json("sorry") == "sorry"


def test_a_model_that_refuses_response_format_is_asked_again_without_it():
    seen = []

    def reply(request):
        body = json.loads(request.content)
        seen.append(body)
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"message": "UnsupportedParamsError: response_format"}})
        return httpx.Response(200, json={"ok": True})

    with httpx.Client(base_url="https://gateway.test", transport=httpx.MockTransport(reply)) as http:
        r = ai._openai_post(http, "/chat/completions", {"model": "m", "response_format": {"type": "json_object"}})
    assert r.status_code == 200 and len(seen) == 2 and seen[1] == {"model": "m"}
