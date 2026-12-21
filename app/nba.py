"""Next-best action: rank remedies for open issues by value, urgency and redundancy, with reasons."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

from .projection import open_issues
from .rules import SEVERITY, _dt

# "failed" counts too: a failed action is resumed with its original idempotency key, never sent again as new.
IN_FLIGHT = {"proposed", "pending_approval", "approved", "executing", "executed", "failed"}
COST = {"request_evidence": 1, "run_analysis": 1, "order_expert_inspection": 4, "escalate_to_siu_review": 2}


def semantic_key(case_id: str, action_type: str, params: dict) -> str:
    """Same case, action and meaning -> same key. Used to stop duplicate requests."""
    core = {k: v for k, v in params.items() if k not in ("reason",)}
    raw = json.dumps([case_id, action_type, core], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def rank(case_id: str, st: dict, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    in_flight = {a["semantic_key"] for a in st["actions"].values() if a["status"] in IN_FLIGHT}
    loss = _dt(st["case"].get("loss_time"))
    deadline = loss + timedelta(days=int(st["case"].get("sla_days", 14))) if loss else None

    candidates: dict[str, dict] = {}
    for issue in open_issues(st):
        r = issue.get("remedy")
        if not r:
            continue
        key = semantic_key(case_id, r["action_type"], r["params"])
        c = candidates.setdefault(key, {"semantic_key": key, "action_type": r["action_type"],
                                        "params": r["params"], "addresses": [], "severity": 0})
        c["addresses"].append(issue["key"])
        c["severity"] = max(c["severity"], SEVERITY[issue["severity"]])

    ranked = []
    for key, c in candidates.items():
        if key in in_flight:
            continue  # already asked: never send the same request twice
        days_left = (deadline - now).days if deadline else 30
        urgency = 3 if days_left <= 3 else 2 if days_left <= 7 else 1
        score = 10 * c["severity"] + 5 * len(c["addresses"]) + 3 * urgency - 2 * COST.get(c["action_type"], 2)
        why = [f"addresses {', '.join(c['addresses'])}",
               f"highest severity {[k for k, v in SEVERITY.items() if v == c['severity']][0]}",
               (f"{days_left} days to case deadline" if days_left >= 0 else f"case deadline passed {-days_left} days ago")
               if deadline else "no deadline set"]
        ranked.append({**c, "score": score, "explanation": "; ".join(why)})
    return sorted(ranked, key=lambda x: -x["score"])
