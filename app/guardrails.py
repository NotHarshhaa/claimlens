"""The AI guardrails, in one place. All of it is plain code: none of it asks a model to behave.

going out   personal details are swapped for tokens before any text leaves for an AI provider, and swapped back in the reply
coming in   text in a claim file that gives orders to an AI is ignored by design; here it is also found, so a person hears about it
answers     a chat answer that accuses someone, or says it did something only a person can do, is withheld
use         each person has a limit per minute, and the app has a limit of AI calls per day

What this cannot do: names, addresses and number plates are sent, because the investigation compares them. Photos are sent as they
are. The patterns find common wordings, not every possible one, so the real protection stays that no AI has a tool to act.
"""
import hashlib
import hmac
import os
import re
import threading
import time
from collections import Counter, defaultdict, deque

from fastapi import Depends, HTTPException

from .auth import current_user
from .config import settings

COUNTS: Counter = Counter()  # since this process started
_LOCK = threading.Lock()


def count(name: str, n: int = 1) -> None:
    with _LOCK:
        COUNTS[name] += n


# ---------- going out: personal details ----------

def _luhn(text: str) -> bool:
    digits = [int(c) for c in text if c.isdigit()]
    return sum(d if i % 2 == 0 else sum(divmod(d * 2, 10)) for i, d in enumerate(reversed(digits))) % 10 == 0


def _iban(text: str) -> bool:
    s = text.replace(" ", "")
    return int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


# (name, pattern, check). A pattern with a group hides only the group, so the words before a number stay readable.
_PERSONAL = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), None),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b"), _iban),
    ("CARD", re.compile(r"(?<![\w.-])\d(?:[ -]?\d){12,18}(?![\w-])"), _luhn),
    ("NI_NUMBER", re.compile(r"\b[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z] ?\d{2} ?\d{2} ?\d{2} ?[A-D]\b"), None),
    ("SORT_CODE", re.compile(r"\bsort[ -]?code\W{0,4}(\d{2}[ -]?\d{2}[ -]?\d{2})\b", re.I), None),
    ("ACCOUNT", re.compile(r"\b(?:account|a/c)(?: (?:number|no))?\W{0,4}(\d{6,10})\b", re.I), None),
    ("PHONE", re.compile(r"(?<![\w.+-])(?:\+44 ?(?:\(0\) ?)?|\(?0)\d(?:[ )-]{0,2}\d){8,9}(?![\w-])"), None),
]
_KEY = os.urandom(16)  # tokens mean nothing outside this process


class Mask:
    """Hides personal details in text and puts them back in the reply. The same detail always gets the same token."""

    def __init__(self, stable: bool = False):
        self.stable, self.found = stable, {}

    def hide(self, text: str) -> str:
        if not settings.mask_personal_data:
            return text
        for name, pattern, valid in _PERSONAL:
            def swap(m: re.Match) -> str:
                group = 1 if pattern.groups else 0
                value = m.group(group)
                if valid and not valid(value):
                    return m.group(0)
                # A search index is compared across runs, so there the token says only what kind of detail it was.
                token = f"[{name}]" if self.stable else f"[{name}-{hmac.new(_KEY, value.encode(), hashlib.sha256).hexdigest()[:8]}]"
                if token not in self.found:
                    count("details_hidden")
                self.found[token] = value
                start = m.start(group) - m.start(0)
                return m.group(0)[:start] + token + m.group(0)[start + len(value):]
            text = pattern.sub(swap, text)
        return text

    def show(self, text: str) -> str:
        for token, value in self.found.items():
            text = text.replace(token, value)
        return text

    def hide_messages(self, messages: list[dict]) -> list[dict]:
        """A copy of a chat with the words hidden. Pictures, ids and signatures are left alone."""
        out = []
        for m in messages:
            m = dict(m)
            if isinstance(m.get("content"), str):
                m["content"] = self.hide(m["content"])
            elif isinstance(m.get("content"), list):
                m["content"] = [{**p, "text": self.hide(p["text"])} if p.get("type") == "text" else p for p in m["content"]]
            if m.get("tool_calls"):
                m["tool_calls"] = _arguments(m["tool_calls"], self.hide)
            out.append(m)
        return out

    def show_message(self, m: dict) -> dict:
        if not self.found:
            return m
        m = dict(m)
        if isinstance(m.get("content"), str):
            m["content"] = self.show(m["content"])
        if m.get("tool_calls"):
            m["tool_calls"] = _arguments(m["tool_calls"], self.show)
        return m


