"""Deterministic contradiction, gap and anomaly checks over the projected case state.

Each issue has a stable key, so re-running the rules after new evidence raises new issues and
resolves ones that no longer hold. Issues are inferences, never decisions.
"""
import logging
import math
import re
from datetime import datetime, timedelta

from .projection import current_facts, photo_damage

log = logging.getLogger("claimlens.rules")

SEVERITY = {"high": 3, "medium": 2, "low": 1}
REQUIRED_KINDS = {
    "motor_collision": ["photo", "estimate", "policy", "police_report"],
    "theft": ["police_report", "policy"],
    "property_damage": ["photo", "estimate", "policy"],
    "property_fire": ["photo", "estimate", "policy", "fire_report"],
    "property_flood": ["photo", "estimate", "policy"],
    "property_theft": ["police_report", "policy", "item_list"],
    "property_structural": ["photo", "estimate", "policy", "expert_report"],
}
# The event each property claim depends on. The policy record lists the events it covers.
EVENT = {"property_fire": "fire", "property_flood": "flood", "property_theft": "theft", "property_structural": "subsidence"}
OLD_VALUATION = timedelta(days=3 * 365)


def is_property(case: dict) -> bool:
    """Home and building claims. Everything else (motor collision, vehicle theft) is about a vehicle."""
    return str(case.get("claim_type", "")).startswith("property")


