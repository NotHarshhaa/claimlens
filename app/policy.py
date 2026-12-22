"""Evaluate action boundaries from policy.yaml. Returns a verdict plus the reason, for the audit log."""
import math
from functools import lru_cache
from pathlib import Path

import yaml

POLICY_PATH = Path(__file__).with_name("policy.yaml")


@lru_cache
def policy() -> dict:
    return yaml.safe_load(POLICY_PATH.read_text())


def valid_money(value) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0)


def check_params(action_type: str, params: dict) -> str | None:
    """Why these params are unusable, or None. Limits only mean something when the money is a real number."""
    rule = policy()["actions"].get(action_type) or {}
    required = {"cost"} if "tier_by_cost" in rule else {"amount"} if action_type == "payment.release" else set()
    for name in ("cost", "amount"):
        if (name in params or name in required) and not valid_money(params.get(name)):
            return f"{action_type} needs a {name} that is a number, zero or more"
    return None


def evaluate_action(action_type: str, params: dict, context: dict) -> dict:
    """verdict: auto | needs_approval | forbidden."""
    pol = policy()
    if action_type.startswith("decision."):
        return {"verdict": "forbidden", "reason": "decisions are human-owned; use the decisions endpoint",
                "policy_version": pol["version"]}
    rule = pol["actions"].get(action_type)
    if rule is None:
        return {"verdict": "forbidden", "reason": f"{action_type} is not in the action catalogue",
                "policy_version": pol["version"]}
    out = {"policy_version": pol["version"]}
    if rule.get("auto"):
        return {**out, "verdict": "auto", "reason": "always allowed"}
    if "auto_if" in rule:
        c = rule["auto_if"]
        if (context.get("open_requests_same_kind", 0) <= c["max_open_requests_same_kind"]
                and context.get("requests_last_7d", 0) < c["max_requests_last_7d"]):
            return {**out, "verdict": "auto", "reason": "within automatic limits"}
        return {**out, "verdict": "needs_approval", "tier": rule["else_tier"], "reason": "over automatic limits"}
    if "tier_by_cost" in rule:
        cost = float(params.get("cost", 0))
        for band in rule["tier_by_cost"]:
            if band["max"] is None or cost < band["max"]:
                return {**out, "verdict": "needs_approval", "tier": band["tier"], "reason": f"cost {cost}"}
    return {**out, "verdict": "needs_approval", "tier": rule["tier"], "reason": "approval required",
            "requires_decision": rule.get("requires_decision")}


def can_approve(role: str, tier: int) -> bool:
    return role in policy()["tiers"].get(tier, [])


def can_decide(user: dict, kind: str, amount: float | None) -> tuple[bool, str]:
    pol = policy()["decisions"]
    if user.get("kind") != "human":
        return False, "automation cannot record coverage, liability, settlement or fraud decisions"
    if kind not in pol["kinds"]:
        return False, f"unknown decision kind {kind}"
    limits = pol["roles"][kind]
    if user["role"] not in limits:
        return False, f"role {user['role']} cannot record {kind} decisions"
    if amount is not None and not valid_money(amount):
        return False, "the amount must be a number, zero or more"
    if kind == "settlement" and amount is None:
        return False, "a settlement needs an amount, so it can be checked against your authority"
    limit = limits[user["role"]]
    if limit is not None and amount is not None and amount > limit:
        return False, f"amount {amount} is over this role's authority ({limit})"
    return True, "ok"
