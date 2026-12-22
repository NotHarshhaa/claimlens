"""Append-only, hash-chained event log with as-of replay."""
import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Case, Event

EPISTEMIC_TYPES = {"RECORDED_FACT", "AI_INFERENCE", "USER_INPUT", "AUTOMATED_ACTION", "HUMAN_DECISION"}
GENESIS = "0" * 64


class InvalidPayload(ValueError):
    """The payload cannot be stored as strict JSON (NaN or infinity), so it would make the case unreadable."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _digest(prev_hash: str, case_id: str, seq: int, type_: str, epistemic: str, payload: dict,
            actor: str, valid_time: str | None, recorded_at: str) -> str:
    body = json.dumps(
        [prev_hash, case_id, seq, type_, epistemic, payload, actor, valid_time, recorded_at],
        sort_keys=True, separators=(",", ":"), default=str,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def append_event(s: Session, case_id: str, type_: str, epistemic_type: str, payload: dict,
                 actor: str, valid_time: str | None = None) -> Event:
    if epistemic_type not in EPISTEMIC_TYPES:
        raise ValueError(f"unknown epistemic type {epistemic_type}")
    try:
        json.dumps(payload, allow_nan=False, default=str)
    except ValueError as e:
        raise InvalidPayload("numbers must be finite") from e
    # Serialize concurrent appends per case on PostgreSQL (SQLite ignores FOR UPDATE).
    s.execute(select(Case.id).where(Case.id == case_id).with_for_update()).scalar_one_or_none()
    last = s.execute(
        select(Event).where(Event.case_id == case_id).order_by(Event.seq.desc()).limit(1)
    ).scalar_one_or_none()
    seq = (last.seq + 1) if last else 1
    prev = last.hash if last else GENESIS
    recorded_at = now_iso()
    ev = Event(
        case_id=case_id, seq=seq, type=type_, epistemic_type=epistemic_type, payload=payload,
        actor=actor, valid_time=valid_time, recorded_at=recorded_at, prev_hash=prev,
        hash=_digest(prev, case_id, seq, type_, epistemic_type, payload, actor, valid_time, recorded_at),
    )
    s.add(ev)
    s.flush()
    return ev


def load_events(s: Session, case_id: str, as_of: str | None = None) -> list[Event]:
    q = select(Event).where(Event.case_id == case_id)
    if as_of:
        q = q.where(Event.recorded_at <= as_of)
    return list(s.execute(q.order_by(Event.seq)).scalars())


def verify_chain(s: Session, case_id: str) -> dict:
    prev = GENESIS
    events = load_events(s, case_id)
    for ev in events:
        expected = _digest(prev, ev.case_id, ev.seq, ev.type, ev.epistemic_type, ev.payload,
                           ev.actor, ev.valid_time, ev.recorded_at)
        if ev.prev_hash != prev or ev.hash != expected:
            return {"ok": False, "broken_at_seq": ev.seq}
        prev = ev.hash
    return {"ok": True, "events": len(events), "head": prev}


def event_count(s: Session, case_id: str) -> int:
    return s.execute(select(func.count()).select_from(Event).where(Event.case_id == case_id)).scalar_one()


def to_dict(ev: Event) -> dict:
    return {
        "seq": ev.seq, "type": ev.type, "epistemic_type": ev.epistemic_type, "payload": ev.payload,
        "actor": ev.actor, "valid_time": ev.valid_time, "recorded_at": ev.recorded_at, "hash": ev.hash,
    }