def _dt(v) -> datetime | None:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _km(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def _days(a: datetime, b: datetime) -> str:
    n = (b.date() - a.date()).days
    return f"{n} day{'s' * (n != 1)}"


def _money(v) -> float | None:
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


_POSTCODE = re.compile(r"\b([a-z]{1,2}\d[a-z\d]?)\s*(\d[a-z]{2})\b")


def _address(v) -> str:
    """One spelling per address: house number and postcode when both are there, else the words with short forms unified."""
    v = str(v).lower()
    code, number = _POSTCODE.search(v), re.search(r"\d+[a-z]?\b", v)
    if code and number and number.start() < code.start():
        return f"{number.group(0)} {code.group(1)}{code.group(2)}"
    short = {"road": "rd", "street": "st", "avenue": "ave", "lane": "ln"}
    return " ".join(short.get(w, w) for w in re.findall(r"[a-z0-9]+", v))


def _issue(key, type_, severity, title, evidence, remedy=None, **detail):
    return {"key": key, "type": type_, "severity": severity, "title": title,
            "evidence": evidence, "remedy": remedy, "detail": detail}


def damaged_parts(st: dict) -> tuple[set[str], dict[str, list[str]]]:
    """Parts seen damaged after the loss (assessor tags and photos), and parts seen damaged before it: part -> photo ids."""
    loss = _dt(st["case"].get("loss_time"))
    taken = {f["evidence_id"]: _dt(f["value"]) for f in current_facts(st, "capture_time")}
    after = {p for f in current_facts(st, "visible_damage_parts") for p in f["value"]}
    before: dict[str, list[str]] = {}
    for eid, seen in photo_damage(st).items():
        t = taken.get(eid)
        for part in seen["value"]:
            if loss and t and t < loss - timedelta(hours=1):
                before.setdefault(part, []).append(eid)
            else:
                after.add(part)
    return after, before


def _property(st: dict, loss: datetime | None) -> dict[str, dict]:
    """Checks that only make sense for a building or its contents: cover, value and address."""
    out: dict[str, dict] = {}
    event = EVENT.get(st["case"].get("claim_type"))
    ask = lambda kind, who, reason: {"action_type": "request_evidence",  # noqa: E731
                                     "params": {"kind": kind, "from": who, "reason": reason}}

    for f in current_facts(st, "policy_covers"):
        listed = {str(x).lower() for x in f["value"]} if isinstance(f["value"], list) else set()
        if event and listed and event not in listed:
            out[f"event:{f['evidence_id']}"] = _issue(
                f"event:{f['evidence_id']}", "contradiction.cross_system", "high",
                f"The policy record does not list {event} cover", [f["evidence_id"]],
                ask("policy", "policy_admin", f"confirm if {event} cover was added"), listed=sorted(listed))

    insured = {name: next(((_money(f["value"]), f["evidence_id"]) for f in current_facts(st, f"policy_{name}_sum_insured")
                           if _money(f["value"])), None) for name in ("buildings", "contents")}
    for name, field, what in (("buildings", "rebuild_cost", "rebuild cost"), ("contents", "contents_value", "value of the contents")):
        for f in current_facts(st, field):
            value = _money(f["value"])
            if insured[name] and value and value > insured[name][0]:
                limit, policy = insured[name]
                out[f"underinsured:{name}:{f['evidence_id']}"] = _issue(
                    f"underinsured:{name}:{f['evidence_id']}", "contradiction.quantum", "medium",
                    f"May be underinsured: the {what} is \u00a3{value:,.0f}, insured for \u00a3{limit:,.0f} "
                    f"({limit / value:.0%})", [f["evidence_id"], policy],
                    ask("policy", "policy_admin", "confirm the sum insured on the date of the loss"), value=value, insured=limit)
    for name, field, what in (("buildings", "estimate_total", "Estimate"), ("contents", "item_list_total", "Item list")):
        for f in current_facts(st, field):
            value = _money(f["value"])
            if insured[name] and value and value > insured[name][0]:
                limit, policy = insured[name]
                out[f"over-limit:{f['evidence_id']}"] = _issue(
                    f"over-limit:{f['evidence_id']}", "contradiction.quantum", "high",
                    f"{what} is \u00a3{value:,.0f}, more than the {name} sum insured of \u00a3{limit:,.0f}", [f["evidence_id"], policy],
                    ask("policy", "policy_admin", "confirm the sum insured on the date of the loss"), value=value, insured=limit)

    for f in current_facts(st, "valuation_date"):
        d = _dt(f["value"])
        if loss and d and loss - d > OLD_VALUATION:
            out[f"old-valuation:{f['evidence_id']}"] = _issue(
                f"old-valuation:{f['evidence_id']}", "contradiction.temporal", "medium",
                f"Property valuation is {(loss - d).days // 365} years older than the loss", [f["evidence_id"]],
                ask("valuation", "valuer", "a valuation closer to the date of the loss"), valuation_date=f["value"])

    for p in current_facts(st, "policy_property_address"):
        for f in current_facts(st, "property_address"):
            if _address(f["value"]) != _address(p["value"]):
                kind = st["evidence"].get(f["evidence_id"], {}).get("kind", "document")
                out[f"address:{f['evidence_id']}"] = _issue(
                    f"address:{f['evidence_id']}", "contradiction.cross_system", "high",
                    f"Address on the {kind.replace('_', ' ')} does not match the insured property", [f["evidence_id"], p["evidence_id"]],
                    ask(kind, SOURCE.get(kind, "claimant"), f"{kind.replace('_', ' ')} for {p['value']}"),
                    found=f["value"], policy=p["value"])
    return out


# Who to ask for each kind of evidence. Anything else comes from the claimant.
SOURCE = {"policy": "policy_admin", "estimate": "repairer", "police_report": "police", "fire_report": "fire service",
          "expert_report": "assessor", "valuation": "valuer"}


def _check_reading(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    """Files that could not be read, or only in part. Nothing about them has been checked, so a person must look."""
    for ev in st["evidence"].values():
        if ev["status"] != "active" or not ev.get("read_problems"):
            continue
        eid, kind = ev["evidence_id"], ev["kind"]
        bad = bool(ev.get("unreadable"))
        out[f"unread:{eid}"] = _issue(
            f"unread:{eid}", "attention.unread", "high" if bad else "medium",
            f"{ev['filename']} could not be read: a person needs to check it" if bad
            else f"{ev['filename']} was only partly read: a person needs to check it", [eid],
            {"action_type": "request_evidence", "params": {"kind": kind, "from": SOURCE.get(kind, "claimant"),
             "reason": f"a clear, readable copy of {ev['filename']}"}} if bad and not ev.get("can_retry") else None,
            problems=ev["read_problems"])


def _check_unconfirmed(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    """Values read from a scan or by the AI. They are used at once, but a person should compare them with the file."""
    count: dict[str, int] = {}
    for f in current_facts(st):
        if f.get("unconfirmed"):
            count[f["evidence_id"]] = count.get(f["evidence_id"], 0) + 1
    for eid, n in count.items():
        ev = st["evidence"][eid]
        if not ev.get("read_problems"):  # else the file is already waiting for a person
            out[f"confirm:{eid}"] = _issue(
                f"confirm:{eid}", "attention.unconfirmed", "medium",
                f"{n} value{'s' * (n != 1)} read from {ev['filename']} need{'s' * (n == 1)} a person to confirm", [eid], count=n)


def _check_orders_to_ai(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    for eid, e in st["evidence"].items():
        if e["status"] == "active" and e.get("orders_to_ai"):
            key = f"ai-orders:{eid}"
            out[key] = _issue(key, "attention.ai_orders", "high", f"{e['filename']} contains instructions aimed at an AI. They were ignored: "
                              "check where the file came from", [eid], found=e["orders_to_ai"])


def _check_photo_dates(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    # Once dashcam data is here, asking for it again is useless: the photo's own date is what is left to check.
    has_dashcam = any(e["kind"] == "video_metadata" and e["status"] == "active" for e in st["evidence"].values())
    date_check = ({"kind": "photo", "from": "claimant", "reason": "original photo files, to check the camera date"}
                  if has_dashcam or is_property(case)
                  else {"kind": "video_metadata", "from": "claimant", "reason": "original dashcam or timestamped footage"})
    for f in current_facts(st, "capture_time"):
        t = _dt(f["value"])
        if loss and t and t < loss - timedelta(hours=1):
            out[f"temporal:{f['evidence_id']}"] = _issue(
                f"temporal:{f['evidence_id']}", "contradiction.temporal", "high",
                "Photo taken before the reported loss", [f["evidence_id"]],
                {"action_type": "request_evidence", "params": date_check},
                photo_time=f["value"], loss_time=case.get("loss_time"))


def _check_video_dates(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    for f in current_facts(st, "video_creation_time"):
        t = _dt(f["value"])
        if loss and t and abs(t - loss) > timedelta(hours=2):
            out[f"temporal-video:{f['evidence_id']}"] = _issue(
                f"temporal-video:{f['evidence_id']}", "contradiction.temporal", "high",
                "Video recorded far from the reported loss time", [f["evidence_id"]],
                video_time=f["value"], loss_time=case.get("loss_time"))


def _check_location(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    loss_gps = case.get("loss_gps")
    if loss_gps:
        for f in current_facts(st, "gps"):
            d = _km(loss_gps, f["value"])
            if d > 5:
                out[f"spatial:{f['evidence_id']}"] = _issue(
                    f"spatial:{f['evidence_id']}", "contradiction.spatial", "high",
                    f"Evidence location {d:.1f} km from the reported loss", [f["evidence_id"]],
                    {"action_type": "request_evidence", "params": {"kind": "witness_statement", "from": "claimant",
                     "reason": "confirm where the loss happened"}}, distance_km=round(d, 1))


def _check_totals(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    for kind in ("invoice", "estimate", "item_list"):
        totals = {f["evidence_id"]: f["value"] for f in current_facts(st, f"{kind}_total")}
        for f in current_facts(st, f"{kind}_line_sum"):
            total = totals.get(f["evidence_id"])
            if total is not None and abs(float(total) - float(f["value"])) > 0.01:
                out[f"arith:{f['evidence_id']}"] = _issue(
                    f"arith:{f['evidence_id']}", "contradiction.quantum", "medium",
                    f"{kind.replace('_', ' ').capitalize()} total does not match its lines", [f["evidence_id"]],
                    {"action_type": "request_evidence", "params": {
                        "kind": kind, "from": "claimant" if kind == "item_list" else "repairer", "reason": "corrected document"}}, stated_total=total, line_sum=f["value"])


def _check_damaged_parts(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    visible, before = damaged_parts(st)
    if visible:
        for f in current_facts(st, "estimate_parts"):
            extra = sorted(set(f["value"]) - visible)
            if extra:
                old = [p for p in extra if p in before]  # a photo from before the crash already shows this damage
                photos = sorted({e for p in old for e in before[p]})
                out[f"quantum-parts:{f['evidence_id']}"] = _issue(
                    f"quantum-parts:{f['evidence_id']}", "contradiction.quantum", "high" if old else "medium",
                    f"Estimate charges for {', '.join(p.replace('_', ' ') for p in old)} damage photographed before the "
                    f"{'loss' if is_property(case) else 'crash'}"
                    if old else "Estimate includes parts with no visible damage", [f["evidence_id"], *photos],
                    {"action_type": "request_evidence", "params": {"kind": "estimate", "from": "repairer",
                     "reason": f"justify or remove: {', '.join(extra)}"}}, parts=extra)


def _check_weather(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    weather = {}
    for f in current_facts(st, "weather"):
        weather.setdefault(str(f["value"]).lower(), []).append(f["evidence_id"])
    if len(weather) > 1:
        out["narrative:weather"] = _issue(
            "narrative:weather", "contradiction.narrative", "medium", "Accounts disagree on the weather",
            sorted({e for ids in weather.values() for e in ids}),
            {"action_type": "run_analysis", "params": {"analysis": "weather_lookup"}}, values=weather)


def _check_edited_photos(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    for f in current_facts(st, "editing_software"):
        out[f"anomaly-edit:{f['evidence_id']}"] = _issue(
            f"anomaly-edit:{f['evidence_id']}", "anomaly", "medium",
            "Photo metadata names editing software (an indicator, not a finding)", [f["evidence_id"]],
            software=f["value"])


def _check_duplicates(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    for ev in st["evidence"].values():
        if ev["status"] == "duplicate":
            out[f"duplicate:{ev['evidence_id']}"] = _issue(
                f"duplicate:{ev['evidence_id']}", "duplicate", "low",
                "Duplicate evidence (kept, not counted twice)", [ev["evidence_id"], ev["duplicate_of"]])
    for inf in st["inferences"]:
        if inf.get("field") == "near_duplicate_of" and st["evidence"].get(inf["evidence_id"], {}).get("status") == "active":
            out[f"near-dup:{inf['evidence_id']}"] = _issue(
                f"near-dup:{inf['evidence_id']}", "duplicate", "low", "Photo looks like another photo in the case",
                [inf["evidence_id"], inf["value"]], distance=inf.get("distance"))


def _check_policy_dates(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    for f in current_facts(st, "policy_start"):
        ends = [g["value"] for g in current_facts(st, "policy_end") if g["evidence_id"] == f["evidence_id"]]
        start, end = _dt(f["value"]), _dt(ends[0]) if ends else None
        if end and len(str(ends[0])) == 10:
            end += timedelta(days=1, seconds=-1)  # a date with no time covers that whole day
        if loss and start and end and not (start <= loss <= end):
            out[f"policy-dates:{f['evidence_id']}"] = _issue(
                f"policy-dates:{f['evidence_id']}", "contradiction.cross_system", "high",
                "Loss date outside the policy period: cover " + (
                    f"ended {_days(end, loss)} before the loss" if loss > end else f"started {_days(loss, start)} after the loss"),
                [f["evidence_id"]],
                {"action_type": "request_evidence", "params": {"kind": "policy", "from": "policy_admin",
                 "reason": "confirm the dates the cover was active, and any changes to the policy"}}, start=f["value"], end=ends[0])


def _check_policy_wording(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    if loss and not any(k.startswith("policy-dates:") for k in out):  # else the policy itself is the problem
        for f in current_facts(st, "wording_period"):
            start, end = map(_dt, f["value"])
            if not (start.date() <= loss.date() <= end.date()):
                out[f"old-wording:{f['evidence_id']}"] = _issue(
                    f"old-wording:{f['evidence_id']}", "contradiction.temporal", "medium",
                    "Policy wording is for a different policy period than the loss", [f["evidence_id"]],
                    {"action_type": "request_evidence", "params": {"kind": "policy_wording", "from": "policy_admin",
                     "reason": f"the wording that applied on {loss.date()}"}}, period=f["value"])


def _check_document_dates(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    for kind, field in (("estimate", "estimate_date"), ("invoice", "invoice_date"), ("expert_report", "expert_inspection_date")):
        for f in current_facts(st, field):
            d = _dt(f["value"])
            if loss and d and d.date() < loss.date():
                out[f"old-document:{f['evidence_id']}"] = _issue(
                    f"old-document:{f['evidence_id']}", "contradiction.temporal", "high",
                    f"{kind.replace('_', ' ').capitalize()} is dated {_days(d, loss)} before the loss", [f["evidence_id"]],
                    {"action_type": "request_evidence", "params": {"kind": kind, "from": "assessor" if kind == "expert_report"
                     else "repairer", "reason": "a document made after the loss"}}, document_date=f["value"])


def _check_policy_number(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    for f in current_facts(st, "policy_policy_number"):
        plain = [re.sub(r"[\s-]", "", str(v)).upper() for v in (f["value"], case.get("policy_number") or "")]
        if plain[1] and plain[0] != plain[1]:
            out[f"policy-number:{f['evidence_id']}"] = _issue(
                f"policy-number:{f['evidence_id']}", "contradiction.cross_system", "high",
                "Policy number on the claim does not match the policy record", [f["evidence_id"]],
                {"action_type": "request_evidence", "params": {"kind": "policy", "from": "policy_admin",
                 "reason": f"claim says {case['policy_number']}, record says {f['value']}"}},
                claim=case["policy_number"], policy=f["value"])


def _check_report_dates(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    for f, who in [(f, who) for who in ("police", "fire") for f in current_facts(st, f"{who}_incident_date")]:
        d = _dt(f["value"])
        if loss and d and d.date() != loss.date():
            word = "incident" if is_property(case) else "accident"
            out[f"report-date:{f['evidence_id']}"] = _issue(
                f"report-date:{f['evidence_id']}", "contradiction.temporal", "high",
                f"{who.capitalize()} report gives a different {word} date than the claim form", [f["evidence_id"]],
                {"action_type": "request_evidence", "params": {"kind": "date_clarification", "from": "claimant",
                 "reason": f"claim says {loss.date()}, {who} report says {d.date()}"}},
                report_date=f["value"], claim_date=str(loss.date()))


def _check_property_cover(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    if is_property(case):
        out.update(_property(st, loss))


def _check_vehicle_registration(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    policy_regs = {f["evidence_id"]: str(f["value"]).replace(" ", "").upper()
                   for f in current_facts(st, "policy_vehicle_registration")}
    for f in current_facts(st, "vehicles_mentioned"):  # a report can name every vehicle involved
        if policy_regs and not {str(v).replace(" ", "").upper() for v in f["value"]} & set(policy_regs.values()):
            out[f"vehicle-reg:{f['evidence_id']}"] = _issue(
                f"vehicle-reg:{f['evidence_id']}", "contradiction.cross_system", "medium",
                "None of the vehicles in the report is the one on the policy", [f["evidence_id"]],
                found=f["value"], policy=sorted(policy_regs.values()))
    for f in current_facts(st, "vehicle_registration"):
        reg = str(f["value"]).replace(" ", "").upper()
        if policy_regs and reg not in policy_regs.values():
            kind = st["evidence"].get(f["evidence_id"], {}).get("kind", "document")
            out[f"vehicle-reg:{f['evidence_id']}"] = _issue(
                f"vehicle-reg:{f['evidence_id']}", "contradiction.cross_system", "medium",
                f"Vehicle registration on the {kind.replace('_', ' ')} does not match the policy", [f["evidence_id"]],
                {"action_type": "request_evidence", "params": {"kind": kind, "from": "repairer" if kind == "invoice"
                 else "claimant", "reason": f"registration {f['value']} is not the policy vehicle"}},
                found=f["value"], policy=sorted(policy_regs.values()))


def _check_missing_evidence(st: dict, case: dict, loss: datetime | None, out: dict) -> None:
    # A file nobody could read has not delivered what it was sent for, so it does not fill the gap.
    active_kinds = {e["kind"] for e in st["evidence"].values() if e["status"] == "active" and not e.get("unreadable")}
    for kind in REQUIRED_KINDS.get(case.get("claim_type", ""), []):
        if kind not in active_kinds:
            out[f"gap:{kind}"] = _issue(
                f"gap:{kind}", "gap.missing_required", "medium", f"Missing required evidence: {kind.replace('_', ' ')}", [],
                {"action_type": "request_evidence", "params": {"kind": kind, "from": SOURCE.get(kind, "claimant"),
                 "reason": "required for this claim type"}})


CHECKS = [_check_reading, _check_unconfirmed, _check_orders_to_ai, _check_photo_dates, _check_video_dates, _check_location, _check_totals, _check_damaged_parts,
          _check_weather, _check_edited_photos, _check_duplicates, _check_policy_dates, _check_policy_wording,
          _check_document_dates, _check_policy_number, _check_report_dates, _check_property_cover,
          _check_vehicle_registration, _check_missing_evidence]


def check_failed(name: str) -> dict[str, dict]:
    """The finding to show when a check breaks: its result is unknown, which is not the same as 'nothing found'."""
    key = f"check-failed:{name}"
    return {key: _issue(key, "attention.check_failed", "high",
                        f"The {name.replace('_', ' ')} check could not run, so its result is unknown", [])}


def evaluate(st: dict) -> dict[str, dict]:
    """Run every check on its own. One that breaks is reported as an issue and never stops the others."""
    case = st["case"]
    out: dict[str, dict] = {}
    loss = _dt(case.get("loss_time"))
    for check in CHECKS:
        try:
            check(st, case, loss, out)
        except Exception:
            name = check.__name__.removeprefix("_check_")
            log.exception("check %s failed", name)
            out.update(check_failed(name))
    unsure = {f["evidence_id"] for f in current_facts(st) if f.get("unconfirmed")}
    for issue in out.values():
        if issue["type"].startswith("contradiction") and unsure & set(issue["evidence"]):
            issue["detail"]["unconfirmed"] = True  # it may be a misreading, so say so next to the finding
    return out
