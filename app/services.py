"""Use cases shared by the API and the worker."""
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import ai, extractors, forms, mailer, nba, policy, reading, summary, workqueue
from .config import settings
from .events import append_event, load_events
from .models import ActionExecution, ActionIndex, Case, CaseVisitor, EvidenceVersion, Job
from .projection import answered, current_facts, project


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def state(s: Session, case_id: str, as_of: str | None = None) -> dict:
    if s.get(Case, case_id) is None:
        raise HTTPException(404, "case not found")
    return project(load_events(s, case_id, as_of))


def enqueue(s: Session, kind: str, case_id: str, payload: dict, dedupe_key: str | None = None,
            delay_s: int = 0) -> None:
    if dedupe_key and s.execute(select(Job).where(Job.dedupe_key == dedupe_key)).scalar_one_or_none():
        return
    s.add(Job(kind=kind, case_id=case_id, payload=payload, dedupe_key=dedupe_key,
              run_after=datetime.now(timezone.utc) + timedelta(seconds=delay_s)))


def create_case(s: Session, fnol: dict, user: dict) -> str:
    if s.execute(select(Case).where(Case.claim_number == fnol["claim_number"])).scalar_one_or_none():
        raise HTTPException(409, "claim number already exists")
    case_id = new_id("case")
    s.add(Case(id=case_id, claim_number=fnol["claim_number"]))
    if user.get("visitor"):  # public demo
        s.add(CaseVisitor(case_id=case_id, visitor=user["visitor"]))
    s.flush()
    append_event(s, case_id, "case.created", "RECORDED_FACT",
                 {**fnol, "source": {"system": "fnol", "ref": fnol["claim_number"]}},
                 actor=user["id"], valid_time=fnol.get("loss_time"))
    enqueue(s, "evaluate", case_id, {})
    return case_id


