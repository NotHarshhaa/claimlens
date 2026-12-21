"""Simulated external systems (comms hub, repair network, expert panel, payments) with fault injection.

Like real partner APIs, they accept an idempotency key: a repeated key returns the first result
instead of acting again.
"""
import uuid

from sqlalchemy import select

from .db import session_scope
from .models import FaultInjection, MockDelivery

SYSTEM_FOR_ACTION = {
    "request_evidence": "comms_hub",
    "notify_party": "comms_hub",
    "order_expert_inspection": "expert_panel",
    "run_analysis": "analysis",
    "escalate_to_siu_review": "siu_queue",
    "payment.release": "payments",
}


class ExternalError(Exception):
    pass


def call(system: str, idempotency_key: str, body: dict) -> str:
    """Runs in its own transaction: the partner keeps what it did even if our side rolls back."""
    with session_scope() as s:
        return _handle(s, system, idempotency_key, body)


def _handle(s, system: str, idempotency_key: str, body: dict) -> str:
    fault = s.get(FaultInjection, system)
    if fault and fault.remaining_failures > 0 and fault.mode == "error":
        fault.remaining_failures -= 1
        s.commit()
        raise ExternalError(f"{system}: simulated 503")
    existing = s.execute(select(MockDelivery).where(
        MockDelivery.system == system, MockDelivery.idempotency_key == idempotency_key)).scalar_one_or_none()
    if existing is None:
        existing = MockDelivery(system=system, idempotency_key=idempotency_key,
                                body={**body, "ref": f"{system[:3].upper()}-{uuid.uuid4().hex[:8]}"})
        s.add(existing)
        s.flush()
    if fault and fault.remaining_failures > 0 and fault.mode == "lost_response":
        fault.remaining_failures -= 1
        s.commit()
        raise ExternalError(f"{system}: timed out after accepting the request")
    return existing.body["ref"]
