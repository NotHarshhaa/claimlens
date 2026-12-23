"""The daily work queue: what needs whom, why, by when, and who has the case."""
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import ai, services, worker, workqueue
from app.db import session_scope
from app.models import Case
from tests.conftest import auth
from tests.test_documents import GARAGE, pdf, scan

POLICY = {"policy_number": "POL-1", "start": "2025-06-01", "end": "2027-05-31", "vehicle_registration": "AB12 CDE"}


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@pytest.fixture
def case(client):
    class C:
        number = f"Q-{uuid.uuid4().hex[:8]}"

        def __init__(self, sla=14):
            self.number = f"Q-{uuid.uuid4().hex[:8]}"
            r = self.post("/cases", {"claim_number": self.number, "claim_type": "motor_collision", "policy_number": "POL-1",
                                     "loss_time": "2026-03-03T18:40", "loss_location": "Mill Rd", "sla_days": sla})
            self.id = r.json()["case_id"]
            worker.run_until_idle()

        def post(self, path, body=None, user="ada"):
            r = client.post(path, json=body or {}, headers=auth(client, user))
            worker.run_until_idle()
            return r

        def send(self, kind, name, data):
            r = client.post(f"/cases/{self.id}/evidence", headers=auth(client, "ada"), data={"kind": kind}, files={"file": (name, data)})
            assert r.status_code == 201, r.text
            worker.run_until_idle()

        def act(self, kind="police_report", who="police", user="ada", type_="request_evidence", **more):
            params = {"kind": kind, "from": who, **more} if type_ == "request_evidence" else more
            return self.post(f"/cases/{self.id}/actions", {"action_type": type_, "params": params}, user).json()

        def assign(self, owner, user="ada"):
            return self.post(f"/cases/{self.id}/assign", {"owner": owner}, user)

        def seen(self, user="ada", scope="all", days=0):
            """This case in someone's queue, `days` from now. None when it is not there."""
            from app.auth import USERS
            with session_scope() as s:
                q = workqueue.build(s, {"id": user, **USERS[user]}, scope, self.number, now=now() + timedelta(days=days))
            return next(iter(q["items"]), None)

        def todos(self, user="ada", **kw):
            return {t["kind"]: t for t in self.seen(user, **kw)["todos"]}
    return C


# ---------- what to do ----------

def test_a_new_claim_says_what_to_ask_for_first(case):
    e = case().seen()
    assert e["status"] == "todo" and e["todos"][0]["text"].startswith("Request ") and "missing" in " ".join(e["why"])


def test_the_deadline_runs_from_the_day_the_claim_was_reported(case):
    c = case(sla=10)  # the loss was long ago; the claim came in today
    assert [c.seen(days=d)["urgency"] for d in (0, 5, 8, 9.5, 12)] == ["later", "later", "soon", "now", "now"]
    assert "due in 9 days" in c.seen(days=.1)["why"] and "2 days overdue" in c.seen(days=12.1)["why"]


def test_files_that_need_a_person_are_listed(case):
    c = case()
    c.send("police_report", "odd.pdf", pdf([["See attached."]]))
    c.send("invoice", "scan.pdf", scan(GARAGE))
    t = c.todos()
    assert "odd.pdf: it could not be read" in t["read"]["text"] and "scan.pdf" in t["confirm"]["text"]


def test_an_approval_is_for_someone_who_can_give_it(case):
    c = case()
    c.act(type_="order_expert_inspection", cost=900)  # tier 2: only a senior adjuster
    assert not c.todos("ada")["approval"]["yours"] and not c.todos("sia")["approval"]["yours"]
    assert c.todos("sam")["approval"]["yours"] and c.seen("sam", "mine") and not c.seen("sia", "mine")
    c.assign("ada")
    assert c.seen("sam", "mine")  # still his to approve, though Ada has the case


def test_nobody_is_told_to_approve_their_own_request(case):
    c = case()
    c.act(type_="order_expert_inspection", cost=300, user="sam")
    assert not c.todos("sam")["approval"]["yours"] and c.todos("ada")["approval"]["yours"]


def test_a_referral_goes_to_siu_until_a_fraud_decision(case):
    c = case()
    a = c.act(type_="escalate_to_siu_review", reason="dates")
    assert c.post(f"/actions/{a['action_id']}/approve", user="sam").status_code == 200
    assert c.todos("sia")["fraud"]["yours"] and not c.todos("ada")["fraud"]["yours"] and c.seen("sia", "mine")
    assert c.post(f"/cases/{c.id}/decisions", {"kind": "fraud", "outcome": "no fraud", "rationale": "checked"}, "sia").status_code == 201
    assert "fraud" not in c.todos("sia")


