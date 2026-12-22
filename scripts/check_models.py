"""Which models behind OPENAI_BASE_URL can run ClaimLens? Reads .env, tests each model, prints the .env lines to use.

    python scripts/check_models.py                 list the models and test up to 12 of them
    python scripts/check_models.py gpt-x claude-y  test only these
Each chat model gets four small calls. The key is never printed.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if VENV.exists() and Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
    import subprocess
    sys.exit(subprocess.run([str(VENV), __file__, *sys.argv[1:]]).returncode)
sys.path.insert(0, str(ROOT))
import start  # noqa: E402

os.environ.update({k: v for k, v in start.read_env_file().items() if v})
os.environ["AI_TIMEOUT_S"] = "45"
from app import ai, investigator  # noqa: E402

PHOTO = ROOT / "app" / "sample_photos" / "photo_3.jpg"
NOT_CHAT = re.compile(r"embed|whisper|tts|audio|speech|transcri|image|imagen|dall|veo|video|sora|rerank|moderation|live|realtime", re.I)


def post(path, body):
    with ai._openai_client() as http:
        r = ai._openai_post(http, path, body, attempts=2)
    if r.status_code >= 400:
        raise RuntimeError(f"{r.status_code} {' '.join(r.text.split())[:160]}")
    return r.json()


def chat(model, messages, **more):
    return post("/chat/completions", {"model": model, "messages": messages, **more})["choices"][0]["message"]


def test_json(model):
    msg = chat(model, [{"role": "system", "content": ai.SYSTEM_PROMPT + ai.OPENAI_SHAPE},
                       {"role": "user", "content": "<document>\nIt was raining at 18:45.\n</document>"}],
               response_format={"type": "json_object"})
    facts = ai.Extraction.model_validate_json(ai.only_json(msg["content"])).facts
    assert any(f.field == "weather" for f in facts), "it missed the weather"


def test_photo(model):
    old, ai.agent_model = ai.agent_model, lambda: model
    try:
        text = ai.look(str(PHOTO), ai.VISION_PROMPT, response_format={"type": "json_object"})
    finally:
        ai.agent_model = old
    parts = [d.part for d in ai.PhotoReading.model_validate_json(ai.only_json(text)).damage]
    assert "front_bumper" in parts, f"it did not see the front bumper damage, only {parts}"


def test_tools(model):
    """A tool call, its result sent back, then a forced report: the three things the investigator does."""
    messages = [{"role": "system", "content": investigator.INVESTIGATOR},
                {"role": "user", "content": "Start by listing the files."}]
    first = chat(model, messages, tools=investigator.TOOLS, tool_choice="auto")
    assert first.get("tool_calls"), "it did not call a tool"
    messages.append(first)
    messages += [{"role": "tool", "tool_call_id": c["id"], "content": "witness_1.txt: The road was dry."} for c in first["tool_calls"]]
    last = chat(model, messages, tools=investigator.TOOLS,
                tool_choice={"type": "function", "function": {"name": "submit_report"}})
    calls = last.get("tool_calls") or []
    assert calls and calls[0]["function"]["name"] == "submit_report", "it did not submit a report when told to"
    json.loads(calls[0]["function"]["arguments"])


def attempt(test, model):
    began = time.monotonic()
    try:
        test(model)
        return True, f"ok {time.monotonic() - began:.0f}s"
    except Exception as e:  # noqa: BLE001 - any failure means "do not use this model"
        return False, f"FAILED: {type(e).__name__ if not str(e) else ' '.join(str(e).split())[:170]}"


def main():
    if not os.environ.get("OPENAI_API_KEY") or not os.environ.get("OPENAI_BASE_URL"):
        sys.exit("Set OPENAI_BASE_URL and OPENAI_API_KEY in .env first.")
    names = sys.argv[1:]
    if not names:
        try:
            with ai._openai_client() as http:
                r = http.get("/models")
            r.raise_for_status()
            names = [m["id"] for m in r.json()["data"]]
        except Exception as e:  # noqa: BLE001
            sys.exit(f"Could not list the models: {' '.join(str(e).split())[:200]}\nName them instead: python scripts/check_models.py MODEL ...")
        print(f"{len(names)} models available:\n  " + "\n  ".join(names) + "\n")
    embedders = [n for n in names if "embed" in n.lower()]
    chats = [n for n in names if not NOT_CHAT.search(n)]
    if not sys.argv[1:] and len(chats) > 12:
        print(f"Testing the first 12 of {len(chats)} chat models. Name models to test others.\n")
        chats = chats[:12]

    good = []
    for n in chats:
        print(n, flush=True)
        began, passed = time.monotonic(), []
        for label, test in (("facts and chat", test_json), ("photos", test_photo), ("agent tools", test_tools)):
            ok, note = attempt(test, n)
            passed.append(ok)
            print(f"    {label:<15}{note}", flush=True)
        if all(passed):
            good.append((time.monotonic() - began, n))
    embedder = None
    for n in embedders:
        ok, note = attempt(lambda m: post("/embeddings", {"model": m, "input": ["rear bumper"]})["data"][0]["embedding"][0], n)
        print(f"{n}\n    {'embeddings':<15}{note}")
        if ok:
            embedder = n
            break

    if not good:
        sys.exit("\nNo tested model passed everything. Try others by name, or start with --offline.")
    good.sort()
    print("\nThese do everything, fastest first: " + ", ".join(n for _, n in good))
    print(f"\nPut this in .env, with your own key:\n\nAI_MODE=openai\nOPENAI_BASE_URL={os.environ['OPENAI_BASE_URL']}\n"
          f"OPENAI_API_KEY=...\nOPENAI_MODEL={good[0][1]}")
    print(f"EMBEDDINGS=openai\nOPENAI_EMBED_MODEL={embedder}" if embedder else "EMBEDDINGS=local")


if __name__ == "__main__":
    main()
