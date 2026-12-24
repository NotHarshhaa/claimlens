"""Public demo mode (PUBLIC_DEMO=1): for putting the app on the internet, where anyone can sign in as any demo user.

Each visitor gets a private space. The sign-in token carries a random visitor id, a claim belongs to the visitor who loaded it, and
anyone else is told that it does not exist. Visitors load the made-up claims; they cannot upload files or open claims of their own.

It is closed by default: an endpoint that is not listed in ALLOWED is off, so a new one stays off until somebody decides about it.
"""
import threading
import time
from collections import Counter, deque

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, select

from .auth import _bearer, current_user
from .config import settings
from .db import session_scope
from .models import ActionIndex, Case, CaseVisitor, EvidenceVersion

OPEN = {"GET /", "GET /health", "POST /auth/token"}  # no sign-in needed
ALLOWED = OPEN | {
    "GET /cases", "GET /queue", "GET /owners", "GET /approvals", "GET /admin/deliveries", "GET /admin/guardrails", "GET /admin/problem-claims",
    "POST /admin/load-sample", "POST /admin/run-worker", "GET /evidence/{evidence_id}/file",
    "GET /cases/{case_id}", "POST /cases/{case_id}/assign", "GET /cases/{case_id}/timeline", "GET /cases/{case_id}/issues",
    "GET /cases/{case_id}/next-actions", "GET /cases/{case_id}/hypotheses", "GET /cases/{case_id}/policy-clauses", "GET /cases/{case_id}/agent-run",
    "GET /cases/{case_id}/index", "GET /cases/{case_id}/index/{evidence_id}", "POST /cases/{case_id}/reindex", "POST /cases/{case_id}/search",
    "POST /cases/{case_id}/chat", "POST /cases/{case_id}/investigation", "GET /cases/{case_id}/investigation", "GET /cases/{case_id}/similar-claims",
    "POST /cases/{case_id}/hypotheses/{hid}/review", "POST /cases/{case_id}/draft", "POST /cases/{case_id}/contacts", "POST /cases/{case_id}/actions",
    "POST /cases/{case_id}/decisions", "POST /cases/{case_id}/notes", "GET /cases/{case_id}/summary", "POST /cases/{case_id}/summary",
    "GET /cases/{case_id}/summary.pdf", "GET /cases/{case_id}/audit", "GET /cases/{case_id}/audit/verify", "POST /cases/{case_id}/sample-evidence",
    "POST /cases/{case_id}/evidence/{evidence_id}/retry", "POST /cases/{case_id}/evidence/{evidence_id}/confirm",
    "GET /actions/{action_id}/draft", "POST /actions/{action_id}/approve", "POST /actions/{action_id}/reject", "POST /actions/{action_id}/resume",
    "POST /actions/{action_id}/remind",
}
# How often one visitor may do the things that cost AI calls or space, until the demo starts afresh.
TOTAL = {"POST /cases/{case_id}/chat": (15, "questions"), "POST /cases/{case_id}/investigation": (3, "AI investigations"),
         "POST /admin/load-sample": (10, "claims")}
CHANGES_PER_MINUTE = 60  # anything that is not a read
ALL_PER_MINUTE = 600     # the same for all visitors together: signing in again makes a new visitor, so the limit above is not enough
MAX_CLAIMS = 500         # of all visitors together

_LOCK = threading.Lock()
_used: Counter = Counter()
_recent: deque = deque()  # (time, visitor) of the last minute's changes: never more than ALL_PER_MINUTE


def guard(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> None:
    """Runs before every endpoint. Does nothing unless PUBLIC_DEMO is on."""
    if not settings.public_demo:
        return
    what = f"{request.method} {request.scope['route'].path}"
    if what not in ALLOWED:
        raise HTTPException(403, "This is turned off in the public demo. Run ClaimLens on your own computer to use it.")
    if what in OPEN:
        return
    visitor = current_user(cred)["visitor"]
    with session_scope() as s:
        for case_id in _cases_named(s, request.path_params):
            if case_id is None or (row := s.get(CaseVisitor, case_id)) is None or row.visitor != visitor:
                raise HTTPException(404, "not found")  # the same answer whether it is somebody else's or does not exist
        full = what == "POST /admin/load-sample" and s.scalar(select(func.count()).select_from(Case)) >= MAX_CLAIMS
    if full:
        raise HTTPException(503, "The demo is full. It starts afresh every day, so please try again later.")
    if request.method != "GET":
        _limit(visitor, what)


def _cases_named(s, params: dict):
    """The claim behind each id in the address. None for an id that names nothing."""
    if "case_id" in params:
        yield params["case_id"]
    if "action_id" in params:
        row = s.get(ActionIndex, params["action_id"])
        yield row and row.case_id
    if "evidence_id" in params:
        row = s.get(EvidenceVersion, params["evidence_id"])
        yield row and row.case_id


def _limit(visitor: str, what: str) -> None:
    now = time.monotonic()
    with _LOCK:
        while _recent and now - _recent[0][0] > 60:
            _recent.popleft()
        if len(_recent) >= ALL_PER_MINUTE:
            raise HTTPException(429, "The demo is very busy. Wait a minute and try again.", headers={"Retry-After": "60"})
        if sum(v == visitor for _, v in _recent) >= CHANGES_PER_MINUTE:
            raise HTTPException(429, "That is a lot at once. Wait a minute and try again.", headers={"Retry-After": "60"})
        _recent.append((now, visitor))
        if what in TOTAL:
            most, name = TOTAL[what]
            if _used[(visitor, what)] >= most:
                raise HTTPException(429, f"You have used all {most} {name} of this public demo. Run ClaimLens on your own computer for more.")
            _used[(visitor, what)] += 1


def own_cases(s, user: dict) -> set[str] | None:
    """The claims this person may see in a list, or None for all of them."""
    if not settings.public_demo:
        return None
    return set(s.execute(select(CaseVisitor.case_id).where(CaseVisitor.visitor == user["visitor"])).scalars())