def test_a_failure_comes_first(case, client):
    c = case()
    client.post("/admin/faults", json={"system": "comms_hub", "failures": 3}, headers=auth(client, "sam"))
    c.act()
    e = c.seen()
    assert e["urgency"] == "now" and e["todos"][0]["kind"] == "failed"


# ---------- waiting and chasing ----------

def test_a_request_with_no_answer_is_chased_once_every_few_days(case, client, monkeypatch):
    c = case()
    a = c.act()
    assert [w["text"] for w in c.seen()["waits"]] == ["Waiting for police report from police"]
    assert c.post(f"/actions/{a['action_id']}/remind").status_code == 409  # they were only just asked
    assert "asked 4 days ago" in c.todos(days=4.1)["chase"]["text"]
    monkeypatch.setattr(workqueue, "CHASE_DAYS", 0)
    assert c.post(f"/actions/{a['action_id']}/remind", user="otto").status_code == 403
    r = c.post(f"/actions/{a['action_id']}/remind")
    assert r.status_code == 201 and r.json()["params"]["reminder"] == 1
    assert c.post(f"/actions/{a['action_id']}/remind").json()["params"]["reminder"] == 2  # a new message, not a repeat of the first
    monkeypatch.undo()
    assert "chase" not in c.todos() and "2 reminders sent" in c.todos(days=4.1)["chase"]["text"]
    c.send("police_report", "met.pdf", pdf([["Crime Ref: 1/26"], ["Date of incident: 03/03/2026"]]))
    assert not c.seen(days=9)["waits"] and "chase" not in c.todos(days=9)
    assert c.post(f"/actions/{a['action_id']}/remind").status_code == 409


def test_a_request_the_handler_thought_of_is_waited_for_too(case, client, monkeypatch):
    c = case()  # other evidence is missing, but no finding asks for a statement
    a = c.act("witness_statement", "claimant")
    assert "Waiting for witness statement from claimant" in [w["text"] for w in c.seen()["waits"]] and "chase" in c.todos(days=4)
    monkeypatch.setattr(workqueue, "CHASE_DAYS", 0)
    assert c.post(f"/actions/{a['action_id']}/remind").status_code == 201


def test_a_reminder_that_failed_is_sent_again_not_forgotten(case, client, monkeypatch):
    c = case()
    a = c.act()
    monkeypatch.setattr(workqueue, "CHASE_DAYS", 0)
    client.post("/admin/faults", json={"system": "comms_hub", "failures": 3}, headers=auth(client, "sam"))
    first = c.post(f"/actions/{a['action_id']}/remind").json()
    actions = lambda: client.get(f"/cases/{c.id}", headers=auth(client, "ada")).json()["actions"]  # noqa: E731
    assert actions()[first["action_id"]]["status"] == "failed"
    again = c.post(f"/actions/{a['action_id']}/remind").json()
    assert again["action_id"] == first["action_id"] and again["status"] == "approved" and actions()[first["action_id"]]["status"] == "executed"
    assert c.post(f"/actions/{a['action_id']}/remind").json()["params"]["reminder"] == 2


def test_when_everything_is_asked_for_the_claim_waits(case, client):
    c = case()
    for _ in range(12):
        ranked = client.get(f"/cases/{c.id}/next-actions", headers=auth(client, "ada")).json()
        if not ranked:
            break
        a = c.post(f"/cases/{c.id}/actions", {"action_type": ranked[0]["action_type"], "params": ranked[0]["params"]}).json()
        if a["status"] == "pending_approval":
            c.post(f"/actions/{a['action_id']}/approve", user="sam")
    assert c.seen()["status"] == "waiting" and c.seen()["waits"] and not c.seen()["todos"]


# ---------- decisions ----------

