"""Competing hypotheses: several explanations of the claim are kept open side by side.

Each hypothesis is weighed against the case's current facts by plain rules. An assessment says that a piece
of evidence supports or weakens a hypothesis, with a reason and a citation. The result is a support label,
never a probability, and never a decision: a hypothesis is a working explanation for the adjuster to test.
"Fraud" is not a hypothesis here; only SIU decides fraud.
"""
from datetime import timedelta

from .projection import current_facts, photo_damage
from .rules import _dt, _km, damaged_parts, is_property

_COMMON = [
    {"id": "H1", "title": "As reported",
     "statement": "The loss happened as reported, and all the claimed damage comes from it."},
    {"id": "H2", "title": "Pre-existing damage",
     "statement": "Some of the damage was already there before the reported loss."},
    {"id": "H3", "title": "Repair scope overstated",
     "statement": "The estimate or invoice includes work this loss did not cause."},
]
TEMPLATES = {
    "motor_collision": [
        {**_COMMON[0], "statement": "A rear-end collision at the reported time and place caused all the claimed damage."},
        _COMMON[1], _COMMON[2]],
    "property_fire": [{**_COMMON[0], "statement": "A fire at the reported time and address caused all the claimed damage."}, _COMMON[1], _COMMON[2]],
    "property_flood": [{**_COMMON[0], "statement": "Flood water at the reported time and address caused all the claimed damage."}, _COMMON[1], _COMMON[2]],
    "property_theft": [{**_COMMON[0], "statement": "A break-in at the reported time and address caused all the claimed loss."}, _COMMON[1], _COMMON[2]],
    "property_structural": [{**_COMMON[0], "statement": "A sudden event at the reported time caused all the claimed structural damage."}, _COMMON[1], _COMMON[2]],
}

# Which hypotheses an action can help tell apart. Used by the next-best-action ranking.
TESTS = {
    ("request_evidence", "video_metadata"): ["H1", "H2"],
    ("request_evidence", "photo"): ["H1", "H2"],
    ("request_evidence", "witness_statement"): ["H1"],
    ("request_evidence", "estimate"): ["H3"],
    ("request_evidence", "invoice"): ["H3"],
    ("order_expert_inspection", None): ["H2", "H3"],
}

LEVELS = ["untested", "contradicted", "contested", "some_support", "strong_support"]


def tests_of(action_type: str, params: dict) -> list[str]:
    return TESTS.get((action_type, params.get("kind")), TESTS.get((action_type, None), []))


def _a(hid, effect, evidence_id, reason, weight=1):
    return {"hypothesis": hid, "effect": effect, "evidence_id": evidence_id, "reason": reason, "weight": weight}


def _rel(t, loss) -> str:
    mins = round(abs((t - loss).total_seconds()) / 60)
    side = "before" if t < loss else "after"
    return f"less than a minute {side}" if mins < 1 else f"{mins} min {side}"


def _minutes(hhmm: str, loss) -> int | None:
    try:
        h, m = map(int, str(hhmm).split(":"))
    except ValueError:
        return None
    return abs((h * 60 + m) - (loss.hour * 60 + loss.minute))