def ingest_evidence(s: Session, case_id: str, kind: str, filename: str, data: bytes, user: dict,
                    source_system: str = "upload", source_ref: str | None = None,
                    supersedes: str | None = None) -> dict:
    known = state(s, case_id)["evidence"]  # 404 check
    if problem := extractors.wrong_type(kind, filename, data):
        raise HTTPException(400, problem)
    sha = hashlib.sha256(data).hexdigest()
    if supersedes:
        old = s.get(EvidenceVersion, supersedes)
        if old is None or old.case_id != case_id:
            raise HTTPException(400, "supersedes must name evidence in this case")
    same = [e for e in known.values() if e["sha256"] == sha and e["status"] != "duplicate"]
    if supersedes and known[supersedes]["sha256"] == sha:
        if known[supersedes]["kind"] == kind:
            raise HTTPException(400, "This is the same file with the same type, so it corrects nothing.")
        same = [e for e in same if e["status"] == "active" and e["evidence_id"] != supersedes]  # only its type was wrong
    # A copy replaced earlier still counts as seen, unless it was replaced because it had the wrong type.
    dup = next((e["evidence_id"] for e in same if e["status"] == "active" or e["kind"] == kind), None)
    root = Path(settings.files_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{sha}{Path(filename).suffix.lower()[:8]}"
    if not path.exists():  # content-addressed, written once
        path.write_bytes(data)
    ev_id = new_id("evv")
    s.add(EvidenceVersion(id=ev_id, case_id=case_id, kind=kind, filename=filename, sha256=sha, size=len(data),
                          path=str(path), source_system=source_system, source_ref=source_ref,
                          supersedes_id=supersedes, duplicate_of_id=dup))
    s.flush()
    append_event(s, case_id, "evidence.received", "RECORDED_FACT", {
        "evidence_id": ev_id, "kind": kind, "filename": filename, "sha256": sha, "size": len(data),
        "source": {"system": source_system, "ref": source_ref}, "supersedes": supersedes,
        "duplicate_of": dup}, actor=user["id"])
    if dup is None:
        enqueue(s, "extract", case_id, {"evidence_id": ev_id}, dedupe_key=f"extract:{ev_id}")
    enqueue(s, "evaluate", case_id, {"trigger": ev_id})
    return {"evidence_id": ev_id, "sha256": sha, "duplicate_of": dup}


def retry_reading(s: Session, case_id: str, evidence_id: str, user: dict) -> dict:
    """Read a file again after the reader (usually the AI provider) was unavailable."""
    ev = state(s, case_id)["evidence"].get(evidence_id)
    if ev is None:
        raise HTTPException(404, "unknown evidence")
    if ev["status"] != "active" or not ev.get("can_retry"):
        raise HTTPException(409, "reading this file again would give the same result")
    look = ev["kind"] == "photo" and not ev["unreadable"]  # only the AI's look at the picture failed
    append_event(s, case_id, "evidence.retry_requested", "USER_INPUT", {"evidence_id": evidence_id, "read_again": not look},
                 actor=user["id"])
    enqueue(s, "vision" if look else "extract", case_id, {"evidence_id": evidence_id})
    return {"evidence_id": evidence_id, "status": "queued"}


def _typed_value(kind: str, field: str, value: str | None):
    """What a person typed, in the form the checks use. An empty box means the file does not say."""
    if value is None or not value.strip():
        return None
    value = value.strip()
    if field in ai.TEXT_FIELDS:
        got = ai._normalise(field, value)
        problem = f"{field.replace('_', ' ')}: {value} is not something the checks can use" if got is None else None
    elif field in reading.LISTS:
        names = [v.strip() for v in value.split(",") if v.strip()]
        return sorted({forms.part_name(v.replace("_", " ")) or v for v in names}) if field.endswith("_parts") else names
    elif field == "expert_consistent_with_loss":
        got = {"yes": True, "true": True, "no": False, "false": False}.get(value.lower())
        problem = "consistent with loss: type yes or no" if got is None else None
    else:
        good, problems, _ = reading.check(kind, [{"field": field, "value": value}], unsure={
            f: "" for f in reading.missing(kind, []) if f != field})
        got = good[0]["value"] if good else None
        problem = next((p for p in problems if p), "that value cannot be used") if got is None else None
    if problem:
        raise HTTPException(400, problem)
    return got


def confirm_reading(s: Session, case_id: str, evidence_id: str, values: dict, note: str | None, user: dict) -> dict:
    """A person compared the file with what was read: they agree, correct values, or say why none can be given."""
    st = state(s, case_id)
    ev = st["evidence"].get(evidence_id)
    if ev is None:
        raise HTTPException(404, "unknown evidence")
    mine = [f for f in current_facts(st) if f["evidence_id"] == evidence_id]
    if ev["status"] != "active" or not (ev.get("read_problems") or any(f.get("unconfirmed") for f in mine)):
        raise HTTPException(409, "nothing in this file is waiting to be confirmed")
    kind = ev["kind"]
    allowed = {f["field"] for f in mine} | set(forms.FIELDS.get(kind, {})) | set(reading.missing(kind, []))
    if unknown := sorted(set(values) - (allowed - {"phash"})):
        raise HTTPException(400, f"not a detail of this file: {', '.join(unknown)}")
    corrections = {k: _typed_value(kind, k, v) for k, v in values.items()}
    left = [f for f in mine if f["field"] not in corrections] + [{"field": k} for k, v in corrections.items() if v is not None]
    absent = reading.missing(kind, left)
    if (absent or not left) and not (note or "").strip():
        words = ", ".join(f.replace("_", " ") for f in absent) or "any detail"
        raise HTTPException(400, f"Fill in {words}, or write a note saying why it cannot be given")
    append_event(s, case_id, "evidence.confirmed", "USER_INPUT",
                 {"evidence_id": evidence_id, "corrections": corrections, "note": note, "not_given": absent}, actor=user["id"])
    enqueue(s, "evaluate", case_id, {"trigger": evidence_id})
    return {"evidence_id": evidence_id, "corrected": sorted(corrections), "not_given": absent}


def _lock(s: Session, case_id: str) -> None:
    """Two people pressing at once on PostgreSQL take turns, so the second one sees what the first one did."""
    s.execute(select(Case.id).where(Case.id == case_id).with_for_update()).scalar_one_or_none()


def assign_case(s: Session, case_id: str, owner: str | None, user: dict) -> dict:
    """Give a case to a person, or back to the shared list with None."""
    _lock(s, case_id)
    before = state(s, case_id)["owner"]
    if before == owner:
        return {"case_id": case_id, "owner": owner}
    if problem := workqueue.may_assign(user, before, owner):
        raise HTTPException(400 if problem.startswith("choose") else 403, problem)
    append_event(s, case_id, "case.assigned", "USER_INPUT", {"owner": owner, "from": before}, actor=user["id"])
    return {"case_id": case_id, "owner": owner}


def save_contact(s: Session, case_id: str, party: str, email: str | None, user: dict) -> dict:
    """Where to write to one party of this claim. None forgets the address."""
    party, email = party.strip().lower()[:60], (email or "").strip() or None
    if not party:
        raise HTTPException(400, "say whose address this is")
    if email and not mailer.is_address(email):
        raise HTTPException(400, f"{email[:80]} is not an email address")
    if state(s, case_id)["contacts"].get(party) != email:
        append_event(s, case_id, "contact.saved", "USER_INPUT", {"party": party, "email": email}, actor=user["id"])
    return {"party": party, "email": email}


def _clean(message: dict, need_address: bool) -> dict:
    try:
        return mailer.clean(message, need_address)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


def draft(s: Session, case_id: str, action_type: str, params: dict, user: dict) -> dict:
    """The email an action would send, for a person to check. Sends and stores nothing."""
    if action_type not in mailer.MAILED:
        raise HTTPException(400, "this action does not write to anyone")
    return _show(mailer.draft(state(s, case_id), action_type, params, user), params)


def _show(message: dict, params: dict, **more) -> dict:
    return {"note": None, **message, "party": mailer.party_of(params), "why": params.get("reason"), "mode": mailer.mode(),
            "test_to": settings.email_test_to or None, **more}


def draft_again(s: Session, action_id: str, user: dict) -> dict:
    """The next email about an action already on the case: a failed one to send again, or a reminder for a request."""
    case_id, a = find_action(s, action_id)
    if a["action_type"] not in mailer.MAILED:
        raise HTTPException(400, "this action does not write to anyone")
    st = state(s, case_id)
    if a["status"] != "failed":
        a, params = _reminder(case_id, st, action_id)
    if a["status"] != "failed":
        return _show(mailer.draft(st, "notify_party", params, user), params)
    message = a.get("message") or mailer.draft(st, a["action_type"], a["params"], user)
    blank = {} if message["channel"] == "email" else mailer.draft(st, a["action_type"], a["params"], user)
    return _show({**blank, **message}, a["params"], error=a.get("error"), maybe_sent=bool(a.get("maybe_sent")))


def _reminder(case_id: str, st: dict, action_id: str) -> tuple[dict, dict]:
    """The reminder that is due: one that failed and must be sent again, or the details of a new one."""
    wait = next((w for w in workqueue.summarise(case_id, st)["waits"] if w.get("action_id") == action_id), None)
    if wait is None:
        raise HTTPException(409, "nobody is being waited for on this request")
    if not workqueue.reminder_due(wait["since"]):
        raise HTTPException(409, f"they were contacted less than {workqueue.CHASE_DAYS} days ago")
    stuck = next((a for a in st["actions"].values() if a["action_type"] == "notify_party" and a["status"] == "failed"
                  and a["params"].get("request") == action_id), None)
    asked = st["actions"][action_id]
    return stuck or asked, {"to": asked["params"].get("from") or "claimant", "about": asked["params"].get("kind"), "request": action_id,
                            "reminder": wait["reminders"] + 1}


def remind(s: Session, action_id: str, user: dict, message: dict | None = None) -> dict:
    """Chase an evidence request nobody answered. Goes out like any other action: policy, idempotent delivery, audit."""
    case_id, _ = find_action(s, action_id)
    _lock(s, case_id)
    found, params = _reminder(case_id, state(s, case_id), action_id)
    if found["status"] == "failed":  # send the reminder that failed, under its own key, so it cannot arrive twice
        return {**found, **resume_action(s, found["action_id"], user, message)}
    return propose_action(s, case_id, "notify_party", params, user, message)


def _policy_context(st: dict, action_type: str, params: dict) -> dict:
    same_kind = [a for a in st["actions"].values() if a["action_type"] == action_type
                 and a["params"].get("kind") == params.get("kind") and a["status"] in nba.IN_FLIGHT
                 and a["status"] != "executed"]
    party = [a for a in st["actions"].values() if a["action_type"] == "request_evidence"
             and a["params"].get("from") == params.get("from")]
    return {"open_requests_same_kind": len(same_kind), "requests_last_7d": len(party)}


def _message(st: dict, action_type: str, params: dict, user: dict, message: dict | None) -> dict | None:
    """The checked email that goes with an action, or None when it needs none."""
    if action_type not in mailer.MAILED:
        if message:
            raise HTTPException(400, "this action does not write to anyone")
        return None
    person = user["kind"] == "human"
    if message is None:
        if not mailer.live():
            return None
        if person:
            raise HTTPException(400, "check the email first: ask for its draft, then send it with the action")
        message = mailer.draft(st, action_type, params, user)  # a person sees it when they approve it
    if not person and message.get("channel") == "other":
        raise HTTPException(400, "only a person can say they asked another way")
    return _clean(message, need_address=person and mailer.live())


def propose_action(s: Session, case_id: str, action_type: str, params: dict, user: dict, message: dict | None = None) -> dict:
    st = state(s, case_id)
    if problem := policy.check_params(action_type, params):
        raise HTTPException(400, problem)
    key = nba.semantic_key(case_id, action_type, params)
    for a in st["actions"].values():
        if a["semantic_key"] == key and a["status"] in nba.IN_FLIGHT:
            return {**a, "deduplicated": True}
    verdict = policy.evaluate_action(action_type, params, _policy_context(st, action_type, params))
    epistemic = "USER_INPUT" if user["kind"] == "human" else "AUTOMATED_ACTION"
    if verdict["verdict"] == "forbidden":
        append_event(s, case_id, "action.refused", "AUTOMATED_ACTION",
                     {"action_type": action_type, "params": params, "policy": verdict, "by": user["id"]},
                     actor="svc:policy")
        s.commit()
        raise HTTPException(403, verdict["reason"])
    message = _message(st, action_type, params, user, message)
    if mailer.live() and message and user["kind"] != "human" and verdict["verdict"] == "auto":
        verdict = {**verdict, "verdict": "needs_approval", "tier": 1, "reason": "a person checks every email that automation writes"}
    if message and message.get("to") and user["kind"] == "human":
        save_contact(s, case_id, mailer.party_of(params), message["to"], user)
    action_id = new_id("act")
    status = "approved" if verdict["verdict"] == "auto" else "pending_approval"
    payload = {"action_id": action_id, "action_type": action_type, "params": params, "semantic_key": key,
               "policy": verdict, "proposed_by": user["id"], "status": "proposed", **({"message": message} if message else {})}
    append_event(s, case_id, "action.proposed", epistemic, payload, actor=user["id"])
    s.add(ActionIndex(action_id=action_id, case_id=case_id))
    if status == "approved":
        append_event(s, case_id, "action.approved", "AUTOMATED_ACTION",
                     {"action_id": action_id, "approved_by": "policy:auto"}, actor="svc:policy")
        enqueue(s, "execute_action", case_id, {"action_id": action_id})
    else:
        append_event(s, case_id, "action.pending_approval", "AUTOMATED_ACTION",
                     {"action_id": action_id, "tier": verdict.get("tier")}, actor="svc:policy")
    return {**payload, "status": status}


def find_action(s: Session, action_id: str) -> tuple[str, dict]:
    idx = s.get(ActionIndex, action_id)
    if idx is not None:
        return idx.case_id, state(s, idx.case_id)["actions"][action_id]
    from .models import Event

    # Fallback for rows written before action_index existed.
    ev = s.execute(select(Event).where(Event.type == "action.proposed")).scalars()
    for e in ev:
        if e.payload["action_id"] == action_id:
            return e.case_id, state(s, e.case_id)["actions"][action_id]
    raise HTTPException(404, "action not found")


def approve_action(s: Session, action_id: str, user: dict, approve: bool, reason: str | None) -> dict:
    case_id, a = find_action(s, action_id)
    if a["status"] != "pending_approval":
        raise HTTPException(409, f"action is {a['status']}")
    tier = a["policy"].get("tier", 1)
    if not policy.can_approve(user["role"], tier):
        raise HTTPException(403, f"role {user['role']} cannot approve tier {tier}")
    if user["id"] == a["proposed_by"]:
        raise HTTPException(403, "proposer cannot approve their own action")
    if not approve and not reason:
        raise HTTPException(400, "a reason is required to reject")
    t = "action.approved" if approve else "action.rejected"
    more = {}
    if approve and mailer.live() and a["action_type"] in mailer.MAILED:
        message = a.get("message")
        if not message:
            raise HTTPException(409, "this has no email text, because it was proposed before email was set up. Reject it and propose it again")
        if message["channel"] == "email" and not message["to"]:
            to = state(s, case_id)["contacts"].get(mailer.party_of(a["params"]))
            if not to:
                raise HTTPException(409, f"add an email address for {mailer.party_of(a['params']).replace('_', ' ')} under Contacts first")
            more = {"message": {**message, "to": to}}
    append_event(s, case_id, t, "HUMAN_DECISION",
                 {"action_id": action_id, "approved_by": user["id"], "reason": reason, **more}, actor=user["id"])
    if approve:
        enqueue(s, "execute_action", case_id, {"action_id": action_id})
    return {"action_id": action_id, "status": t.split(".")[1]}


def resume_action(s: Session, action_id: str, user: dict, message: dict | None = None) -> dict:
    case_id, _ = find_action(s, action_id)
    _lock(s, case_id)
    a = state(s, case_id)["actions"][action_id]
    if a["status"] != "failed":
        raise HTTPException(409, f"action is {a['status']}, only failed actions can resume")
    more = {}
    if a["action_type"] in mailer.MAILED and (message or mailer.live()):
        if not (message or a.get("message")):
            raise HTTPException(400, "check the email first: ask for its draft, then send it with the action")
        checked = _clean(message or a["message"], need_address=mailer.live())
        if checked != a.get("message"):
            tier = a["policy"].get("tier")
            if tier and (user["id"] == a["proposed_by"] or not policy.can_approve(user["role"], tier)):
                raise HTTPException(403, "this email was approved as it was, so someone who can approve it has to make the change")
            more = {"message": checked}
            if checked.get("to"):
                save_contact(s, case_id, mailer.party_of(a["params"]), checked["to"], user)
    elif message:
        raise HTTPException(400, "this action does not write to anyone")
    # A person has decided to send it again, knowing that an earlier try may have arrived.
    s.execute(update(ActionExecution).where(ActionExecution.action_id == action_id, ActionExecution.status == "sending").values(status="pending"))
    append_event(s, case_id, "action.approved", "USER_INPUT",
                 {"action_id": action_id, "resumed_by": user["id"], "reason": "resume after failure", **more},
                 actor=user["id"])
    enqueue(s, "execute_action", case_id, {"action_id": action_id})
    return {"action_id": action_id, "status": "approved"}


def record_decision(s: Session, case_id: str, body: dict, user: dict) -> dict:
    ok, why = policy.can_decide(user, body["kind"], body.get("amount"))
    if not ok:
        append_event(s, case_id, "decision.refused", "AUTOMATED_ACTION",
                     {"kind": body["kind"], "by": user["id"], "reason": why}, actor="svc:policy")
        s.commit()
        raise HTTPException(403, why)
    st = state(s, case_id)
    cited = body.get("evidence_ids", [])
    bad = [e for e in cited if st["evidence"].get(e, {}).get("status") != "active"]
    if bad:
        raise HTTPException(400, f"cited evidence is not current: {bad}")
    decision_id = new_id("dec")
    append_event(s, case_id, "decision.recorded", "HUMAN_DECISION",
                 {"decision_id": decision_id, "kind": body["kind"], "outcome": body["outcome"],
                  "amount": body.get("amount"), "rationale": body["rationale"], "evidence_ids": cited,
                  "open_issues_at_decision": [i for i, v in st["issues"].items() if v["status"] == "open"]},
                 actor=user["id"])
    return {"decision_id": decision_id}


def sign_summary(s: Session, case_id: str, body: dict, user: dict) -> dict:
    """A person has checked the drafted summary and adds their own view. What they left out is kept with it."""
    _lock(s, case_id)
    parts = summary.sections(state(s, case_id))
    if body["signature"] != summary.signature(parts):
        raise HTTPException(409, "the claim changed while you were writing. Your text is kept: check the new lines and sign again")
    out = set(body["left_out"])
    lines = [x for p in parts for x in p["lines"]]
    if out - {x["key"] for x in lines}:
        raise HTTPException(400, "a line to leave out is not in this summary")
    overview, assessment = body["overview"].strip(), body["assessment"].strip()
    if not overview or len(assessment) < summary.MIN_VIEW:
        raise HTTPException(400, "write an overview and your own view of the claim before you sign")
    kept = [{**p, "lines": left} for p in parts if (left := [x for x in p["lines"] if x["key"] not in out])]
    summary_id = new_id("sum")
    append_event(s, case_id, "summary.signed", "USER_INPUT",
                 {"summary_id": summary_id, "overview": overview, "assessment": assessment, "sections": kept,
                  "left_out": [x for x in lines if x["key"] in out], "signature": body["signature"]}, actor=user["id"])
    return {"summary_id": summary_id}


def timeline(st: dict) -> list[dict]:
    time_fields = {"capture_time": "Photo taken", "video_creation_time": "Video recorded",
                   "invoice_date": "Invoice dated", "estimate_date": "Estimate dated",
                   "policy_start": "Policy starts", "policy_end": "Policy ends"}
    items = []
    if st["case"].get("loss_time"):
        items.append({"time": st["case"]["loss_time"], "label": "Reported loss", "source": "fnol",
                      "epistemic_type": "RECORDED_FACT", "status": "current"})
    for f in st["facts"]:
        if f["field"] in time_fields:
            items.append({"time": str(f["value"]), "label": time_fields[f["field"]], "source": f["evidence_id"],
                          "epistemic_type": f["epistemic_type"], "status": f["status"]})
    for i in st["issues"].values():
        if i["type"] == "contradiction.temporal" and i["status"] == "open":
            for it in items:
                if it["source"] in i["evidence"]:
                    it["conflict"] = i["key"]
    return sorted(items, key=lambda x: x["time"])


def hypotheses_view(st: dict) -> list[dict]:
    """Projected hypotheses, plus the requests still out that could move each one."""
    from .hypotheses import tests_of

    out = []
    for hid in sorted(st["hypotheses"]):
        h = st["hypotheses"][hid]
        awaiting = []
        for a in st["actions"].values():
            if a["status"] in ("failed", "rejected") or hid not in tests_of(a["action_type"], a["params"]):
                continue
            if not answered(st, a) and not (a["action_type"] != "request_evidence" and a["status"] == "executed"):
                awaiting.append({"action_id": a["action_id"], "action_type": a["action_type"], "params": a["params"],
                                 "status": a["status"]})
        out.append({**h, "awaiting": awaiting})
    return out


def to_json(obj) -> str:
    return json.dumps(obj, default=str)