def test_a_settled_claim_leaves_the_list_and_comes_back_if_its_evidence_changes(case, client):
    c = case()
    c.send("policy", "p.json", json.dumps(POLICY).encode())
    eid = next(iter(client.get(f"/cases/{c.id}", headers=auth(client, "ada")).json()["evidence"]))
    settle = {"kind": "settlement", "outcome": "approve", "amount": 100, "rationale": "ok", "evidence_ids": [eid]}
    c.post(f"/cases/{c.id}/decisions", settle)
    e = c.seen(days=60)
    assert e["status"] == "done" and e["due"] is None and not e["todos"] and not e["why"]
    client.post(f"/cases/{c.id}/evidence", headers=auth(client, "ada"), data={"kind": "policy", "supersedes": eid},
                files={"file": ("p2.json", json.dumps({**POLICY, "end": "2026-01-01"}).encode())})
    worker.run_until_idle()
    e = c.seen()
    assert e["status"] == "todo" and e["urgency"] == "now" and "Review the settlement decision: p.json" in e["todos"][0]["text"]
    c.post(f"/cases/{c.id}/decisions", {**settle, "evidence_ids": []})
    assert c.seen()["status"] == "done"


@pytest.mark.parametrize("outcome, closed", [("Rejected", True), ("declined: policy lapsed", True), ("covered", False), ("accept", False),
    ("not declined; coverage confirmed", False), ("no reason to refuse", False), ("partly declined", False), ("Refused: not within the terms", True), ("not covered", True)])
def test_only_a_refusal_of_cover_closes_a_claim_without_a_settlement(case, outcome, closed):
    c = case()
    c.post(f"/cases/{c.id}/decisions", {"kind": "coverage", "outcome": outcome, "rationale": "read the policy"})
    assert (c.seen()["status"] == "done") == closed


def test_the_latest_cover_decision_counts(case):
    c = case()
    for outcome, status in (("Rejected", "done"), ("covered", "todo"), ("Rejected", "done")):
        c.post(f"/cases/{c.id}/decisions", {"kind": "coverage", "outcome": outcome, "rationale": "read the policy"})
        assert c.seen()["status"] == status


# ---------- who has it ----------

def test_a_case_is_taken_and_passed_on(case, client):
    c = case()
    assert c.seen(scope="unassigned") and not c.seen(scope="mine")
    assert c.assign("ada").status_code == 200
    assert c.seen(scope="mine")["owner_name"].startswith("Ada") and not c.seen(scope="unassigned")
    assert not c.seen("sia", "mine")
    r = c.assign("sia", "sia")
    assert r.status_code == 403 and "Ada" in r.json()["detail"]          # no taking someone else's case
    assert c.assign("sia", "ada").status_code == 200                      # but Ada may pass it on
    assert c.assign("ada", "ada").status_code == 403
    assert c.assign("ada", "sam").status_code == 200                      # and a senior adjuster may move it
    assert c.assign(None, "ada").status_code == 200 and c.seen(scope="unassigned")
    assert c.assign("sia", "ada").status_code == 403                      # an unassigned case can only be taken
    log = client.get(f"/cases/{c.id}/audit", headers=auth(client, "otto")).json()
    assert [e["payload"]["owner"] for e in log if e["type"] == "case.assigned"] == ["ada", "sia", "ada", None]


@pytest.mark.parametrize("owner, status", [("otto", 400), ("svc-nba", 400), ("nobody", 400)])
def test_a_case_only_goes_to_someone_who_works_on_claims(case, owner, status):
    assert case().assign(owner, "sam").status_code == status


def test_the_auditor_sees_the_queue_but_changes_nothing(case, client):
    c = case()
    assert c.seen("otto")["status"] == "todo" and not any(t["yours"] for t in c.seen("otto")["todos"])
    assert c.assign("ada", "otto").status_code == 403
    r = client.get("/queue", headers=auth(client, "otto"), params={"scope": "all", "find": c.number.lower()}).json()
    assert r["total"] == 1 and r["items"][0]["case_id"] == c.id
    assert client.get("/queue").status_code == 401 and client.get("/queue?scope=x", headers=auth(client, "otto")).status_code == 422


# ---------- order and size ----------

def test_an_overdue_claim_comes_first_even_while_it_waits(case):
    late, tomorrow, fresh = case(sla=1), case(sla=2), case(sla=60)
    late.act(type_="order_expert_inspection", cost=900)  # for Ada, only Sam's approval is left on this one
    from app.auth import USERS
    summary = {c: v for c, v in workqueue_summaries().items()}
    summary[late.id]["todos"] = [t for t in summary[late.id]["todos"] if t["kind"] == "approval"]
    with session_scope() as s:
        items = workqueue.build(s, {"id": "ada", **USERS["ada"]}, "all", limit=500, now=now() + timedelta(days=1.5))["items"]
    ids = [e["case_id"] for e in items]
    assert items[ids.index(late.id)]["status"] == "waiting" and ids.index(late.id) < ids.index(tomorrow.id) < ids.index(fresh.id)
    assert (items[ids.index(tomorrow.id)]["status"], items[ids.index(tomorrow.id)]["urgency"]) == ("todo", "now")  # due within a day, not late


