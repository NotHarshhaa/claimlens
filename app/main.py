"""HTTP API. Run with:  uvicorn app.main:app --reload"""
import json
import logging
import re
import secrets
import threading
import time
import uuid
from collections import Counter
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pathlib import Path

from . import agents, ai, chat, guardrails, investigator, knowledge, mailer, nba, ocr, problem_claims, public_demo, rag, reading, rules, sample, services, summary, worker, workqueue
from .config import settings
from .auth import USERS, _bearer, current_user, issue_token, require_role
from .db import get_session, init_db
from .events import InvalidPayload, load_events, to_dict, verify_chain
from .models import ActionExecution, Case, EvidenceVersion, FaultInjection, Job, MockDelivery
from .projection import current_facts, open_issues, photo_damage

logging.basicConfig(level=logging.INFO)

# Bumped when the API gains endpoints the dashboard needs, so a stale server can be told apart from a bug.
API_LEVEL = 6


@asynccontextmanager
async def lifespan(_app):
    settings.validate_security()
    settings.validate_email()
    init_db()
    agents.warm()
    stop = threading.Event()
    if settings.run_inline_worker and settings.database_url.startswith("sqlite"):
        worker.recover_unfinished()  # one process, just started: anything still "running" was cut off
    thread = worker.start_inline(stop) if settings.run_inline_worker else None
    yield
    stop.set()
    if thread:
        thread.join(timeout=5)


