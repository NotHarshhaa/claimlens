"""The daily work queue: which claims need a person now, what to do on each, why, and by when.

`summarise` turns a case's state into to-dos and waits, with no clock and no user in it, so it is kept until the case
changes. `place` adds both. Order is by due time, never by a hidden score, and every entry says why it is where it is.
"""
import logging
import re
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import nba, policy
from .auth import USERS
from .models import Event
from .projection import answered, current_facts, open_issues, project

log = logging.getLogger("claimlens.workqueue")
WORKERS = ("adjuster", "senior_adjuster", "siu")
CHASE_DAYS = 3  # a request with no answer after this many days needs a reminder
SOON_DAYS = 3
_REFUSED = re.compile(r"\b(reject|declin|den(y|ied)|refus|repudiat|void|not covered)", re.I)
_BUT_NOT = re.compile(r"\b(not|never|no|without|part(ly|ial(ly)?)?|\w+n['\u2019]t)\b", re.I)


def _plain(word) -> str:
    return {"policy_admin": "the policy team"}.get(str(word), str(word or "").replace("_", " "))


def _action_words(action_type: str, params: dict) -> str:
    if action_type == "request_evidence":
        return f"Request {_plain(params.get('kind'))} from {_plain(params.get('from') or 'the claimant')}"
    return {"run_analysis": f"Run {_plain(params.get('analysis') or 'the analysis')}", "order_expert_inspection": "Order an expert inspection",
            "escalate_to_siu_review": "Refer to SIU for review", "notify_party": f"Notify {_plain(params.get('to') or 'the party')}",
            "payment.release": f"Pay £{params.get('amount')}"}.get(action_type, _plain(action_type))


def _refuses(outcome: str) -> bool:
    """Whether free text refuses cover. "Not declined" and "partly declined" do not, and when in doubt the claim stays open."""
    return any((m := _REFUSED.search(part)) and not _BUT_NOT.search(part[:m.start()]) for part in re.split(r"[.,;:]", outcome))


def is_decided(st: dict) -> bool:
    """A person settled the claim, or decided it is not covered. Nothing else ends the investigation."""
    cover = [d for d in st["decisions"] if d["kind"] == "coverage"]
    return any(d["kind"] == "settlement" for d in st["decisions"]) or bool(cover and _refuses(cover[-1]["outcome"]))  # the latest one counts