def workqueue_summaries():
    with session_scope() as s:
        return workqueue.summaries(s)


def test_one_odd_claim_does_not_take_the_list_away(case, client, monkeypatch):
    c = case()
    c.act(type_="order_expert_inspection", cost=350, analysis=["x"], to={"a": 1}, kind=["photo"])
    for path in ("/queue?scope=all", "/approvals"):
        assert client.get(path, headers=auth(client, "ada")).status_code == 200
    monkeypatch.setattr(workqueue, "summarise", lambda *_: 1 / 0)
    c.assign("ada")
    assert c.seen()["todos"][0]["kind"] == "broken" and c.seen()["urgency"] == "now"
    assert any(a["case_id"] == c.id for a in client.get("/approvals", headers=auth(client, "ada")).json())
    workqueue._kept.pop(c.id)


def test_the_order_is_overdue_then_due_soon_then_the_rest(case):
    late, soon, later = case(sla=0), case(sla=2), case(sla=60)
    from app.auth import USERS
    with session_scope() as s:
        ids = [e["case_id"] for e in workqueue.build(s, {"id": "ada", **USERS["ada"]}, "all", limit=500)["items"]]
    assert ids.index(late.id) < ids.index(soon.id) < ids.index(later.id)


def test_only_changed_cases_are_worked_out_again(case, monkeypatch):
    a, b = case(), case()
    a.seen()
    built = []
    real = workqueue.summarise
    monkeypatch.setattr(workqueue, "summarise", lambda c, st: built.append(c) or real(c, st))
    assert a.seen() and built == []
    a.assign("ada")
    built.clear()
    assert a.seen()["owner"] == "ada" and set(built) <= {a.id} and b.seen()


def test_hundreds_of_claims_stay_quick(client):
    from app.auth import USERS
    user = {"id": "ada", **USERS["ada"]}
    tag = uuid.uuid4().hex[:6]
    with session_scope() as s:
        for n in range(300):
            cid = services.new_id("case")
            s.add(Case(id=cid, claim_number=f"{tag}-{n}"))
            s.flush()
            services.append_event(s, cid, "case.created", "RECORDED_FACT", {"claim_number": f"{tag}-{n}", "loss_time": "2026-03-03T18:40"}, "ada")
            for k in range(8):
                services.append_event(s, cid, "note.added", "USER_INPUT", {"text": str(k)}, "ada")
    with session_scope() as s:
        workqueue.build(s, user, "all")
        t = time.perf_counter()
        q = workqueue.build(s, user, "all", tag, limit=50)
        assert q["total"] == 300 and len(q["items"]) == 50 and time.perf_counter() - t < 1
    # every claim can be reached, page by page, and a page past the end shows the last one
    page = lambda n: client.get("/queue", headers=auth(client, "ada"), params={"scope": "all", "find": tag, "limit": 70, "offset": n}).json()  # noqa: E731
    assert len({e["case_id"] for n in range(0, 300, 70) for e in page(n)["items"]}) == 300
    assert page(5000)["offset"] == 280 and len(page(5000)["items"]) == 20
    from tests.test_streamlit import _app
    at = _app(client)
    at.session_state["screen"] = "Work queue"
    at.run()
    next(r for r in at.radio if r.label == "Whose work").set_value("all").run()
    at.text_input(key="queue_find").set_value(tag).run()
    first = {b.key for b in at.button if str(b.key).startswith("open-")}
    at.number_input[0].set_value(6).run()
    assert not at.exception and len(first) == 50 and len({b.key for b in at.button if str(b.key).startswith("open-")} - first) == 50


# ---------- fixes from the review of the last change ----------

def test_a_claim_needs_the_time_of_the_loss_not_only_the_day(client):
    body = {"claim_number": uuid.uuid4().hex, "claim_type": "motor_collision", "policy_number": "P", "loss_time": "2026-03-03", "loss_location": "x"}
    assert client.post("/cases", json=body, headers=auth(client, "ada")).status_code == 422