def _assessments(st: dict) -> list[dict]:
    case = st["case"]
    loss, loss_gps = _dt(case.get("loss_time")), case.get("loss_gps")
    kind = {e["evidence_id"]: e["kind"] for e in st["evidence"].values()}
    out: list[dict] = []
    seen = photo_damage(st)

    for f in current_facts(st, "capture_time"):
        t, e = _dt(f["value"]), f["evidence_id"]
        if not (loss and t):
            continue
        if t < loss - timedelta(hours=1):
            days = (loss - t).days
            when = f"{days} day{'s' * (days != 1)} before" if days else f"{int((loss - t).seconds / 3600)} h before"
            if e in seen and not seen[e]["value"]:
                continue  # the AI looked and saw no damage, so an early photo says nothing about earlier damage
            parts = " and ".join(p.replace("_", " ") for p in seen[e]["value"]) if e in seen else ""
            out.append(_a("H2", "supports", e, f"Photo taken {when} the reported loss" + (f" shows {parts} damage" if parts else "")))
            out.append(_a("H1", "weakens", e, f"Photo of {parts + ' damage' if parts else 'the damage'} taken {when} the reported loss"))
        elif t <= loss + timedelta(hours=24):
            out.append(_a("H1", "supports", e, f"Photo taken {_rel(t, loss)} the reported loss"))

    for f in current_facts(st, "video_creation_time"):
        t, e = _dt(f["value"]), f["evidence_id"]
        if loss and t:
            gap = abs(t - loss)
            if gap <= timedelta(minutes=15):
                out.append(_a("H1", "supports", e, f"Dashcam recording starts at {t:%H:%M}, {_rel(t, loss)} the "
                              "reported loss", weight=2))
            elif gap > timedelta(hours=2):
                out.append(_a("H1", "weakens", e, "Dashcam recording is far from the reported loss time", weight=2))

    if loss_gps:
        for f in current_facts(st, "gps"):
            d = _km(loss_gps, f["value"])
            if d > 5:
                out.append(_a("H1", "weakens", f["evidence_id"], f"Recorded {d:.1f} km from the reported location"))
            elif kind.get(f["evidence_id"]) == "video_metadata":
                out.append(_a("H1", "supports", f["evidence_id"], "Dashcam was at the reported location"))

    if loss:
        for f in current_facts(st, "event_time"):
            m = _minutes(f["value"], loss)
            if m is not None and m <= 15:
                out.append(_a("H1", "supports", f["evidence_id"], f"Witness puts the event at {f['value']}"))
            elif m is not None and m > 60:
                out.append(_a("H1", "weakens", f["evidence_id"], f"Witness puts the event at {f['value']}"))
    for f in [] if is_property(case) else current_facts(st, "impact_direction"):
        reported_rear = "behind" in str(case.get("description", "")).lower() or "rear" in str(case.get("description", "")).lower()
        if reported_rear:
            effect = "supports" if f["value"] == "rear" else "weakens"
            out.append(_a("H1", effect, f["evidence_id"], f"Witness describes a {f['value']} impact"))

    for f in current_facts(st, "editing_software"):
        out.append(_a("H1", "weakens", f["evidence_id"], f"Photo metadata names editing software ({f['value']})"))

    for f in current_facts(st, "expert_pre_existing_parts"):
        if f["value"]:
            out.append(_a("H2", "supports", f["evidence_id"], "Expert finds pre-existing damage to "
                          + ", ".join(p.replace("_", " ") for p in f["value"]), weight=2))
    for f in current_facts(st, "expert_consistent_with_loss"):
        if f["value"]:
            out.append(_a("H1", "supports", f["evidence_id"], f"Expert finds the claimed {'' if is_property(case) else 'rear '}damage consistent with the loss", weight=2))
        else:
            out.append(_a("H1", "weakens", f["evidence_id"], "Expert finds the claimed damage not consistent with the loss", weight=2))
    for f, who in [(f, who) for who in ("Police", "Fire") for f in current_facts(st, f"{who.lower()}_incident_date")]:
        d = _dt(f["value"])
        if loss and d:
            if d.date() == loss.date():
                out.append(_a("H1", "supports", f["evidence_id"], f"{who} report gives the same {'incident' if is_property(case) else 'accident'} date"))
            else:
                out.append(_a("H1", "weakens", f["evidence_id"], f"{who} report gives a different date ({f['value']})"))

    for doc in ("estimate", "invoice"):
        for f in current_facts(st, f"{doc}_date"):
            d = _dt(f["value"])
            if loss and d and d.date() < loss.date():
                out.append(_a("H2", "supports", f["evidence_id"], f"{doc.title()} was written before the reported loss ({f['value']})"))
                out.append(_a("H1", "weakens", f["evidence_id"], f"{doc.title()} was written before the reported loss ({f['value']})"))

    visible, _ = damaged_parts(st)
    for doc in ("estimate", "invoice"):
        totals = {f["evidence_id"]: f["value"] for f in current_facts(st, f"{doc}_total")}
        sums = {f["evidence_id"]: f["value"] for f in current_facts(st, f"{doc}_line_sum")}
        parts = {f["evidence_id"]: set(f["value"]) for f in current_facts(st, f"{doc}_parts")}
        for e, total in totals.items():
            problems = []
            if e in sums and abs(float(total) - float(sums[e])) > 0.01:
                diff = float(total) - float(sums[e])
                problems.append(f"total is {abs(diff):,.0f} {'more' if diff > 0 else 'less'} than its lines")
            extra = sorted(parts.get(e, set()) - visible) if visible else []
            if extra:
                problems.append(f"includes {', '.join(p.replace('_', ' ') for p in extra)} with no visible damage")
            if problems:
                out.append(_a("H3", "supports", e, f"{doc.title()}: " + "; ".join(problems)))
            elif visible and e in parts:
                out.append(_a("H3", "weakens", e, f"{doc.title()} adds up and matches the visible damage"))
    return out


def _level(items: list[dict]) -> str:
    s = sum(a["weight"] for a in items if a["effect"] == "supports")
    w = sum(a["weight"] for a in items if a["effect"] == "weakens")
    if not s and not w:
        return "untested"
    if w and not s:
        return "contradicted"
    if s and w:
        return "contested"
    return "strong_support" if s >= 3 else "some_support"


def _questions(hid: str, st: dict, items: list[dict]) -> list[str]:
    q = []
    kinds = {e["kind"] for e in st["evidence"].values() if e["status"] == "active"}
    if hid in ("H1", "H2") and any(a["hypothesis"] == "H2" and a["effect"] == "supports" for a in items):
        q.append("Do the early photos show this damage, or is the camera clock wrong?")
    if hid == "H1" and "video_metadata" not in kinds and not is_property(st["case"]):
        q.append("Is there dashcam or other timestamped footage of the collision?")
    if hid == "H3" and not ({"estimate", "invoice"} & kinds):
        q.append("No repair estimate or invoice yet.")
    if hid == "H1" and len({str(f["value"]) for f in current_facts(st, "weather")}) > 1:
        q.append("Witnesses disagree on the weather (does not favour any hypothesis yet).")
    return q


def assess(st: dict) -> dict[str, dict]:
    """Current view of every hypothesis for the case. Deterministic: same facts, same result."""
    items = _assessments(st)
    out = {}
    for h in TEMPLATES.get(st["case"].get("claim_type", ""), _COMMON):
        mine = [a for a in items if a["hypothesis"] == h["id"]]
        out[h["id"]] = {**h, "level": _level(mine), "assessments": mine,
                        "supports": sum(a["effect"] == "supports" for a in mine),
                        "weakens": sum(a["effect"] == "weakens" for a in mine),
                        "open_questions": _questions(h["id"], st, items)}
    return out


def changes(old: dict | None, new: dict) -> dict | None:
    """What changed between two views of one hypothesis, or None if nothing did."""
    sig = lambda h: {(a["effect"], a["evidence_id"], a["reason"]) for a in (h or {}).get("assessments", [])}
    before, after = sig(old), sig(new)
    if old and before == after and old.get("level") == new["level"] and old.get("open_questions") == new["open_questions"]:
        return None
    return {"from_level": (old or {}).get("level"), "to_level": new["level"],
            "added": [r for _, _, r in sorted(after - before)], "removed": [r for _, _, r in sorted(before - after)]}
