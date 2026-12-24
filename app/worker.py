"""Background worker: extraction, re-evaluation and action execution, with retries and backoff.

Jobs live in PostgreSQL. A worker takes a job on a lease (JOB_LEASE_S). If it crashes, the lease runs out and the job
is taken again, and the action gateway's idempotency keys stop a repeat from acting twice.
Run with:  python -m app.worker
"""
import hashlib
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from . import agents, ai, extractors, guardrails, hypotheses, mailer, mocks, policy, rag, reading, rules
from .config import settings
from .db import SessionLocal, init_db, session_scope
from .events import append_event
from .models import ActionExecution, EvidenceVersion, Job
from .services import enqueue, state

log = logging.getLogger("claimlens.worker")
ACTOR = "svc:worker"


def idempotency_key(case_id: str, action_type: str, params: dict, action_id: str) -> str:
    raw = json.dumps([case_id, action_type, params, action_id], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


# ---------- handlers ----------

def index_one(ev, facts: list[dict], seen: list[dict] | None = None) -> int:
    """Chunk, embed and store one file. Photos and videos contribute what was read from them and what the AI saw."""
    text = extractors.document_text(ev.kind, ev.path)
    if not text:
        text = "\n".join([f"{f['field']}: {f['value']}" for f in facts if f["field"] != "phash"]
                         + [f"Visible damage: {d['part'].replace('_', ' ')}: {d['note']}" for d in seen or []])
    return rag.index_evidence(ev.case_id, ev.id, ev.kind, ev.filename, text)


NOT_SEEN = "The AI could not look at this photo after several tries"


def _problems(s, ev) -> list[str]:
    return state(s, ev.case_id)["evidence"][ev.id].get("read_problems") or []


def record_reading(s, ev, problems: list[str], unreadable: bool, can_retry: bool = False) -> None:
    """Note on the case how well a file was read. Files with no problems, now or before, add no event."""
    if problems or _problems(s, ev):
        append_event(s, ev.case_id, "evidence.checked", "AUTOMATED_ACTION",
                     {"evidence_id": ev.id, "read_problems": problems, "unreadable": unreadable, "can_retry": can_retry},
                     actor=ACTOR)


def _read(s, ev, use_ai: bool = True) -> tuple[list[dict], dict, list[str], bool]:
    """Facts, where they came from, what went wrong in plain words, and whether nothing useful was read."""
    try:
        text = extractors.words(ev.kind, ev.path)
        facts, prov = extractors.extract(s, ev.kind, ev.path, ev.sha256, use_ai)
    except (OSError, ai.Unavailable):
        raise  # the disk or the AI may be back in a moment: retry
    except Exception:
        if ev.kind in extractors.TEXT_KINDS:
            raise  # read by a model, which may only be busy: retry
        log.exception("could not read %s", ev.id)  # a parser fails the same way every time, so do not retry
        return [], {}, ["Its contents are not laid out in a way the app can read"], True
    good, problems, unreadable = reading.check(ev.kind, facts, text, prov.pop("unsure", None))
    return good, prov, problems, unreadable


def look_for_orders(s, ev) -> None:
    """Flag a file that gives orders to an AI. They are never followed, but a person should know that somebody tried."""
    try:
        found = guardrails.orders_to_ai(extractors.document_text(ev.kind, ev.path))
    except Exception:  # an unreadable file is already reported as one
        log.exception("could not scan %s", ev.id)
        return
    if found and found != state(s, ev.case_id)["evidence"][ev.id].get("orders_to_ai"):
        guardrails.count("files_with_orders")
        append_event(s, ev.case_id, "evidence.flagged", "AUTOMATED_ACTION", {"evidence_id": ev.id, "orders_to_ai": found}, actor="svc:guardrails")


def handle_extract(s, job: Job) -> None:
    ev = s.get(EvidenceVersion, job.payload["evidence_id"])
    skipped = False
    try:
        facts, prov, problems, unreadable = _read(s, ev)
    except ai.Unavailable:
        if job.attempts < MAX_ATTEMPTS:
            raise
        # Out of tries: keep what was found without the AI, and let a person ask for it again later.
        facts, prov, problems, unreadable = _read(s, ev, use_ai=False)
        problems, skipped = [*problems, "The AI was not available to help read it"], True
    record_reading(s, ev, problems, unreadable, can_retry=skipped)
    look_for_orders(s, ev)
    for f in facts:
        by_ai = "derivation" in f  # found by the AI in a document, not by a fixed label
        append_event(s, ev.case_id, "fact.recorded", "AI_INFERENCE" if by_ai else "RECORDED_FACT",
                     {"evidence_id": ev.id, "field": f["field"], "value": f["value"],
                      "locator": f.get("locator"), "quote": f.get("quote"), "derivation": f.get("derivation", prov),
                      **({"unconfirmed": True} if f.get("unconfirmed") else {})}, actor=ACTOR)
    try:
        index_one(ev, facts)
    except Exception:  # search is an aid: a failed index never blocks extraction (Reindex on the case shows the error)
        log.exception("indexing failed for %s", ev.id)
    if ev.kind == "photo":
        if ai.can_see():
            enqueue(s, "vision", ev.case_id, {"evidence_id": ev.id}, dedupe_key=f"vision:{ev.id}")
        mine = next((f["value"] for f in facts if f["field"] == "phash"), None)
        st = state(s, ev.case_id)
        for other in st["facts"]:
            if other["field"] == "phash" and other["evidence_id"] != ev.id and other["status"] == "current" and mine:
                d = extractors.hamming(mine, other["value"])
                if d <= 5:
                    append_event(s, ev.case_id, "inference.recorded", "AI_INFERENCE",
                                 {"evidence_id": ev.id, "field": "near_duplicate_of", "value": other["evidence_id"],
                                  "distance": d, "derivation": {"kind": "rule", "id": "ahash<=5"}}, actor=ACTOR)
    enqueue(s, "evaluate", ev.case_id, {"trigger": ev.id})


def handle_vision(s, job: Job) -> None:
    """A vision model looks at the photo itself. Its reading is an inference, never a recorded fact."""
    ev = s.get(EvidenceVersion, job.payload["evidence_id"])
    seen, prov = ai.read_photo(ev.path, ev.sha256, home=rules.is_property(state(s, ev.case_id)["case"]))  # before any write, so no transaction waits for the model
    append_event(s, ev.case_id, "inference.recorded", "AI_INFERENCE",
                 {"evidence_id": ev.id, "field": "visible_damage", "value": [d["part"] for d in seen["damage"]],
                  "view": seen["view"], "damage": seen["damage"], "derivation": prov}, actor="svc:vision")
    before = _problems(s, ev)
    if NOT_SEEN in before:  # an earlier failure to look at it is over; any other problem still stands
        record_reading(s, ev, [p for p in before if p != NOT_SEEN], False)
    try:
        index_one(ev, [f for f in state(s, ev.case_id)["facts"] if f["evidence_id"] == ev.id], seen["damage"])
    except Exception:
        log.exception("indexing failed for %s", ev.id)
    enqueue(s, "evaluate", ev.case_id, {"trigger": ev.id})


def handle_evaluate(s, job: Job) -> None:
    """Targeted re-evaluation: raise new issues, resolve ones that no longer hold, flag affected decisions."""
    case_id = job.case_id
    st = state(s, case_id)
    run = agents.investigate(case_id, st, str(job.id))
    found = run["issues"]
    for key, issue in found.items():
        old = st["issues"].get(key, {})
        if old.get("status") != "open" or any(old.get(k) != issue[k] for k in ("title", "evidence", "remedy")) \
                or old.get("detail", {}).get("unconfirmed") != issue["detail"].get("unconfirmed"):
            append_event(s, case_id, "issue.raised", "AI_INFERENCE",
                         {**issue, "derivation": {"kind": "rule", "id": key.split(":")[0], "version": "1"}},
                         actor=ACTOR)
    # While a check is broken, an issue it raised earlier is unknown, not gone. Only findings that stand on their own close.
    broken = any(k.startswith("check-failed:") for k in found)
    for key, issue in st["issues"].items():
        if issue["status"] == "open" and key not in found and (
                not broken or key.startswith(("check-failed:", "unread:", "confirm:", "gap:"))):
            append_event(s, case_id, "issue.resolved", "AI_INFERENCE",
                         {"key": key, "reason": f"no longer holds after {job.payload.get('trigger', 're-check')}"},
                         actor=ACTOR)
    for hid, h in run["hypotheses"].items():
        diff = hypotheses.changes(st["hypotheses"].get(hid), h)
        if diff:
            append_event(s, case_id, "hypothesis.updated", "AI_INFERENCE",
                         {**h, **diff, "trigger": job.payload.get("trigger", "re-check"),
                          "derivation": {"kind": "rule", "id": "hypotheses", "version": "1"}}, actor=ACTOR)
    if st["checks_failed"]:
        append_event(s, case_id, "case.checks_recovered", "AUTOMATED_ACTION", {}, actor=ACTOR)
    tries = job.payload.get("search_retry", 0)
    if "check-failed:policy_search" in found and tries < 5:  # search is often only down for a moment
        enqueue(s, "evaluate", case_id, {**job.payload, "search_retry": tries + 1},
                delay_s=int(settings.retry_backoff_s * 2 ** (tries + 1)))
    sig = sorted(f"{c['topic']}:{c['evidence_id']}:{c['clause']}" for c in run["clauses"])
    if sig != st["agents"].get("signature") or not st["agents"]:
        append_event(s, case_id, "agents.ran", "AI_INFERENCE",
                     {"policy_clauses": run["clauses"], "trace": run["trace"], "next_action": run.get("next_action"),
                      "signature": sig, "trigger": job.payload.get("trigger", "re-check"),
                      "derivation": {"kind": "agents", "id": "langgraph", "version": "1"}}, actor=ACTOR)
    flagged = {(r["decision_id"], r["evidence_id"]) for r in st["review_required"]}
    for d in st["decisions"]:
        for e in d.get("evidence_ids", []):
            evd = st["evidence"].get(e, {})
            if evd.get("status") != "active" and (d["decision_id"], e) not in flagged:
                append_event(s, case_id, "decision.review_required", "AUTOMATED_ACTION",
                             {"decision_id": d["decision_id"], "evidence_id": e, "evidence_status": evd.get("status"),
                              "replaced_by": evd.get("superseded_by"),
                              "note": "Decision left unchanged; owner asked to review."}, actor=ACTOR)


def handle_execute_action(s, job: Job) -> None:
    case_id = job.case_id
    st = state(s, case_id)
    a = st["actions"][job.payload["action_id"]]
    if a["status"] == "executed":
        return
    if a["action_type"] == "payment.release":
        # Everything already paid counts, so one settlement cannot be spent twice in smaller payments.
        settled = max((float(d.get("amount") or 0) for d in st["decisions"]
                       if d["kind"] == "settlement" and d["outcome"] == "approve"), default=0.0)
        paid = sum(float(x["params"]["amount"]) for x in st["actions"].values()
                   if x["action_type"] == "payment.release" and x["status"] == "executed")
        amount = a["params"].get("amount")
        if not policy.valid_money(amount) or amount <= 0 or paid + amount > settled:
            append_event(s, case_id, "action.refused_by_gateway", "AUTOMATED_ACTION",
                         {"action_id": a["action_id"], "reason": "no human settlement decision covers this amount"},
                         actor="svc:gateway")
            return
    key = idempotency_key(case_id, a["action_type"], a["params"], a["action_id"])
    ledger = s.get(ActionExecution, key)
    if ledger is None:
        ledger = ActionExecution(idempotency_key=key, action_id=a["action_id"], case_id=case_id,
                                 action_type=a["action_type"])
        s.add(ledger)
        s.flush()
    if ledger.status == "succeeded":
        return
    ledger.attempts += 1
    s.commit()  # record the attempt before calling out, so a crash mid-call is visible
    sent = {}
    try:
        if a["action_type"] in mailer.MAILED and (a.get("message") or {}).get("channel") == "other":
            ref, sent = "by hand", {"sent": {"channel": "other"}}  # a person already asked; this only records it
        elif a["action_type"] in mailer.MAILED and mailer.live():
            sent = {"sent": _email(s, st, a, ledger, key)}
            ref = f"EML-{key[:12]}"
        else:
            system = mocks.SYSTEM_FOR_ACTION.get(a["action_type"], "comms_hub")
            ref = mocks.call(system, key, {"case_id": case_id, "action": a["action_type"], "params": a["params"]})
            sent = {"sent": {"channel": "simulated"}} if a["action_type"] in mailer.MAILED else {}
    except mocks.ExternalError as e:
        if ledger.status == "sending" and not isinstance(e, mailer.MaybeSent):
            ledger.status = "pending"  # the server said no, so it was certainly not sent
        ledger.last_error = str(e)
        s.commit()
        raise
    ledger.status, ledger.external_ref = "succeeded", ref
    append_event(s, case_id, "action.executed", "AUTOMATED_ACTION",
                 {"action_id": a["action_id"], "external_ref": ref, "idempotency_key": key,
                  "attempts": ledger.attempts, **sent}, actor="svc:gateway")


def _email(s, st: dict, a: dict, ledger: ActionExecution, key: str) -> dict:
    if ledger.status == "sending":  # an earlier try stopped after the text left us
        raise mailer.MaybeSent(mailer.MAYBE)
    message = a.get("message")
    if not message or not message.get("to"):
        raise mailer.WillNotSend("nobody has checked the text and address of this email yet")

    def handing_over() -> None:
        ledger.status = "sending"
        s.commit()
    first = st["actions"].get(a["params"].get("request")) or {}
    return mailer.send(message, key, handing_over, earlier=(first.get("sent") or {}).get("message_id"))


HANDLERS = {"extract": handle_extract, "vision": handle_vision, "evaluate": handle_evaluate, "execute_action": handle_execute_action}


# ---------- loop ----------

MAX_ATTEMPTS = 5

def _claim() -> int | None:
    with session_scope() as s:
        # For a running job, run_after is when its lease ends. Past that, the worker that took it is gone.
        q = (select(Job).where(Job.status.in_(("queued", "running")), Job.run_after <= datetime.now(timezone.utc))
             .order_by(Job.id).limit(1).with_for_update(skip_locked=True))
        job = s.execute(q).scalar_one_or_none()
        if job is None:
            return None
        if job.status == "running":
            log.warning("job %s was left unfinished by a worker that stopped; taking it again", job.id)
        job.status, job.attempts = "running", job.attempts + 1
        job.run_after = datetime.now(timezone.utc) + timedelta(seconds=settings.job_lease_s)
        return job.id


def recover_unfinished() -> int:
    """Free every running job at once. Only safe at the start of a single-process run, when no other worker exists."""
    with session_scope() as s:
        return s.execute(update(Job).where(Job.status == "running").values(run_after=datetime.now(timezone.utc))).rowcount


def _still_mine(s, job: Job, attempt: int) -> bool:
    """False when the lease ran out and another worker took the job. Its result counts, so ours is thrown away."""
    s.refresh(job, with_for_update=True)
    return job.status == "running" and job.attempts == attempt


def _gave_up(s, job: Job) -> None:
    """A job is dead. Say so on the case: a failure nobody can see looks the same as a clean result."""
    if job.kind == "execute_action":
        unsure = s.execute(select(ActionExecution.idempotency_key).where(
            ActionExecution.action_id == job.payload["action_id"], ActionExecution.status == "sending")).first() is not None
        append_event(s, job.case_id, "action.failed", "AUTOMATED_ACTION",
                     {"action_id": job.payload["action_id"], "error": job.last_error,
                      "attempts": job.attempts, "needs_attention": True, **({"maybe_sent": True} if unsure else {})}, actor="svc:gateway")
    elif job.kind in ("extract", "vision"):
        ev = s.get(EvidenceVersion, job.payload["evidence_id"])
        if job.kind == "vision":
            problems = [p for p in _problems(s, ev) if p != NOT_SEEN] + [NOT_SEEN]
        else:
            problems = ["Reading it failed after several tries"]
        record_reading(s, ev, problems, unreadable=job.kind == "extract", can_retry=True)
        enqueue(s, "evaluate", job.case_id, {"trigger": ev.id})
    elif job.kind == "evaluate" and not state(s, job.case_id)["checks_failed"]:
        append_event(s, job.case_id, "case.checks_failed", "AUTOMATED_ACTION", {"attempts": job.attempts}, actor=ACTOR)


def run_job(job_id: int) -> str:
    s = SessionLocal()
    try:
        job = s.get(Job, job_id)
        attempt, limit = job.attempts, settings.max_action_attempts if job.kind == "execute_action" else MAX_ATTEMPTS
        if attempt > limit:
            raise RuntimeError("the worker stopped every time it tried this")
        HANDLERS[job.kind](s, job)
        s.flush()
        if not _still_mine(s, job, attempt):
            s.rollback()
            return "taken over"
        job.status = "done"
        s.commit()
        return "done"
    except Exception as e:  # retry with backoff, then dead-letter
        s.rollback()
        job = s.get(Job, job_id)
        if not _still_mine(s, job, attempt):
            s.rollback()
            return "taken over"
        job.last_error = str(e) if isinstance(e, mocks.ExternalError) else f"{type(e).__name__}: {e}"
        if job.attempts >= limit or isinstance(e, mailer.WillNotSend):
            job.status = "dead"
            _gave_up(s, job)
        else:
            job.status = "queued"
            backoff = settings.retry_backoff_s * (2 ** (job.attempts - 1))
            job.run_after = datetime.now(timezone.utc) + timedelta(seconds=backoff)
        s.commit()
        log.warning("job %s failed (%s), status=%s", job_id, job.last_error, job.status)
        return job.status
    finally:
        s.close()


# Serialises in-process runs (the inline worker thread and POST /admin/run-worker). Across processes,
# PostgreSQL's FOR UPDATE SKIP LOCKED keeps workers apart.
_RUN_LOCK = threading.Lock()


def run_until_idle(max_jobs: int = 500) -> int:
    with _RUN_LOCK:
        n = 0
        while n < max_jobs:
            job_id = _claim()
            if job_id is None:
                break
            run_job(job_id)
            n += 1
        return n


def start_inline(stop: threading.Event, interval_s: float = 1.0) -> threading.Thread:
    """Background thread for single-process runs, so retries with backoff happen without a worker container."""
    def loop() -> None:
        while not stop.is_set():
            try:
                run_until_idle()
            except Exception:  # keep the loop alive; the job itself records its error
                log.exception("inline worker pass failed")
            stop.wait(interval_s)
    t = threading.Thread(target=loop, name="inline-worker", daemon=True)
    t.start()
    return t


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='{"level":"%(levelname)s","msg":"%(message)s"}')
    settings.validate_email()
    init_db()
    agents.warm()
    log.info("worker started")
    while True:
        if run_until_idle() == 0:
            time.sleep(1)


if __name__ == "__main__":
    main()