@pytest.mark.parametrize("field, value, quote, kept", [
    ("expert_consistent_with_loss", "yes", "The damage is consistent with a rear impact", True),
    ("expert_consistent_with_loss", "yes", "The damage is not consistent with a rear impact", None),
    ("expert_consistent_with_loss", "no", "This is inconsistent with the event", False),
    ("expert_consistent_with_loss", "yes", "I inspected the car on Monday", None),
    ("expert_consistent_with_loss", "no", "It is not inconsistent with the event", None),
    ("expert_consistent_with_loss", "no", "It is not known whether the damage is consistent with the loss", None),
    ("expert_consistent_with_loss", "no", "I cannot say the damage is consistent with the loss", None),
    ("expert_consistent_with_loss", "yes", "The damage may be consistent with the loss", None),
    ("expert_consistent_with_loss", "yes", "No repairs were necessary. The damage is consistent with the reported impact.", True),
    ("expert_consistent_with_loss", "yes", "Is the damage consistent with the loss? No.", None),
    ("expert_consistent_with_loss", "yes", "Damage consistent with the loss. No.", None),
    ("expert_consistent_with_loss", "yes", "The dent is consistent with it. The scratch is not consistent with it.", None),
    ("expert_pre_existing_parts", "rear bumper", "No damage to the bonnet. The rear bumper was damaged before the event.", ["rear_bumper"]),
    ("expert_consistent_with_loss", "yes", "No repairs were necessary, but the damage is consistent with the reported impact", True),
    ("expert_consistent_with_loss", "yes", "The damage looks consistent with the impact but is not", None),
    ("expert_consistent_with_loss", "no", "The damage looks consistent with the impact but is not", False),
    ("expert_consistent_with_loss", "yes", "It is not consistent with a rear impact, but consistent with a side one", None),
    ("expert_pre_existing_parts", "rear bumper", "No damage to the bonnet, but the rear bumper was damaged before the event.", ["rear_bumper"]),
    ("expert_pre_existing_parts", "bonnet", "No damage to the bonnet, but the rear bumper was damaged before the event.", None),
    ("expert_pre_existing_parts", "tailgate", "The rear bumper was damaged before the event, but not the tailgate.", None),
    ("expert_pre_existing_parts", "bonnet", "No damage to the bonnet. The rear bumper was damaged before the event.", None),
    ("expert_pre_existing_parts", "rear bumper, tailgate", "THE REAR BUMPER AND TAILGATE WERE DAMAGED BEFORE THE EVENT.", ["rear_bumper", "tailgate"]),
    ("expert_pre_existing_parts", "rear bumper", "It is unclear when the rear bumper was damaged", None),
    ("expert_pre_existing_parts", "rear bumper, tailgate", "The rear bumper was damaged before the event", ["rear_bumper"]),
    ("expert_pre_existing_parts", "tailgate", "The rear bumper was damaged before the event", None),
    ("expert_pre_existing_parts", "rear bumper", "There was no earlier damage to the rear bumper", None)])
def test_the_ai_cannot_put_an_opinion_in_an_experts_mouth(field, value, quote, kept):
    assert ai._in_quote(field, value, quote) is kept or ai._in_quote(field, value, quote) == kept


def test_an_answer_kept_from_the_model_is_still_credited_to_it(monkeypatch):
    monkeypatch.setattr(ai, "settings", type(ai.settings)(**{**ai.settings.__dict__, "ai_mode": "openai"}))
    monkeypatch.setattr(ai, "_openai_extract", lambda *_: ([{"field": "weather", "value": "rain", "quote": "raining"}], 1, 1))
    sha = uuid.uuid4().hex
    with session_scope() as s:
        assert ai.extract_text_facts(s, "It was raining", uuid.uuid4().hex, use_ai=False)[1]["model"] == "mock-regex"
        ai.extract_text_facts(s, "It was raining", sha)
        assert ai.extract_text_facts(s, "It was raining", sha, use_ai=False)[1]["model"] == ai.settings.openai_model


def test_a_statement_keeps_what_simple_reading_finds_while_the_ai_is_down(case, client, monkeypatch):
    monkeypatch.setattr(ai, "settings", type(ai.settings)(**{**ai.settings.__dict__, "ai_mode": "openai"}))
    monkeypatch.setattr(ai, "can_see", lambda: False)
    monkeypatch.setattr(ai, "_openai_extract", lambda *_: 1 / 0)
    c = case()
    c.send("witness_statement", "w.txt", f"It was raining at 18:40. {uuid.uuid4().hex}".encode())
    st = client.get(f"/cases/{c.id}", headers=auth(client, "ada")).json()
    ev = next(iter(st["evidence"].values()))
    assert {f["field"] for f in st["facts"]} >= {"weather", "event_time"} and not ev["unreadable"] and ev["can_retry"]
