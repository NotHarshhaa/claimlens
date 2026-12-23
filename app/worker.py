"""Background worker: extraction, re-evaluation and action execution, with retries and backoff.

Jobs live in PostgreSQL. A crashed worker loses nothing: the job is still there and runs again,
and the action gateway's idempotency keys stop a repeat from acting twice.
Run with:  python -m app.worker
"""
import hashlib
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from . import agents, ai, extractors, hypotheses, mocks, policy, rag, rules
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


def handle_extract(s, job: Job) -> None:
    ev = s.get(EvidenceVersion, job.payload["evidence_id"])
    facts, prov = extractors.extract(s, ev.kind, ev.path, ev.sha256)
    for f in facts:
        append_event(s, ev.case_id, "fact.recorded", "RECORDED_FACT",
                     {"evidence_id": ev.id, "field": f["field"], "value": f["value"],
                      "locator": f.get("locator"), "quote": f.get("quote"), "derivation": prov}, actor=ACTOR)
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
        if old.get("status") != "open" or any(old.get(k) != issue[k] for k in ("title", "evidence", "remedy")):
            append_event(s, case_id, "issue.raised", "AI_INFERENCE",
                         {**issue, "derivation": {"kind": "rule", "id": key.split(":")[0], "version": "1"}},
                         actor=ACTOR)
    for key, issue in st["issues"].items():
        if issue["status"] == "open" and key not in found:
            append_event(s, case_id, "issue.resolved", "AI_INFERENCE",
                         {"key": key, "reason": f"no longer holds after {job.payload.get('trigger', 're-check')}"},
                         actor=ACTOR)
    for hid, h in run["hypotheses"].items():
        diff = hypotheses.changes(st["hypotheses"].get(hid), h)
        if diff:
            append_event(s, case_id, "hypothesis.updated", "AI_INFERENCE",
                         {**h, **diff, "trigger": job.payload.get("trigger", "re-check"),
                          "derivation": {"kind": "rule", "id": "hypotheses", "version": "1"}}, actor=ACTOR)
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
    system = mocks.SYSTEM_FOR_ACTION.get(a["action_type"], "comms_hub")
    try:
        ref = mocks.call(system, key, {"case_id": case_id, "action": a["action_type"], "params": a["params"]})
    except mocks.ExternalError as e:
        ledger.last_error = str(e)
        s.commit()
        raise
    ledger.status, ledger.external_ref = "succeeded", ref
    append_event(s, case_id, "action.executed", "AUTOMATED_ACTION",
                 {"action_id": a["action_id"], "external_ref": ref, "idempotency_key": key,
                  "attempts": ledger.attempts}, actor="svc:gateway")


HANDLERS = {"extract": handle_extract, "vision": handle_vision, "evaluate": handle_evaluate, "execute_action": handle_execute_action}


# ---------- loop ----------

def _claim() -> int | None:
    with session_scope() as s:
        q = (select(Job).where(Job.status == "queued", Job.run_after <= datetime.now(timezone.utc))
             .order_by(Job.id).limit(1).with_for_update(skip_locked=True))
        job = s.execute(q).scalar_one_or_none()
        if job is None:
            return None
        job.status, job.attempts = "running", job.attempts + 1
        return job.id


def run_job(job_id: int) -> str:
    s = SessionLocal()
    try:
        job = s.get(Job, job_id)
        HANDLERS[job.kind](s, job)
        job.status = "done"
        s.commit()
        return "done"
    except Exception as e:  # retry with backoff, then dead-letter
        s.rollback()
        job = s.get(Job, job_id)
        job.last_error = f"{type(e).__name__}: {e}"
        if job.kind == "execute_action" and job.attempts >= settings.max_action_attempts:
            job.status = "dead"
            append_event(s, job.case_id, "action.failed", "AUTOMATED_ACTION",
                         {"action_id": job.payload["action_id"], "error": job.last_error,
                          "attempts": job.attempts, "needs_attention": True}, actor="svc:gateway")
        elif job.attempts >= 5:
            job.status = "dead"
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
    init_db()
    agents.warm()
    log.info("worker started")
    while True:
        if run_until_idle() == 0:
            time.sleep(1)


if __name__ == "__main__":
    main()