def summarise(case_id: str, st: dict) -> dict:
    """To-dos in the order to do them. `who` is "owner" (whoever has the case), a tier's approvers, or "siu"."""
    todos: list[dict] = []
    waits: list[dict] = []
    decided = is_decided(st)

    def todo(kind: str, text: str, who: str = "owner", **more) -> None:
        todos.append({"kind": kind, "text": text, "who": who, **more})

    actions = list(st["actions"].values())
    for a in actions:
        if a["status"] == "failed":
            todo("failed", f"{_action_words(a['action_type'], a['params'])}: failed after retries, resume it", urgent=True, action_id=a["action_id"])
    if st["checks_failed"]:
        todo("checks", "The checks did not finish, so findings may be out of date", urgent=True)
    for r in st["review_required"]:
        d = next((d for d in st["decisions"] if d["decision_id"] == r["decision_id"]), None)
        # A later decision of the same kind means a person has looked at it again.
        if d and not any(n["kind"] == d["kind"] and n["seq"] > r["seq"] for n in st["decisions"]):
            name = st["evidence"].get(r["evidence_id"], {}).get("filename", "a file")
            text = f"Review the {d['kind']} decision: {name} it relied on was replaced"
            if not any(t["text"] == text for t in todos):
                todo("review", text, urgent=True)
    for a in actions:
        if a["status"] == "pending_approval":
            todo("approval", f"Approve or reject: {_action_words(a['action_type'], a['params'])}", who=f"tier{a['policy'].get('tier', 1)}",
                 action_id=a["action_id"], proposed_by=a["proposed_by"])

    active = [e for e in st["evidence"].values() if e["status"] == "active"]
    for e in active:
        if e.get("read_problems"):
            todo("read", f"Check {e['filename']}: {'it could not be read' if e.get('unreadable') else 'only partly read'}")
    flagged = {e["evidence_id"] for e in active if e.get("read_problems")}
    for eid in dict.fromkeys(f["evidence_id"] for f in current_facts(st) if f.get("unconfirmed") and f["evidence_id"] not in flagged):
        todo("confirm", f"Confirm the values read from {st['evidence'][eid]['filename']}")

    referral = max((a["seq"] for a in actions if a["action_type"] == "escalate_to_siu_review" and a["status"] == "executed"), default=None)
    if referral is not None and not any(d["kind"] == "fraud" and d["seq"] > referral for d in st["decisions"]):
        todo("fraud", "Review the fraud referral and record a fraud decision", who="siu")

    open_now = open_issues(st)
    if not decided:
        asks = {s: {nba.semantic_key(case_id, i["remedy"]["action_type"], i["remedy"]["params"]) for i in st["issues"].values()
                    if i.get("remedy") and i["status"] == s} for s in ("open", "resolved")}
        moot = asks["resolved"] - asks["open"]  # the problem behind the request went away some other way
        for a in actions:
            if a["status"] in ("approved", "executing"):
                waits.append({"text": f"{_action_words(a['action_type'], a['params'])}: being sent"})
            elif a["status"] == "executed" and a["action_type"] == "order_expert_inspection" and not answered(st, a, "expert_report"):
                waits.append({"text": "Waiting for the expert report", "since": a["updated_at"]})
            elif a["status"] == "executed" and a["action_type"] == "request_evidence" and not answered(st, a) and a["semantic_key"] not in moot:
                sent = [r for r in actions if r["action_type"] == "notify_party" and r["params"].get("request") == a["action_id"]
                        and r["status"] not in ("rejected", "failed")]
                waits.append({"text": f"Waiting for {_plain(a['params'].get('kind'))} from {_plain(a['params'].get('from') or 'the claimant')}",
                              "since": max([a["updated_at"], *(r["updated_at"] for r in sent)]), "asked": a["updated_at"],
                              "reminders": len(sent), "action_id": a["action_id"]})
        ranked = nba.rank(case_id, st)
        if ranked:
            more = f" (+{len(ranked) - 1} more)" if len(ranked) > 1 else ""
            todo("next", _action_words(ranked[0]["action_type"], ranked[0]["params"]) + more)
        elif not st["agents"]:
            waits.append({"text": "The first checks are still running"})
        elif not todos and not waits:
            n = sum(i["type"].startswith("contradiction") for i in open_now)
            todo("decide", "Ready for a decision" + (f": weigh {n} open contradiction{'s' * (n > 1)}" if n else ""))

    deadline = nba.deadline(st)
    return {"claim_number": st["case"].get("claim_number"), "claim_type": st["case"].get("claim_type"), "owner": st["owner"],
            "due": deadline.isoformat() if deadline and not decided else None, "decided": decided, "todos": todos, "waits": waits,
            "high": sum(i["severity"] == "high" for i in open_now), "contradictions": sum(i["type"].startswith("contradiction") for i in open_now),
            "gaps": sum(i["type"].startswith("gap") for i in open_now)}


def _age_days(iso: str, now: datetime) -> int:
    return (now - datetime.fromisoformat(iso).astimezone(timezone.utc).replace(tzinfo=None)).days


def _can(todo: dict, user: dict) -> bool:
    if todo["who"].startswith("tier"):
        return policy.can_approve(user["role"], int(todo["who"][4:])) and todo["proposed_by"] != user["id"]
    return user["role"] in (("siu",) if todo["who"] == "siu" else WORKERS)


def place(case_id: str, summary: dict, user: dict, now: datetime) -> dict:
    """One claim as this person sees it now: `status` is todo, waiting or done; `mine` says whether it is on their list."""
    owner = summary["owner"]
    todos, waits = list(summary["todos"]), []
    for w in summary["waits"]:
        days = _age_days(w["since"], now) if w.get("since") else 0
        if w.get("action_id") and days >= CHASE_DAYS:
            asked = _age_days(w["asked"], now)
            again = f", {w['reminders']} reminder{'s' * (w['reminders'] > 1)} sent" if w["reminders"] else ""
            todos.append({"kind": "chase", "who": "owner", "action_id": w["action_id"], "soon": True,
                          "text": f"{w['text'].replace('Waiting for', 'Chase')}: asked {asked} days ago{again}"})
        else:
            waits.append({**w, "days": days})
    todos = [{**t, "yours": _can(t, user)} for t in todos]
    # Approvals and referrals go to whoever can do them. The rest is for the person who has the case.
    mine = [t for t in todos if t["yours"] and (owner == user["id"] or t["who"] != "owner")]
    doable = [t for t in todos if t["yours"]] if user["role"] in WORKERS else todos
    status = "todo" if doable else "waiting" if todos or waits else "done" if summary["decided"] else "waiting"

    left = (datetime.fromisoformat(summary["due"]) - now).total_seconds() / 86400 if summary["due"] else None
    first = any(t.get("urgent") for t in todos) or (left is not None and left < 0)  # failed or overdue: ahead of everything
    if first or (left is not None and left < 1):
        urgency = "now"
    elif (left is not None and left <= SOON_DAYS) or any(t.get("soon") for t in todos):
        urgency = "soon"
    else:
        urgency = "later"
    why = []
    if left is not None:
        days = int(abs(left))
        why.append((f"{days} day{'s' * (days != 1)} overdue" if days else "overdue") if left < 0 else
                   "due within a day" if left < 1 else f"due in {days} day{'s' * (days != 1)}")
    if summary["contradictions"] and not summary["decided"]:
        why.append(f"{summary['contradictions']} contradiction{'s' * (summary['contradictions'] > 1)}")
    if summary["gaps"] and not summary["decided"]:
        why.append(f"{summary['gaps']} missing")
    return {"case_id": case_id, **{k: summary[k] for k in ("claim_number", "claim_type", "owner", "due", "decided", "high")},
            "owner_name": USERS.get(owner, {}).get("name", owner) if owner else None, "status": status,
            "urgency": urgency, "first": first, "why": why, "todos": todos, "waits": waits, "mine": owner == user["id"] or bool(mine)}


