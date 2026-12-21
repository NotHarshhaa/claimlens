"""Find out which provider an API key belongs to. The key is read from an environment variable or typed
(hidden), is only sent to that provider's model-list endpoint, and is never saved (only its first six characters are shown).

Run:  python scripts/check_key.py
"""
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402,F401  (turns on system certificates)
import httpx  # noqa: E402

TESTS = {
    "OpenAI": ("OPENAI_API_KEY", "https://api.openai.com/v1/models", lambda k: {"Authorization": f"Bearer {k}"}),
    "Anthropic": ("ANTHROPIC_API_KEY", "https://api.anthropic.com/v1/models",
                  lambda k: {"x-api-key": k, "anthropic-version": "2023-06-01"}),
}
SETUP = {
    "OpenAI": ['$env:AI_MODE = "openai"', '$env:OPENAI_API_KEY = "<your key>"'],
    "Anthropic": ['$env:AI_MODE = "claude"', '$env:ANTHROPIC_API_KEY = "<your key>"'],
}


def main() -> int:
    key = next((os.environ[v] for v, _, _ in TESTS.values() if os.environ.get(v)), "") or getpass.getpass("API key (hidden): ").strip()
    if not key:
        print("No key given.")
        return 2
    print(f"Key shape: starts with '{key[:6]}…', {len(key)} characters. Testing each provider:")
    works = []
    for name, (_, url, headers) in TESTS.items():
        try:
            r = httpx.get(url, headers=headers(key), timeout=20)
            print(f"  {name:<10} HTTP {r.status_code}  {'works' if r.status_code == 200 else (r.json().get('error', {}).get('message', r.text)[:90] if r.headers.get('content-type', '').startswith('application/json') else r.text[:90])}")
            if r.status_code == 200:
                works.append(name)
        except httpx.HTTPError as e:
            print(f"  {name:<10} could not connect: {type(e).__name__}: {str(e)[:110]}")
    if not works:
        print("\nNo provider accepted this key from here. If you reach the internet through a gateway, you also need its base URL.")
        return 1
    print(f"\nThis key works with {works[0]}. In the window where you start the API, run:")
    print("\n".join(SETUP[works[0]]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
