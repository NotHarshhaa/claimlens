"""Fold a case's events into its current (or as-of) state. Pure function: same events, same state."""
from .models import Event


def project(events: list[Event]) -> dict:
    st: dict = {
        "case": {}, "evidence": {}, "facts": [], "inferences": [], "issues": {},
        "actions": {}, "decisions": [], "notes": [], "review_required": [], "hypotheses": {}, "agents": {},
        "investigation": {}, "checks_failed": False, "owner": None, "contacts": {}, "summaries": [],
        "as_of_seq": 0,
    }
    for ev in events:
        p = ev.payload
        t = ev.type
        st["as_of_seq"] = ev.seq
        if t == "case.created":
            st["case"] = {**p, "opened_at": ev.recorded_at}
        elif t == "case.assigned":
            st["owner"] = p["owner"]
        elif t == "contact.saved":
            st["contacts"].pop(p["party"], None)
            if p["email"]:
                st["contacts"][p["party"]] = p["email"]
        elif t == "summary.signed":
            st["summaries"].append({**p, "actor": ev.actor, "recorded_at": ev.recorded_at, "seq": ev.seq})
        elif t == "evidence.received":
            st["evidence"][p["evidence_id"]] = {**p, "status": "active", "recorded_at": ev.recorded_at, "seq": ev.seq}
            if p.get("supersedes"):
                old = st["evidence"].get(p["supersedes"])
                if old:
                    old["status"] = "superseded"
                    old["superseded_by"] = p["evidence_id"]
            if p.get("duplicate_of"):
                st["evidence"][p["evidence_id"]]["status"] = "duplicate"
        elif t == "evidence.checked":  # how well the file could be read; the latest reading counts
            if p["evidence_id"] in st["evidence"]:
                st["evidence"][p["evidence_id"]].update({k: p[k] for k in ("read_problems", "unreadable", "can_retry")})
        elif t == "evidence.flagged":  # the file gives orders to an AI
            if p["evidence_id"] in st["evidence"]:
                st["evidence"][p["evidence_id"]]["orders_to_ai"] = p["orders_to_ai"]
        elif t == "evidence.retry_requested":
            if p["evidence_id"] in st["evidence"]:
                st["evidence"][p["evidence_id"]]["can_retry"] = False
            if p.get("read_again"):
                for f in st["facts"]:
                    if f["evidence_id"] == p["evidence_id"]:
                        f["replaced"] = True
        elif t == "evidence.confirmed":  # a person read the file: their word replaces what the app made of it
            if p["evidence_id"] in st["evidence"]:
                st["evidence"][p["evidence_id"]].update(read_problems=[], unreadable=False, can_retry=False, confirmed_by=ev.actor,
                                                        confirm_note=p.get("note"))
            for f in st["facts"]:
                if f["evidence_id"] == p["evidence_id"]:
                    f.pop("unconfirmed", None)
                    if f["field"] in p["corrections"]:
                        f["replaced"] = True
            st["facts"] += [{"evidence_id": p["evidence_id"], "field": k, "value": v, "quote": None, "locator": {"entered_by": ev.actor},
                             "epistemic_type": ev.epistemic_type, "seq": ev.seq} for k, v in p["corrections"].items() if v is not None]
        elif t in ("case.checks_failed", "case.checks_recovered"):
            st["checks_failed"] = t == "case.checks_failed"
        elif t == "fact.recorded":
            st["facts"].append({**p, "epistemic_type": ev.epistemic_type, "seq": ev.seq})
        elif t == "inference.recorded":
            st["inferences"].append({**p, "epistemic_type": ev.epistemic_type, "seq": ev.seq})
        elif t == "issue.raised":
            st["issues"][p["key"]] = {**p, "status": "open", "raised_seq": ev.seq}
        elif t == "issue.resolved":
            if p["key"] in st["issues"]:
                st["issues"][p["key"]]["status"] = "resolved"
                st["issues"][p["key"]]["resolved_reason"] = p.get("reason")
        elif t == "action.proposed":
            st["actions"][p["action_id"]] = {**p, "status": p.get("status", "proposed"), "history": [t], "seq": ev.seq, "updated_at": ev.recorded_at}
        elif t.startswith("action."):
            a = st["actions"].get(p.get("action_id"))
            if a:
                a["status"] = t.split(".", 1)[1]
                a["history"].append(t)
                a["updated_at"] = ev.recorded_at
                a.pop("maybe_sent", None)
                for k in ("external_ref", "error", "approved_by", "resumed_by", "message", "sent", "maybe_sent"):
                    if k in p:
                        a[k] = p[k]
        elif t == "decision.recorded":
            st["decisions"].append({**p, "seq": ev.seq, "actor": ev.actor})
        elif t == "hypothesis.updated":
            prev = st["hypotheses"].get(p["id"], {})
            keep = ("from_level", "to_level", "added", "removed", "trigger")
            st["hypotheses"][p["id"]] = {
                **{k: v for k, v in p.items() if k not in keep + ("derivation",)},
                "review": prev.get("review"),
                "history": prev.get("history", []) + [{**{k: p.get(k) for k in keep}, "seq": ev.seq,
                                                       "recorded_at": ev.recorded_at}]}
        elif t == "agents.ran":
            st["agents"] = {**{k: v for k, v in p.items() if k != "derivation"}, "seq": ev.seq,
                            "recorded_at": ev.recorded_at}
        elif t == "agent.started":
            st["investigation"] = {**p, "status": "running", "steps": [], "by": ev.actor, "seq": ev.seq,
                                   "last_at": ev.recorded_at}
        elif t in ("agent.step", "agent.finished"):
            run = st["investigation"]
            if run.get("run_id") == p["run_id"]:
                run["last_at"] = ev.recorded_at
                if t == "agent.step":
                    run["steps"].append({**{k: v for k, v in p.items() if k not in ("run_id", "derivation")}, "seq": ev.seq})
                else:
                    run.update(p)
        elif t == "hypothesis.reviewed":
            if p["id"] in st["hypotheses"]:
                st["hypotheses"][p["id"]]["review"] = {**p, "actor": ev.actor, "seq": ev.seq}
        elif t == "decision.review_required":
            st["review_required"].append({**p, "seq": ev.seq})
        elif t == "note.added":
            st["notes"].append({**p, "actor": ev.actor})

    # Facts from superseded or duplicate evidence stay in history but are not "current".
    for f in st["facts"]:
        evd = st["evidence"].get(f.get("evidence_id"), {})
        f["status"] = "replaced" if f.get("replaced") else "current" if evd.get("status", "active") == "active" else evd.get("status")
    return st


def current_facts(st: dict, field: str | None = None) -> list[dict]:
    return [f for f in st["facts"] if f["status"] == "current" and (field is None or f["field"] == field)]


def photo_damage(st: dict) -> dict[str, dict]:
    """What the vision model saw in each current photo: evidence id -> its reading. AI inferences, not facts."""
    return {i["evidence_id"]: i for i in st["inferences"] if i.get("field") == "visible_damage"
            and st["evidence"].get(i["evidence_id"], {}).get("status") == "active"}


def answered(st: dict, action: dict, kind: str | None = None) -> bool:
    """Whether the evidence an action asked for has arrived since."""
    kind = kind or action["params"].get("kind")
    return bool(kind) and any(e["kind"] == kind and e["status"] == "active" and e.get("seq", 0) > action.get("seq", 0)
                              for e in st["evidence"].values())


def open_issues(st: dict) -> list[dict]:
    return [i for i in st["issues"].values() if i["status"] == "open"]