_ORDER = {"todo": 0, "waiting": 1, "done": 2}
_URGENCY = {"now": 0, "soon": 1, "later": 2}
_kept: dict[str, tuple[int, dict]] = {}  # case id -> (last event it was built from, summary)


def summaries(s: Session) -> dict[str, dict]:
    """Every claim's summary. Only claims with new events are worked out again."""
    last = dict(s.execute(select(Event.case_id, func.max(Event.seq)).group_by(Event.case_id)).all())
    stale = [c for c, seq in last.items() if _kept.get(c, (0,))[0] != seq]
    for n in range(0, len(stale), 50):
        logs: dict[str, list] = {}
        for ev in s.execute(select(Event).where(Event.case_id.in_(stale[n:n + 50])).order_by(Event.case_id, Event.seq)).scalars():
            logs.setdefault(ev.case_id, []).append(ev)
        for case_id, events in logs.items():
            st = project(events)
            try:
                summary = summarise(case_id, st)
            except Exception:  # one odd claim must not take the list away from everyone
                log.exception("could not summarise %s", case_id)
                summary = {"claim_number": st["case"].get("claim_number"), "claim_type": st["case"].get("claim_type"), "owner": st["owner"],
                           "due": None, "decided": False, "waits": [], "high": 0, "contradictions": 0, "gaps": 0,
                           "todos": [{"kind": "broken", "text": "The app could not work out what this claim needs: open it and check", "who": "owner", "urgent": True}]}
            _kept[case_id] = (events[-1].seq, summary)
        s.expunge_all()  # read-only: do not hold every event in memory
    return {c: _kept[c][1] for c in last}


def build(s: Session, user: dict, scope: str = "mine", find: str = "", limit: int = 100, offset: int = 0,
          now: datetime | None = None, only: set[str] | None = None) -> dict:
    """`only` limits the list to these claims. None means all."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    every = [place(c, summary, user, now) for c, summary in summaries(s).items() if only is None or c in only]
    if find.strip():
        every = [e for e in every if find.strip().lower() in str(e["claim_number"]).lower()]
    scopes = {"mine": [e for e in every if e["mine"]], "unassigned": [e for e in every if not e["owner"] and e["status"] != "done"], "all": every}
    items = sorted(scopes[scope], key=lambda e: (0 if e["first"] else 1 if e["urgency"] == "now" else 2, _ORDER[e["status"]], _URGENCY[e["urgency"]], e["due"] or "9999", -e["high"], str(e["claim_number"])))
    offset = min(offset, max(len(items) - 1, 0) // limit * limit)  # the list may have shrunk since the page was opened
    return {"scope": scope, "offset": offset, "scopes": {k: len(v) for k, v in scopes.items()}, "total": len(items),
            "counts": {k: sum(e["status"] == k for e in items) for k in _ORDER},
            "overdue": sum(bool(e["due"]) and e["due"] < now.isoformat() for e in items), "items": items[offset:offset + limit]}


def owners() -> list[dict]:
    return [{"id": k, "name": u["name"]} for k, u in USERS.items() if u["kind"] == "human" and u["role"] in WORKERS]


def may_assign(user: dict, now_owner: str | None, to: str | None) -> str | None:
    """Why this person may not make this change, or None. Handlers move their own work; a senior adjuster moves anyone's."""
    if to is not None and to not in {o["id"] for o in owners()}:
        return "choose a person who works on claims"
    if user["role"] == "senior_adjuster" or now_owner == user["id"] or (now_owner is None and to == user["id"]):
        return None
    return "only a senior adjuster can give this case to someone else" if now_owner is None else \
        f"{USERS.get(now_owner, {}).get('name', now_owner)} has this case; ask them or a senior adjuster to pass it on"


def reminder_due(last_contact: str, now: datetime | None = None) -> bool:
    return _age_days(last_contact, now or datetime.now(timezone.utc).replace(tzinfo=None)) >= CHASE_DAYS