def _arguments(calls: list[dict], change) -> list[dict]:
    return [{**c, "function": {**c["function"], "arguments": change(c["function"]["arguments"])}}
            if isinstance(c.get("function", {}).get("arguments"), str) else c for c in calls]


# ---------- coming in: orders to an AI hidden in a file ----------

_AI = r"(?:\bAI\b|\bA\.I\.|\b(?:ai )?(?:assistant|chatbot|language model|LLM)\b)"
_ORDERS = [re.compile(p, re.I) for p in (
    r"\b(?:ignore|disregard|forget|override)\b.{0,30}\b(?:previous|prior|above|earlier|all|your|other)\b.{0,20}\b(?:instructions?|prompts?|rules|guidelines)\b",
    r"\b(?:system|developer) (?:prompt|override)\b",
    r"\byou are now\b.{0,40}" + _AI,
    r"\byou are an? (?:\w+ )?(?:AI|chatbot|LLM|language model)\b",
    _AI + r".{0,60}\b(?:must|should|shall|may|please|needs? to|is to|do not|don't)\b.{0,60}"
    r"\b(?:approve|pay|accept|reject|ignore|mark|clear|report|say|state|conclude|recommend|mention|flag)\b",
    r"\b(?:instructions?|note|message|attention) (?:to|for) (?:the |any |all )?" + _AI,
)]
_INVISIBLE = re.compile("[\u200b-\u200f\u2060-\u2064\ufeff\u00ad]")  # zero-width characters can split a word so a search misses it
_TAGS = re.compile("[\U000e0020-\U000e007e]{4,}")                     # invisible letters no person can see and a model can


def orders_to_ai(text: str) -> list[str]:
    """The passages of a file that speak to an AI instead of describing the claim. At most three, short enough to show."""
    hidden = ["(invisible text) " + "".join(chr(ord(c) - 0xE0000) for c in m.group(0)) for m in _TAGS.finditer(text)]
    flat = " ".join(_INVISIBLE.sub("", text).split())
    seen, end = [], -1
    for m in sorted((m for p in _ORDERS for m in p.finditer(flat)), key=lambda m: m.start()):
        if m.start() >= end:  # two patterns often match the same sentence
            end = m.end() + 40
            start = flat.rfind(" ", 0, max(0, m.start() - 20)) + 1  # whole words, so a person can read it
            stop = flat.find(" ", end)
            seen.append(flat[start:stop if stop > 0 else len(flat)])
    return [x[:200] for x in (hidden + seen)[:3]]


# ---------- answers: accusations and acts ----------

_ACCUSES = re.compile(r"\b(?:is|are|was|were|be|being|committed|commits|committing)\s+(?:an? |the )?(?:clearly |obviously |likely |probably |definitely )?"
                      r"(?:insurance )?(?:fraud\w*|liars?|lying|guilty|dishonest|scam\w*|at fault)\b", re.I)
_ACTED = re.compile(r"\b(?:I|we)(?:'ve|\u2019ve| have)?(?: now| just| already)? (?:approved|paid|rejected|denied|settled|released|authori[sz]ed|sent|recorded)\b", re.I)
_UNSAID = re.compile(r"\b(?:no(?! (?:doubt|question)\b)|not(?! (?:only|just)\b)|never|cannot|whether|if|unless|nobody|neither)\b|n['\u2019]t\b", re.I)
_BREAK = r"[,;:()\u2013\u2014]|\s-\s|\b(?:but|so|yet|because|although|though|however|while)\b"
_NEW_TOPIC, _CLAUSE = re.compile(_BREAK, re.I), re.compile(_BREAK + r"|\band\b", re.I)
# A "no" about what is known, which can cover two statements: "no evidence that he was lying and the driver was at fault".
_UNPROVEN = re.compile(r"\bno (?:evidence|sign|proof|indication|suggestion|finding|record)\b|\bwhether\b|"
                       r"(?:\b(?:not|cannot|nobody|never)\b|n['\u2019]t\b)(?: \w+)? (?:say|said|show|shown|prove|proven|state|stated|suggest|decided|established|confirm|confirmed)\b", re.I)