app = FastAPI(title="ClaimLens — Enterprise AI-Powered Insurance Claims Intelligence Platform", version="0.1.0", lifespan=lifespan, dependencies=[Depends(public_demo.guard)],
              **({"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.is_production or settings.public_demo else {}),
              description="Multimodal claims investigation. Coverage, liability, settlement and fraud "
                          "decisions are human-owned.")
app.add_middleware(guardrails.BodyLimit, **({"small": 64 * 1024, "upload": 64 * 1024} if settings.public_demo else {}))
METRICS: Counter = Counter()
CASE_ROLES = ("adjuster", "senior_adjuster", "siu")
READ_ROLES = CASE_ROLES + ("auditor",)


log = logging.getLogger("claimlens.api")


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; font-src 'self' data:; "
                               "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; "
                               "frame-ancestors 'none'"}
if settings.public_demo:  # Hugging Face shows a Space inside its own page
    del SECURITY_HEADERS["X-Frame-Options"]
    SECURITY_HEADERS["Content-Security-Policy"] = SECURITY_HEADERS["Content-Security-Policy"].replace("frame-ancestors 'none'", "frame-ancestors 'self' https://huggingface.co")


@app.exception_handler(InvalidPayload)
async def _invalid_payload(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.middleware("http")
async def _count(request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    started = time.perf_counter()
    resp = await call_next(request)
    dur_ms = round((time.perf_counter() - started) * 1000, 1)
    resp.headers["X-Request-ID"] = req_id
    for name, value in SECURITY_HEADERS.items():
        if name != "Content-Security-Policy" or request.url.path not in ("/docs", "/redoc"):  # those load a CDN
            resp.headers[name] = value
    METRICS[f'http_requests_total{{method="{request.method}",status="{resp.status_code}"}}'] += 1
    log.info(json.dumps({"request_id": req_id, "method": request.method, "path": request.url.path,
                         "status": resp.status_code, "duration_ms": dur_ms}))
    return resp


def demo_only() -> None:
    """Sample claims, broken partners and the manual worker are for demos. In production they do not exist."""
    if settings.is_production and not settings.public_demo:
        raise HTTPException(404, "not available in production")


# ---------- auth & ops ----------

class TokenIn(BaseModel):
    user_id: str


@app.post("/auth/token")
def token(body: TokenIn, cred=Depends(_bearer)):
    return {"access_token": issue_token(body.user_id, cred and cred.credentials), "token_type": "bearer", "user": USERS[body.user_id]}


@app.get("/health")
def health(s: Session = Depends(get_session)):
    s.execute(select(1))
    return {"ok": True, "api_level": API_LEVEL, "ai": "live" if settings.ai_mode in ("claude", "openai") else "offline",
            "email": mailer.mode(), **({"public_demo": True} if settings.public_demo else {})}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics(s: Session = Depends(get_session)):
    lines = [f"claimlens_{k} {v}" for k, v in METRICS.items()]
    for status, n in s.execute(select(Job.status, func.count()).group_by(Job.status)):
        lines.append(f'claimlens_jobs{{status="{status}"}} {n}')
    return "\n".join(lines) + "\n"


# ---------- cases & evidence ----------

class FnolIn(BaseModel):
    claim_number: str = Field(min_length=1, max_length=64)
    claim_type: str = Field(examples=["motor_collision"])
    policy_number: str = Field(min_length=1)
    loss_time: str = Field(examples=["2026-03-03T18:40:00"])
    loss_location: str
    loss_gps: list[float] | None = None
    description: str = ""
    sla_days: int = Field(14, ge=0, le=3650)

    # Every date check compares with the loss time, so a claim without a real one would look clean.
    @field_validator("loss_time")
    @classmethod
    def _real_time(cls, v: str) -> str:
        if not reading.is_date(v):
            raise ValueError("give the loss time as a date and time, for example 2026-03-03T18:40")
        if not re.search(r"\d[T ]\d\d:?\d\d", v):  # read as midnight, it would argue with every photo of the day
            raise ValueError("add the time of the loss, for example 2026-03-03T18:40")
        return v

    @field_validator("claim_type")
    @classmethod
    def _known_type(cls, v: str) -> str:
        if v not in rules.REQUIRED_KINDS:
            raise ValueError(f"choose one of {', '.join(rules.REQUIRED_KINDS)}")
        return v

    @field_validator("loss_gps")
    @classmethod
    def _on_the_map(cls, v: list[float] | None) -> list[float] | None:
        if v is not None and not reading.is_gps(v):
            raise ValueError("give a latitude and a longitude, for example [51.5, -0.12]")
        return v


@app.post("/cases", status_code=201)
def create_case(body: FnolIn, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    return {"case_id": services.create_case(s, body.model_dump(), user)}


@app.get("/cases")
def list_cases(user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    own = public_demo.own_cases(s, user)
    return [{"case_id": c.id, "claim_number": c.claim_number} for c in s.execute(select(Case)).scalars() if own is None or c.id in own]


@app.get("/queue")
def work_queue(scope: str = Query("mine", pattern="^(mine|unassigned|all)$"), find: str = Query("", max_length=64),
               limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """Claims in the order to work on them, with what to do on each and why."""
    return workqueue.build(s, user, scope, find, limit, offset, only=public_demo.own_cases(s, user))


@app.get("/owners")
def list_owners(user=Depends(require_role(*READ_ROLES))):
    """People a case can be given to."""
    return workqueue.owners()


class AssignIn(BaseModel):
    owner: str | None


@app.post("/cases/{case_id}/assign")
def assign(case_id: str, body: AssignIn, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    """Take a case, pass it on, or put it back on the shared list (`owner: null`)."""
    return services.assign_case(s, case_id, body.owner, user)


@app.get("/cases/{case_id}")
def get_case(case_id: str, as_of: str | None = None, user=Depends(require_role(*READ_ROLES)),
             s: Session = Depends(get_session)):
    """Whole case view. `as_of` (ISO time) shows exactly what the system knew then."""
    st = services.state(s, case_id, as_of)
    for e in st["evidence"].values():
        if e.get("read_problems"):  # what a person can fill in
            e["missing"] = reading.missing(e["kind"], [f for f in current_facts(st) if f["evidence_id"] == e["evidence_id"]])
    unknown = [i for i in open_issues(st) if i["type"].startswith(("gap", "contradiction"))]
    st.pop("summaries")  # long, and served by /summary
    return {**st, "what_we_dont_know": {"open_gaps": sum(i["type"].startswith("gap") for i in unknown),
                                        "open_contradictions": sum(i["type"].startswith("contradiction") for i in unknown)}}


@app.post("/cases/{case_id}/evidence", status_code=201, dependencies=[Depends(guardrails.limited("upload"))])
async def upload_evidence(case_id: str, kind: str = Form(...), file: UploadFile = File(...),
                          source_system: str = Form("upload"), source_ref: str | None = Form(None),
                          supersedes: str | None = Form(None),
                          user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(413, "file too large")
    return services.ingest_evidence(s, case_id, kind, file.filename or "upload", data, user,
                                    source_system, source_ref, supersedes)


@app.post("/cases/{case_id}/evidence/{evidence_id}/retry", status_code=202)
def retry_reading(case_id: str, evidence_id: str, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    """Read a file again after the reader was unavailable."""
    return services.retry_reading(s, case_id, evidence_id, user)


class ConfirmIn(BaseModel):
    values: dict[str, str | None] = {}
    note: str | None = Field(None, max_length=1000)


@app.post("/cases/{case_id}/evidence/{evidence_id}/confirm", status_code=201)
def confirm_reading(case_id: str, evidence_id: str, body: ConfirmIn, user=Depends(require_role(*CASE_ROLES)),
                    s: Session = Depends(get_session)):
    """A person checked a file the app could not read, or not for certain. `values` holds only what they corrected or added."""
    return services.confirm_reading(s, case_id, evidence_id, body.values, body.note, user)


@app.get("/cases/{case_id}/timeline")
def get_timeline(case_id: str, as_of: str | None = None, user=Depends(require_role(*READ_ROLES)),
                 s: Session = Depends(get_session)):
    return services.timeline(services.state(s, case_id, as_of))


@app.get("/cases/{case_id}/issues")
def get_issues(case_id: str, status: str = "open", user=Depends(require_role(*READ_ROLES)),
               s: Session = Depends(get_session)):
    st = services.state(s, case_id)
    return [i for i in st["issues"].values() if status == "all" or i["status"] == status]


@app.get("/cases/{case_id}/next-actions")
def next_actions(case_id: str, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    return nba.rank(case_id, services.state(s, case_id))


@app.get("/cases/{case_id}/hypotheses")
def get_hypotheses(case_id: str, as_of: str | None = None, user=Depends(require_role(*READ_ROLES)),
                   s: Session = Depends(get_session)):
    """Competing explanations, each with the evidence for and against it. Labels, not probabilities."""
    return services.hypotheses_view(services.state(s, case_id, as_of))


@app.get("/cases/{case_id}/policy-clauses")
def policy_clauses(case_id: str, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """Policy clauses the agents retrieved for this case's findings, each with its file, page and clause."""
    ag = services.state(s, case_id)["agents"]
    return {"policy_clauses": ag.get("policy_clauses", []), "as_of_seq": ag.get("seq")}


@app.get("/cases/{case_id}/agent-run")
def agent_run(case_id: str, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """What each agent concluded on its latest run, in order."""
    ag = services.state(s, case_id)["agents"]
    return {"trace": ag.get("trace", []), "next_action": ag.get("next_action"), "as_of_seq": ag.get("seq"),
            "ran_at": ag.get("recorded_at")}


@app.get("/cases/{case_id}/index")
def index_status(case_id: str, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """What has been chunked and embedded for this case: per file, how many chunks are stored."""
    st = services.state(s, case_id)
    counts = rag.index_counts(case_id)
    files = [{"evidence_id": e["evidence_id"], "filename": e["filename"], "kind": e["kind"], "status": e["status"],
              "chunks": counts.get(e["evidence_id"], 0),
              "expected": e["status"] != "duplicate"} for e in st["evidence"].values()]  # duplicates are never extracted
    return {**rag.describe(), "files": files, "total_chunks": sum(counts.values())}


@app.get("/cases/{case_id}/index/{evidence_id}")
def index_chunks(case_id: str, evidence_id: str, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """The stored chunks of one file, with a preview of each vector."""
    if evidence_id not in services.state(s, case_id)["evidence"]:
        raise HTTPException(404, "unknown evidence")
    return rag.chunks_of(evidence_id)


@app.post("/cases/{case_id}/reindex")
def reindex(case_id: str, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    """Rebuild this case's index from its stored files. Unlike background indexing, errors are returned."""
    st = services.state(s, case_id)
    results = []
    for e in st["evidence"].values():
        ev = s.get(EvidenceVersion, e["evidence_id"])
        facts = [f for f in st["facts"] if f["evidence_id"] == ev.id]
        try:
            seen = photo_damage(st).get(ev.id, {}).get("damage")
            results.append({"filename": ev.filename, "chunks": worker.index_one(ev, facts, seen), "error": None})
        except Exception as ex:  # report, do not hide
            results.append({"filename": ev.filename, "chunks": 0, "error": f"{type(ex).__name__}: {ex}"[:300]})
    return {"files": results, "errors": sum(r["error"] is not None for r in results)}


class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    scope: str = Field("case", pattern="^(case|policy|history|knowledge)$")


@app.post("/cases/{case_id}/search")
def search(case_id: str, body: SearchIn, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """Find passages in this case's current documents (or its policy wording, similar past claims, or the shared knowledge base).
    Every hit names its source file and location. Retrieval only finds text; it concludes nothing."""
    st = services.state(s, case_id)
    home = rules.is_property(st["case"])
    if body.scope == "history":
        return {"scope": "history", "hits": rag.search_history(body.query, home=home)}
    if body.scope == "knowledge":
        return {"scope": "knowledge", "hits": knowledge.search(body.query, k=5, home=home)}
    active = {e["evidence_id"] for e in st["evidence"].values() if e["status"] == "active"}
    kinds = ["policy_wording", "policy"] if body.scope == "policy" else None
    return {"scope": body.scope, "hits": rag.search_case(case_id, body.query, active, kinds)}


@app.post("/cases/{case_id}/chat", dependencies=[Depends(guardrails.limited("question"))])
def ask_case(case_id: str, body: chat.ChatIn, as_of: str | None = None, user=Depends(require_role(*READ_ROLES)),
             s: Session = Depends(get_session)):
    """Ask a question about this case. The answer comes from retrieved sources, each quote checked. Read-only."""
    return chat.ask(s, case_id, body, user, as_of)


class InvestigateIn(BaseModel):
    goal: str = Field(investigator.DEFAULT_GOAL, min_length=5, max_length=300)
    team: bool | None = Field(None, description="true: a lead and specialists. false: one agent. Left out: the AGENT_TEAM setting")


@app.post("/cases/{case_id}/investigation", status_code=202, dependencies=[Depends(guardrails.limited("investigation"))])
def investigate(case_id: str, body: InvestigateIn, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    """Start the AI investigator. It plans its own steps with read-only tools; watch them with the GET below."""
    return investigator.start(s, case_id, body.goal, user, body.team)


@app.get("/cases/{case_id}/investigation")
def investigation(case_id: str, as_of: str | None = None, user=Depends(require_role(*READ_ROLES)),
                  s: Session = Depends(get_session)):
    """The latest investigation: every step so far, the reviewer's verdicts and the findings that survived."""
    return investigator.view(services.state(s, case_id, as_of), live=as_of is None)


@app.get("/cases/{case_id}/similar-claims")
def similar_claims(case_id: str, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """Past synthetic claims worded like this one. Context for the handler, never a precedent or a decision."""
    return agents.similar_claims(services.state(s, case_id))


class HypothesisReviewIn(BaseModel):
    status: str = Field(pattern="^(favoured|set_aside|open)$")
    reason: str = Field(min_length=3)


@app.post("/cases/{case_id}/hypotheses/{hid}/review", status_code=201)
def review_hypothesis(case_id: str, hid: str, body: HypothesisReviewIn, user=Depends(require_role(*CASE_ROLES)),
                      s: Session = Depends(get_session)):
    """A working note on a hypothesis. Recorded as the adjuster's input; it decides nothing."""
    from .events import append_event

    st = services.state(s, case_id)
    if hid not in st["hypotheses"]:
        raise HTTPException(404, "unknown hypothesis")
    append_event(s, case_id, "hypothesis.reviewed", "USER_INPUT", {"id": hid, **body.model_dump()}, actor=user["id"])
    return {"ok": True}


# ---------- actions, approvals, decisions ----------

class MessageIn(BaseModel):
    """An email a person checked, or a note that they asked another way (channel "other")."""
    channel: str = Field("email", pattern="^(email|other)$")
    to: str | None = Field(None, max_length=254)
    subject: str | None = None
    body: str | None = None
    note: str | None = None


class ActionIn(BaseModel):
    action_type: str
    params: dict = {}
    message: MessageIn | None = None


class SendIn(BaseModel):
    message: MessageIn | None = None


class DraftIn(BaseModel):
    action_type: str
    params: dict = {}


class ContactIn(BaseModel):
    party: str = Field(min_length=1, max_length=60)
    email: str | None = None


def _plain_message(body) -> dict | None:
    return body.message.model_dump() if body and body.message else None


@app.post("/cases/{case_id}/draft")
def draft(case_id: str, body: DraftIn, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    """The email an action would send. Nothing is sent or stored."""
    return services.draft(s, case_id, body.action_type, body.params, user)


@app.get("/actions/{action_id}/draft")
def draft_again(action_id: str, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    """The email to send again after a failure, or the reminder for a request nobody answered. Nothing is sent."""
    return services.draft_again(s, action_id, user)


@app.post("/cases/{case_id}/contacts")
def save_contact(case_id: str, body: ContactIn, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    return services.save_contact(s, case_id, body.party, body.email, user)


@app.post("/cases/{case_id}/actions", status_code=201)
def propose(case_id: str, body: ActionIn, user=Depends(current_user), s: Session = Depends(get_session)):
    if user["role"] == "auditor":
        raise HTTPException(403, "auditors are read-only")
    return services.propose_action(s, case_id, body.action_type, body.params, user, _plain_message(body))


class ApprovalIn(BaseModel):
    reason: str | None = None


@app.post("/actions/{action_id}/approve")
def approve(action_id: str, body: ApprovalIn, user=Depends(current_user), s: Session = Depends(get_session)):
    return services.approve_action(s, action_id, user, True, body.reason)


@app.post("/actions/{action_id}/reject")
def reject(action_id: str, body: ApprovalIn, user=Depends(current_user), s: Session = Depends(get_session)):
    return services.approve_action(s, action_id, user, False, body.reason)


@app.post("/actions/{action_id}/resume")
def resume(action_id: str, body: SendIn | None = None, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    return services.resume_action(s, action_id, user, _plain_message(body))


@app.post("/actions/{action_id}/remind", status_code=201)
def remind(action_id: str, body: SendIn | None = None, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    """Send a reminder for an evidence request that was not answered."""
    return services.remind(s, action_id, user, _plain_message(body))


class DecisionIn(BaseModel):
    kind: str = Field(examples=["liability"])
    outcome: str = Field(examples=["accept_50_50"])
    rationale: str
    amount: float | None = None
    evidence_ids: list[str] = []


@app.post("/cases/{case_id}/decisions", status_code=201)
def decide(case_id: str, body: DecisionIn, user=Depends(current_user), s: Session = Depends(get_session)):
    return services.record_decision(s, case_id, body.model_dump(), user)


class NoteIn(BaseModel):
    text: str
    field: str | None = None
    value: str | None = None


@app.post("/cases/{case_id}/notes", status_code=201)
def add_note(case_id: str, body: NoteIn, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    from .events import append_event

    services.state(s, case_id)
    append_event(s, case_id, "note.added", "USER_INPUT", body.model_dump(), actor=user["id"])
    return {"ok": True}


# ---------- case summary ----------

class SignIn(BaseModel):
    signature: str
    overview: str = Field(max_length=summary.MAX_TEXT)
    assessment: str = Field(max_length=summary.MAX_TEXT)
    left_out: list[str] = []


@app.get("/cases/{case_id}/summary")
def get_summary(case_id: str, as_of: str | None = None, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """The summary drafted from the record as it stands, and the last one a person signed."""
    return summary.view(services.state(s, case_id, as_of))


@app.post("/cases/{case_id}/summary", status_code=201)
def sign_summary(case_id: str, body: SignIn, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    return services.sign_summary(s, case_id, body.model_dump(), user)


@app.get("/cases/{case_id}/summary.pdf")
def summary_pdf(case_id: str, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    v = summary.view(services.state(s, case_id))
    return Response(summary.pdf(v), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{summary.filename(v)}"'})


# ---------- audit ----------

@app.get("/cases/{case_id}/audit")
def audit(case_id: str, as_of: str | None = None, epistemic_type: str | None = None,
          user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    services.state(s, case_id)
    evs = [to_dict(e) for e in load_events(s, case_id, as_of)]
    return [e for e in evs if not epistemic_type or e["epistemic_type"] == epistemic_type]


@app.get("/cases/{case_id}/audit/verify")
def audit_verify(case_id: str, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    return verify_chain(s, case_id)


# ---------- demo controls ----------

class FaultIn(BaseModel):
    system: str = Field(examples=["comms_hub"])
    failures: int = 3
    mode: str = Field("error", examples=["error", "lost_response"])


@app.post("/admin/faults", dependencies=[Depends(demo_only)])
def inject_fault(body: FaultIn, user=Depends(require_role("senior_adjuster")), s: Session = Depends(get_session)):
    f = s.get(FaultInjection, body.system) or FaultInjection(system=body.system)
    f.remaining_failures, f.mode = body.failures, body.mode
    s.merge(f)
    return {"ok": True}


@app.post("/admin/run-worker", dependencies=[Depends(demo_only)])
def run_worker(user=Depends(require_role(*CASE_ROLES))):
    """Process queued jobs inline. Handy for demos without the worker container."""
    return {"jobs_processed": worker.run_until_idle()}


@app.get("/admin/guardrails")
def guardrail_status(_user=Depends(require_role(*READ_ROLES))):
    """What protects the AI features, and how often each part has stepped in since this server started."""
    return guardrails.status()


@app.get("/admin/deliveries")
def deliveries(user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """What the mock external systems received, and the gateway ledger: proves no duplicate actions."""
    own = public_demo.own_cases(s, user)
    ledger = [x for x in s.execute(select(ActionExecution)).scalars() if own is None or x.case_id in own]
    keys = {x.idempotency_key for x in ledger}
    return {
        "deliveries": [{"system": d.system, "idempotency_key": d.idempotency_key, "ref": d.body.get("ref")}
                       for d in s.execute(select(MockDelivery)).scalars() if own is None or d.idempotency_key in keys],
        "ledger": [{"action_id": l.action_id, "status": l.status, "attempts": l.attempts, "ref": l.external_ref}
                   for l in ledger],
    }


@app.get("/evidence/{evidence_id}/file")
def evidence_file(evidence_id: str, preview: bool = False, user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    ev = s.get(EvidenceVersion, evidence_id)
    if ev is None:
        raise HTTPException(404, "evidence not found")
    if preview and Path(ev.path).suffix.lower() in ocr.SUFFIXES - {".jpg", ".jpeg", ".png", ".webp"}:
        return Response(ocr.as_jpeg(ev.path), media_type="image/jpeg")  # browsers cannot show iPhone photos
    return FileResponse(ev.path, filename=ev.filename)


@app.get("/approvals")
def approvals_inbox(user=Depends(require_role(*READ_ROLES)), s: Session = Depends(get_session)):
    """Actions waiting for approval across all cases."""
    out, own = [], public_demo.own_cases(s, user)
    waiting = {c for c, q in workqueue.summaries(s).items() if any(t["kind"] in ("approval", "broken") for t in q["todos"])}
    for c in s.execute(select(Case).order_by(Case.created_at)).scalars():
        if c.id not in waiting or (own is not None and c.id not in own):
            continue
        for a in services.state(s, c.id)["actions"].values():
            if a["status"] == "pending_approval":
                out.append({**a, "case_id": c.id, "claim_number": c.claim_number})
    return out


@app.get("/admin/problem-claims")
def list_problem_claims(user=Depends(require_role(*READ_ROLES))):
    """Ready-made claims with known problems. Load one with POST /admin/load-sample?name=..."""
    return [{"name": k, "title": c["title"], "summary": c["summary"], "claim_number": c["fnol"]["claim_number"],
             "line": "property" if k in problem_claims.property_claims.CLAIMS else "motor"}
            for k, c in problem_claims.CLAIMS.items()]


@app.post("/admin/load-sample", status_code=201, dependencies=[Depends(demo_only)])
def load_sample(name: str | None = None, user=Depends(require_role(*CASE_ROLES)), s: Session = Depends(get_session)):
    """Create the synthetic hero case CLM-2026-0142, or the problem claim called `name`, and process its evidence."""
    import json as _json

    if name is None:
        folder = sample.generate(Path(settings.files_dir) / "_sample")
        fnol, uploads = _json.loads((folder / "fnol.json").read_text()), sample.UPLOADS
    elif name in problem_claims.CLAIMS:
        folder = Path(settings.files_dir) / "_sample" / name
        fnol, uploads = problem_claims.build(name, folder)
    else:
        raise HTTPException(400, f"choose one of {sorted(problem_claims.CLAIMS)}")
    number, n = fnol["claim_number"], 1
    while s.execute(select(Case.id).where(Case.claim_number == fnol["claim_number"])).first():
        n += 1
        fnol["claim_number"] = f"{number}-{secrets.token_hex(2) if settings.public_demo else n}"  # a count would tell how many visitors there are
    case_id = services.create_case(s, fnol, user)
    for kind, name in uploads:
        if kind == "photo_damage_tags" and ai.can_see():
            continue  # the vision model looks at the photos itself, so no typed-in damage list is needed
        services.ingest_evidence(s, case_id, kind, name, (folder / name).read_bytes(), user, "portal", name)
    s.commit()
    worker.run_until_idle()
    return {"case_id": case_id}


class SampleIn(BaseModel):
    name: str = Field(examples=["dashcam_meta.json", "estimate_v2.json"])


@app.post("/cases/{case_id}/sample-evidence", status_code=201, dependencies=[Depends(demo_only)])
def late_sample(case_id: str, body: SampleIn, user=Depends(require_role(*CASE_ROLES)),
                s: Session = Depends(get_session)):
    """Demo helper: deliver one of the late sample documents (dashcam metadata, revised estimate)."""
    late = dict((name, kind) for kind, name in sample.LATE)
    if body.name not in late:
        raise HTTPException(400, f"choose one of {sorted(late)}")
    folder = sample.generate(Path(settings.files_dir) / "_sample")
    kind = late[body.name]
    st = services.state(s, case_id)
    supersedes = next((e["evidence_id"] for e in st["evidence"].values()
                       if e["kind"] == kind and e["status"] == "active"), None) if kind == "estimate" else None
    out = services.ingest_evidence(s, case_id, kind, body.name, (folder / body.name).read_bytes(), user,
                                   "repair_network" if kind == "estimate" else "portal", body.name, supersedes)
    s.commit()
    worker.run_until_idle()
    return out


# Serve the built web UI (web/dist) at /, with client-side routing fallback.
WEB_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
if WEB_DIST.exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB_DIST / "index.html")
