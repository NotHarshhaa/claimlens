"""Use cases shared by the API and the worker."""
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import extractors, nba, policy
from .config import settings
from .events import append_event, load_events
from .models import ActionIndex, Case, EvidenceVersion, Job
from .projection import project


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
    append_event(s, case_id, "evidence.retry_requested", "USER_INPUT", {"evidence_id": evidence_id}, actor=user["id"])
    enqueue(s, "extract" if ev["unreadable"] else "vision", case_id, {"evidence_id": evidence_id})
    return {"evidence_id": evidence_id, "status": "queued"}


def _policy_context(st: dict, action_type: str, params: dict) -> dict:
    same_kind = [a for a in st["actions"].values() if a["action_type"] == action_type
                 and a["params"].get("kind") == params.get("kind") and a["status"] in nba.IN_FLIGHT
                 and a["status"] != "executed"]
    party = [a for a in st["actions"].values() if a["action_type"] == "request_evidence"
             and a["params"].get("from") == params.get("from")]
    return {"open_requests_same_kind": len(same_kind), "requests_last_7d": len(party)}


def propose_action(s: Session, case_id: str, action_type: str, params: dict, user: dict) -> dict:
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
    action_id = new_id("act")
    status = "approved" if verdict["verdict"] == "auto" else "pending_approval"
    payload = {"action_id": action_id, "action_type": action_type, "params": params, "semantic_key": key,
               "policy": verdict, "proposed_by": user["id"], "status": "proposed"}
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
    append_event(s, case_id, t, "HUMAN_DECISION",
                 {"action_id": action_id, "approved_by": user["id"], "reason": reason}, actor=user["id"])
    if approve:
        enqueue(s, "execute_action", case_id, {"action_id": action_id})
    return {"action_id": action_id, "status": t.split(".")[1]}


def resume_action(s: Session, action_id: str, user: dict) -> dict:
    case_id, a = find_action(s, action_id)
    if a["status"] != "failed":
        raise HTTPException(409, f"action is {a['status']}, only failed actions can resume")
    append_event(s, case_id, "action.approved", "USER_INPUT",
                 {"action_id": action_id, "resumed_by": user["id"], "reason": "resume after failure"},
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
            kind = a["params"].get("kind")
            arrived = kind and any(e["kind"] == kind and e["status"] == "active" and e.get("seq", 0) > a.get("seq", 0)
                                   for e in st["evidence"].values())
            if not arrived and not (a["action_type"] != "request_evidence" and a["status"] == "executed"):
                awaiting.append({"action_id": a["action_id"], "action_type": a["action_type"], "params": a["params"],
                                 "status": a["status"]})
        out.append({**h, "awaiting": awaiting})
    return out


def to_json(obj) -> str:
    return json.dumps(obj, default=str)