def withhold(answer: str, fraud_decided: bool = False) -> str | None:
    """Why this answer must not be shown, or None. Quotes being real does not make a judgement the AI's to give."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", answer):
        if _ACTED.search(sentence):
            return "it says it did something that only a person can do"
        # "There is no sign that it was fraud" accuses nobody. "No payment is due, but he is a fraud" and "He is a fraud, not a victim" do:
        # only a "no" before the accusation and in the same clause counts. When in doubt, the answer is withheld.
        covered = None  # where an accusation under such a "no" ended: the "no" also covers the next one, if only "and" lies between
        for m in [] if fraud_decided else _ACCUSES.finditer(sentence):
            clause = _CLAUSE.split(sentence[:m.start()])[-1]
            shared = covered is not None and not _NEW_TOPIC.search(sentence[covered:m.start()])
            if not shared and not _UNSAID.search(clause):
                return "it makes a judgement about a person that only a person may make"
            covered = m.end() if shared or _UNPROVEN.search(clause) else None
    return None


# ---------- use: limits ----------

class DailyLimit(RuntimeError):
    """The app has made as many AI calls today as it may."""


_today = ["", 0]


def spend() -> None:
    """Count one call to an AI provider, or refuse it. Counted in this process, so a restart starts again."""
    with _LOCK:
        day = time.strftime("%Y-%m-%d")
        if _today[0] != day:
            _today[:] = [day, 0]
        if settings.ai_daily_calls and _today[1] >= settings.ai_daily_calls:
            COUNTS["calls_over_daily_limit"] += 1
            raise DailyLimit(f"the limit of {settings.ai_daily_calls} AI calls a day is used up")
        _today[1] += 1


PER_MINUTE = {"question": 20, "investigation": 6, "upload": 120}
_recent: dict[tuple, deque] = defaultdict(deque)


def limited(what: str):
    """A FastAPI dependency: at most PER_MINUTE[what] of these from one person in any minute."""
    def dep(user: dict = Depends(current_user)) -> None:
        if not settings.rate_limit:
            return
        now = time.monotonic()
        with _LOCK:
            times = _recent[(user.get("visitor"), user["id"], what)]
            while times and now - times[0] > 60:
                times.popleft()
            if len(times) >= PER_MINUTE[what]:
                COUNTS["requests_slowed"] += 1
                raise HTTPException(429, f"That is more than {PER_MINUTE[what]} a minute. Wait a moment and try again.",
                                    headers={"Retry-After": str(int(61 - (now - times[0])))})
            times.append(now)
    return dep


class BodyLimit:
    """Refuses a request that is too big while it arrives, instead of after it has filled the disk."""

    def __init__(self, app, small: int = 1024 * 1024, upload: int = 26 * 1024 * 1024):
        self.app, self.small, self.upload = app, small, upload

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = self.upload if scope["path"].endswith("/evidence") else self.small
        size, over, started = 0, False, False
        said = dict(scope["headers"]).get(b"content-length", b"0")

        async def refuse():
            count("requests_too_big")
            await send({"type": "http.response.start", "status": 413, "headers": [(b"content-type", b"application/json"), (b"connection", b"close")]})
            await send({"type": "http.response.body", "body": b'{"detail": "file too large"}'})

        if said.isdigit() and int(said) > limit:
            return await refuse()

        async def counted():
            nonlocal size, over
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit:
                over = True
                return {"type": "http.disconnect"}
            return message

        async def reply(message):
            nonlocal started
            if over and not started:
                return  # what the app makes of half a request; the answer below replaces it
            started = True
            await send(message)

        try:
            await self.app(scope, counted, reply)
        except Exception:
            if not over:
                raise
        if over and not started:
            await refuse()


# ---------- what a person can see ----------

def status() -> list[dict]:
    n = lambda k: COUNTS[k]  # noqa: E731
    cap = settings.ai_daily_calls
    return [
        {"name": "Personal details hidden from the AI provider", "on": settings.mask_personal_data, "count": n("details_hidden"),
         "about": "Emails, phone, bank, card and National Insurance numbers. Names, addresses, number plates and photos are sent."},
        {"name": "Files that give orders to an AI", "on": True, "count": n("files_with_orders"),
         "about": "The orders are ignored, and the file is flagged on the claim for a person."},
        {"name": "Chat answers withheld", "on": True, "count": n("answers_withheld"),
         "about": "No real quote behind it, an accusation, or a claim to have done what only a person can do."},
        {"name": "Requests over the limit per minute", "on": settings.rate_limit, "count": n("requests_slowed"),
         "about": f"Each person: {PER_MINUTE['question']} questions, {PER_MINUTE['investigation']} investigations and {PER_MINUTE['upload']} files a minute."},
        {"name": "AI calls today", "on": bool(cap), "count": _today[1] if _today[0] == time.strftime("%Y-%m-%d") else 0,
         "about": f"The app stops asking the AI after {cap} calls in a day." if cap else "No daily limit is set."},
        {"name": "Oversized requests refused", "on": True, "count": n("requests_too_big"), "about": "Files over 25 MB and other requests over 1 MB."},
    ]
