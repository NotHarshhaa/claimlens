"""Claude-backed extraction for free text (witness statements, expert and police reports).

Cost rules: deterministic parsers run first; this is only called for free text. Results are cached
by (file hash, prompt version, model), so re-running the demo makes no new calls. AI_MODE=mock
(the default) makes no calls at all and uses a small regex extractor instead.
"""
import hashlib
import re

from pydantic import BaseModel
from sqlalchemy.orm import Session

from .config import settings
from .models import AiCache

TEXT_FIELDS = ["event_time", "event_date", "weather", "location", "impact_direction",
               "vehicle_speed", "cause_opinion", "damage_described", "police_reference"]

SYSTEM_PROMPT = (
    "You extract facts from insurance claim documents. Return only facts the text states. "
    f"Use only these field names: {', '.join(TEXT_FIELDS)}. "
    "For each fact, copy the exact supporting words from the document into `quote`, unchanged. "
    "If the text does not state a field, leave it out. Do not infer, judge or summarise."
)


class ExtractedFact(BaseModel):
    field: str
    value: str
    quote: str


class Extraction(BaseModel):
    facts: list[ExtractedFact]


def _cache_key(sha256: str, model: str) -> str:
    return hashlib.sha256(f"{sha256}|{settings.prompt_version}|{model}".encode()).hexdigest()


def _mock_extract(text: str) -> list[dict]:
    facts = []
    m = re.search(r"\b(raining|rain|wet|dry|sunny|clear|fog(?:gy)?|snow(?:ing)?)\b", text, re.I)
    if m:
        word = m.group(1).lower()
        value = "rain" if word in {"raining", "rain", "wet"} else "dry" if word in {"dry", "sunny", "clear"} else word
        facts.append({"field": "weather", "value": value, "quote": m.group(0)})
    m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if m:
        facts.append({"field": "event_time", "value": f"{int(m.group(1)):02d}:{m.group(2)}", "quote": m.group(0)})
    m = re.search(r"\b(rear|front|side)[- ]?(?:end|impact)?\b", text, re.I)
    if m:
        facts.append({"field": "impact_direction", "value": m.group(1).lower(), "quote": m.group(0)})
    m = re.search(r"\b(?:ref(?:erence)?|crime number)[:\s#]+([A-Z0-9-]{4,})", text, re.I)
    if m:
        facts.append({"field": "police_reference", "value": m.group(1), "quote": m.group(0)})
    return facts


def _claude_extract(text: str) -> tuple[list[dict], int, int]:
    import anthropic

    client = anthropic.Anthropic()
    resp = client.messages.parse(
        model=settings.extract_model,
        max_tokens=4000,
        system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": f"<document>\n{text}\n</document>"}],
        output_format=Extraction,
        output_config={"effort": "low"},
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        return [], resp.usage.input_tokens, resp.usage.output_tokens
    return ([f.model_dump() for f in resp.parsed_output.facts],
            resp.usage.input_tokens, resp.usage.output_tokens)


def extract_text_facts(s: Session, text: str, sha256: str) -> tuple[list[dict], dict]:
    """Return verified facts and a provenance dict. Facts whose quote is not in the text are dropped."""
    model = settings.extract_model if settings.ai_mode == "claude" else "mock-regex"
    key = _cache_key(sha256, model)
    cached = s.get(AiCache, key)
    if cached:
        raw, cache_hit = cached.result["facts"], True
    else:
        if settings.ai_mode == "claude":
            raw, tin, tout = _claude_extract(text)
        else:
            raw, tin, tout = _mock_extract(text), 0, 0
        s.add(AiCache(key=key, model=model, result={"facts": raw}, input_tokens=tin, output_tokens=tout))
        cache_hit = False

    verified = []
    for f in raw:
        if f.get("field") not in TEXT_FIELDS:
            continue
        start = text.find(f.get("quote", ""))
        if not f.get("quote") or start < 0:
            continue  # uncited or invented: dropped
        verified.append({**f, "locator": {"char_span": [start, start + len(f["quote"])]}})
    prov = {"kind": "model", "model": model, "prompt_version": settings.prompt_version, "cache_hit": cache_hit,
            "dropped_uncited": len(raw) - len(verified)}
    return verified, prov
