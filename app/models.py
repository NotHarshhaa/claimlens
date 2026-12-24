"""Tables. The event log is the system of record; everything else is a working table."""
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Case(Base):
    __tablename__ = "cases"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    claim_number: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CaseVisitor(Base):
    """In the public demo, the visitor a claim belongs to. Not used otherwise."""

    __tablename__ = "case_visitors"
    case_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    visitor: Mapped[str] = mapped_column(String(32), index=True)


class Event(Base):
    """Append-only, hash-chained case event. Never updated or deleted."""

    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("case_id", "seq"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(String(40), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(64))
    # RECORDED_FACT | AI_INFERENCE | USER_INPUT | AUTOMATED_ACTION | HUMAN_DECISION
    epistemic_type: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(128))
    valid_time: Mapped[str | None] = mapped_column(String(40), nullable=True)  # when it happened in the world
    recorded_at: Mapped[str] = mapped_column(String(40))  # when we learned it (ISO, UTC)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class EvidenceVersion(Base):
    """Immutable evidence file. Corrections are new rows that point at what they supersede."""

    __tablename__ = "evidence_versions"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(40), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    filename: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size: Mapped[int] = mapped_column(Integer)
    path: Mapped[str] = mapped_column(Text)
    source_system: Mapped[str] = mapped_column(String(64), default="upload")
    source_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    supersedes_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    duplicate_of_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AiCache(Base):
    """Model results keyed by (file hash, prompt version, model): re-runs cost nothing."""

    __tablename__ = "ai_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    model: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Job(Base):
    """Job queue and outbox in one table. Claimed with SELECT ... FOR UPDATE SKIP LOCKED on PostgreSQL."""

    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32))
    case_id: Mapped[str] = mapped_column(String(40), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)  # queued|running|done|dead
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)


class ActionExecution(Base):
    """Action gateway ledger: one row per idempotency key, so an external effect happens once."""

    __tablename__ = "action_executions"
    idempotency_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    action_id: Mapped[str] = mapped_column(String(40), index=True)
    case_id: Mapped[str] = mapped_column(String(40), index=True)
    action_type: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|succeeded|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    external_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ActionIndex(Base):
    """Lookup index mapping action_id -> case_id so lookups avoid scanning action.proposed events."""

    __tablename__ = "action_index"
    action_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(40), index=True)


class MockDelivery(Base):
    """What the simulated external systems actually received (to prove no duplicates)."""

    __tablename__ = "mock_deliveries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    system: Mapped[str] = mapped_column(String(32))
    idempotency_key: Mapped[str] = mapped_column(String(64), index=True)
    body: Mapped[dict] = mapped_column(JSON)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FaultInjection(Base):
    """Make a mock system fail the next N calls, to demo partial-failure recovery."""

    __tablename__ = "fault_injection"
    system: Mapped[str] = mapped_column(String(32), primary_key=True)
    remaining_failures: Mapped[int] = mapped_column(Integer, default=0)
    # "error": fail before doing anything. "lost_response": do the work, then fail to answer.
    mode: Mapped[str] = mapped_column(String(16), default="error")
