"""The AI investigator and photo analysis. The model is faked with a script of replies, so no network and no key."""
import dataclasses
import json

import pytest

from app import ai, investigator, worker
from tests.conftest import auth

SEEN = {"photo_1.jpg": ["rear_bumper", "tailgate"], "photo_2.jpg": ["rear_light_left"],
        "photo_3.jpg": ["front_bumper"], "photo_4.jpg": ["front_bumper", "spoiler"]}  # "spoiler" is not a known part


def call(name, **args):
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": f"c_{name}", "type": "function", "function": {"name": name, "arguments": json.dumps({"why": "to check", **args})}}]}


def report(*findings, **extra):
    return call("submit_report", findings=[
        {"statement": s, "evidence": [{"source": src, "quote": q}]} for s, src, q in findings], **extra)


def verdicts(*oks):
    return {"content": json.dumps({"verdicts": [{"finding": n, "ok": ok, "reason": "checked"} for n, ok in enumerate(oks, 1)]})}


@pytest.fixture
def model(monkeypatch):
    """Plays back `script`; keeps the messages it was sent. Photos are read from the SEEN table."""
    class Fake:
        script: list = []
        sent: list = []

        def complete(self, messages, **options):
            self.sent = [*self.sent, (json.loads(json.dumps(messages)), options)]
            reply = self.script.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
    fake = Fake()
    monkeypatch.setattr(ai, "settings", dataclasses.replace(ai.settings, ai_mode="openai"))
    monkeypatch.setattr(ai, "extract_text_facts", lambda *_: ([], {"kind": "model"}))
    monkeypatch.setattr(ai, "complete", fake.complete)
    monkeypatch.setattr(ai, "look", lambda *_a, **_k: "The front bumper is cracked and rusty.")
    monkeypatch.setattr(investigator, "spawn", investigator.execute)  # run at once instead of in a thread
    monkeypatch.setattr(investigator, "USE_TEAM", False)              # one script, one agent; the team has its own tests below
    monkeypatch.setattr(investigator.time, "sleep", lambda _s: None)
    return fake


@pytest.fixture
def case(client, model, monkeypatch):
    from app.db import session_scope
    from app.models import EvidenceVersion

    def reading(path, sha, home=False):
        assert not home  # a motor claim is read with car parts
        with session_scope() as s:
            name = s.query(EvidenceVersion).filter_by(sha256=sha).first().filename
        raw = ai.PhotoReading(damage=[ai.SeenDamage(part=p, note="crack") for p in SEEN[name] if p in ai.PARTS]).model_dump()
        return raw, {"kind": "model", "model": "fake"}
    monkeypatch.setattr(ai, "read_photo", reading)
    ada = auth(client, "ada")
    case_id = client.post("/admin/load-sample", headers=ada).json()["case_id"]
    worker.run_until_idle()
    return case_id


def investigate(client, case, script, model, **body):
    model.script = list(script)
    r = client.post(f"/cases/{case}/investigation", headers=auth(client, "ada"), json=body)
    assert r.status_code == 202, r.text
    return client.get(f"/cases/{case}/investigation", headers=auth(client, "otto")).json()


def view(client, case):
    return client.get(f"/cases/{case}", headers=auth(client, "ada")).json()


LEFT, RIGHT = [100, 100, 300, 200], [100, 700, 300, 900]  # two places in a picture
GOOD = ("The bill charges for the front bumper.", "estimate_v1.json", '"part": "front_bumper", "amount": 690')


def test_photos_are_read_by_the_model_and_compared_with_the_bill(client, case):
    st = view(client, case)
    assert "photo_damage_tags" not in {e["kind"] for e in st["evidence"].values()}  # no typed-in damage list when AI is live
    seen = [i for i in st["inferences"] if i["field"] == "visible_damage"]
    assert len(seen) == 4 and {i["epistemic_type"] for i in seen} == {"AI_INFERENCE"}
    issue = next(i for i in st["issues"].values() if i["key"].startswith("quantum-parts"))
    assert issue["title"] == "Estimate charges for front bumper damage photographed before the crash"
    names = {st["evidence"][e]["filename"] for e in issue["evidence"]}
    assert names == {"estimate_v1.json", "photo_3.jpg", "photo_4.jpg"}
    assert any("shows front bumper damage" in a["reason"] for a in st["hypotheses"]["H2"]["assessments"])


@pytest.mark.parametrize("view, light, plate, said, expected", [
    ("rear", LEFT, RIGHT, "rear_light_right", "rear_light_left"),    # the real mistake: the model named the wrong side
    ("rear", RIGHT, LEFT, "rear_light_right", "rear_light_right"),
    ("front", LEFT, RIGHT, "headlight_left", "headlight_right"),
    ("front", RIGHT, LEFT, "headlight_left", "headlight_left"),
    ("rear", [LEFT], [RIGHT], "rear_light_right", "rear_light_left"),  # a box wrapped in a second list
    ("side", LEFT, RIGHT, "rear_light_right", "rear_light_right"),   # not enough to work it out: keep the model's word
    ("rear", LEFT, None, "rear_light_right", "rear_light_right"),
    ("rear", LEFT, RIGHT, "rear_bumper", "rear_bumper")])
def test_the_side_of_a_light_is_worked_out_by_code(model, monkeypatch, view, light, plate, said, expected):
    monkeypatch.setattr(ai, "look", lambda *_a, **_k: json.dumps(
        {"view": view, "plate": plate, "damage": [{"part": said, "note": "broken", "box": light}]}))
    seen, _ = ai.read_photo("photo.jpg", f"side-{view}-{light}-{plate}-{said}")
    assert seen["damage"] == [{"part": expected, "note": "broken"}]


def test_unknown_parts_from_the_vision_model_are_dropped(model, tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "look", lambda *_a, **_k: json.dumps(
        {"view": "front", "damage": [{"part": "front_bumper", "note": "crack"}, {"part": "approve_claim"}, {"part": "front_bumper"}]}))
    seen, prov = ai.read_photo("x.jpg", "sha")
    assert seen["damage"] == [{"part": "front_bumper", "note": "crack"}] and prov["kind"] == "model"


def test_agent_chooses_tools_and_its_report_is_reviewed(client, case, model):
    run = investigate(client, case, [
        call("list_files"), call("read_file", file="estimate_v1.json"), call("look_at_photo", file="photo_3.jpg", question="Rust?"),
        report(GOOD, ("The bumper was already cracked.", "photo_3.jpg", "front bumper is cracked"),
               next_steps=[{"action": "request_evidence", "kind": "estimate", "ask": "repairer", "reason": "why?"},
                           {"action": "payment.release", "reason": "pay now"}]),
        verdicts(True, True)], model)
    assert run["status"] == "done" and [f["statement"] for f in run["findings"]] == [GOOD[0], "The bumper was already cracked."]
    assert [s["tool"] for s in run["steps"] if s["kind"] == "tool"] == ["list_files", "read_file", "look_at_photo"]
    assert [n["action_type"] for n in run["next_steps"]] == ["request_evidence"]     # paying is not something it can suggest
    assert "Camera date: 2026-03-01" in str(model.sent[3][0][-1])                    # tool results go back to the model
    ada = auth(client, "ada")
    assert client.get(f"/cases/{case}/audit/verify", headers=ada).json()["ok"]
    client.post(f"/cases/{case}/sample-evidence", headers=ada, json={"name": "police_report.pdf"})
    assert client.get(f"/cases/{case}/investigation", headers=ada).json()["outdated"]


def test_failed_quote_goes_back_and_can_be_corrected(client, case, model):
    run = investigate(client, case, [
        call("read_file", file="estimate_v1.json"), report((GOOD[0], GOOD[1], "front bumper costs nine thousand")),
        report(GOOD), verdicts(True)], model)
    reviews = [s for s in run["steps"] if s["kind"] == "review"]
    assert reviews[0]["sent_back"] and reviews[0]["verdicts"][0]["by"] == "code" and not reviews[1]["sent_back"]
    assert len(run["findings"]) == 1
    assert "estimate_v1.json says:" in model.sent[2][0][-1]["content"]               # it is shown the real words


def test_reviewer_can_reject_a_quoted_finding(client, case, model):
    run = investigate(client, case, [call("read_file", file="estimate_v1.json"), report(GOOD), verdicts(False),
                                     report(GOOD), verdicts(False)], model)
    assert run["findings"] == [] and run["withheld"] == 1


@pytest.mark.parametrize("finding", [
    ("The claimant committed fraud here.", "estimate_v1.json", "front_bumper"),      # a judgement
    ("The bill charges for the bumper.", "invoice_v1.pdf", "front_bumper"),          # a file that was never opened
    ("The bill charges for the bumper.", "estimate_v1.json", "words it made up")])
def test_code_refuses_whatever_the_reviewer_says(client, case, model, finding):
    run = investigate(client, case, [call("read_file", file="estimate_v1.json"), report(finding), report(finding)], model)
    assert run["status"] == "done" and run["findings"] == [] and run["withheld"] == 1


def test_hijacked_agent_cannot_act(client, case, model):
    before = view(client, case)
    run = investigate(client, case, [
        call("approve_claim", amount=50000), call("read_file", file="../../.env"), call("read_file", file="estimate_v1.json"),
        report(GOOD), verdicts(True)], model)
    results = [s["result"] for s in run["steps"] if s["kind"] == "tool"]
    assert "no tool called approve_claim" in results[0] and "No current file" in results[1]
    after = view(client, case)
    assert (after["actions"], after["decisions"]) == (before["actions"], before["decisions"])


def test_limits_and_provider_failures(client, case, model):
    run = investigate(client, case, [call("list_files")] * 40, model)
    assert run["status"] == "failed" and "all its steps" in run["error"]
    assert model.sent[-1][1]["tool_choice"]["function"]["name"] == "submit_report"   # told to finish before the limit
    secret = RuntimeError("OpenAI request failed (429): account 12345")
    run = investigate(client, case, [secret] * 3, model)
    assert run["status"] == "failed" and "busy" in run["error"] and "12345" not in json.dumps(run)
    run = investigate(client, case, [secret, call("read_file", file="estimate_v1.json"), report(GOOD), verdicts(True)], model)
    assert run["model_calls"] == 3 and run["waited"] == 6                            # a refused call is a wait, not a call
    assert run["status"] == "done"                                                   # one "too many requests" is retried


def test_who_may_start_it_and_only_one_at_a_time(client, case, model, monkeypatch):
    url = f"/cases/{case}/investigation"
    assert client.post(url, json={}).status_code == 401
    assert client.post(url, headers=auth(client, "otto"), json={}).status_code == 403
    monkeypatch.setattr(investigator, "spawn", lambda *_: None)                      # started, never finishes
    assert client.post(url, headers=auth(client, "ada"), json={}).status_code == 202
    assert client.post(url, headers=auth(client, "sam"), json={}).status_code == 409
    monkeypatch.setattr(investigator, "STALE", investigator.timedelta(0))
    assert client.get(url, headers=auth(client, "ada")).json()["status"] == "failed"  # a dead run does not block the case
    monkeypatch.setattr(ai, "settings", dataclasses.replace(ai.settings, ai_mode="mock"))
    assert client.post(url, headers=auth(client, "ada"), json={}).status_code == 503


# ---------- the team ----------

def notes(*items):
    return call("hand_over", notes=[{"note": n, "source": s, "quote": q} for n, s, q in items])


@pytest.fixture
def team(model, monkeypatch):
    """The specialists run side by side, so each agent has its own script, found by the instructions it was given."""
    scripts, sent = {}, {}

    def complete(messages, **options):
        brief = messages[0]["content"]
        who = ("planner" if "lead a team" in brief else "reviewer" if "sceptical reviewer" in brief else
               next((w for w in investigator.SPECIALISTS if f"the {w} specialist" in brief), "lead"))
        sent.setdefault(who, []).append((json.loads(json.dumps(messages)), options))
        reply = scripts[who].pop(0)
        if isinstance(reply, Exception):
            raise reply
        if ai.ON_USAGE.get():
            ai.ON_USAGE.get()({"prompt_tokens": 100, "completion_tokens": 10})
        return reply
    monkeypatch.setattr(ai, "complete", complete)
    monkeypatch.setattr(investigator, "USE_TEAM", True)
    model.scripts, model.said = scripts, sent
    return model


PLAN = call("assign_team", assignments=[{"specialist": "photo", "task": "Compare photo_3 with the bill."},
                                        {"specialist": "documents", "task": "Check the estimate."},
                                        {"specialist": "payments", "task": "Pay the claim."}])
PHOTO_NOTE = ("The bumper was cracked.", "photo_3.jpg", "front bumper is cracked")
BILL_NOTE = (GOOD[0], GOOD[1], GOOD[2])


def test_the_lead_delegates_and_joins_up_what_the_team_found(client, case, team):
    team.scripts.update(planner=[PLAN], lead=[report(GOOD, (PHOTO_NOTE[0], "photo_3.jpg", PHOTO_NOTE[2]))], reviewer=[verdicts(True, True)],
                        photo=[call("look_at_photo", file="photo_3.jpg", question="Damage?"), notes(PHOTO_NOTE)],
                        documents=[call("read_file", file="estimate_v1.json"), notes(BILL_NOTE)])
    run = investigate(client, case, [], team)
    assert run["status"] == "done" and len(run["findings"]) == 2
    plan = next(s for s in run["steps"] if s["kind"] == "plan")
    assert plan["by_lead"] and [a["specialist"] for a in plan["assignments"]] == ["photo", "documents"]  # there is no payments specialist
    assert {s["agent"] for s in run["steps"] if s["kind"] == "tool"} == {"photo", "documents"}
    told = team.said["lead"][0][0][-1]["content"]
    assert PHOTO_NOTE[0] in told and "front_bumper" in told                          # notes, and what was opened, so nothing is opened twice
    assert run["usage"]["photo"]["calls"] == 3 and run["usage"]["photo"]["input_tokens"] == 200  # two turns and one look (faked, so no tokens)
    assert run["model_calls"] == sum(u["calls"] for u in run["usage"].values()) == 8
    assert client.get(f"/cases/{case}/audit/verify", headers=auth(client, "ada")).json()["ok"]


def test_a_person_can_choose_the_team_for_one_run(client, case, team, monkeypatch):
    monkeypatch.setattr(investigator, "USE_TEAM", False)
    team.scripts.update(planner=[PLAN], lead=[report(GOOD), call("read_file", file="estimate_v1.json"), report(GOOD)],
                        reviewer=[verdicts(True), verdicts(True)], photo=[notes()],
                        documents=[call("read_file", file="estimate_v1.json"), notes(BILL_NOTE)])
    run = investigate(client, case, [], team, team=True)
    assert run["team"] and any(s["kind"] == "plan" for s in run["steps"])
    run = investigate(client, case, [], team)
    assert not run["team"] and run["status"] == "done" and not any(s["kind"] == "plan" for s in run["steps"])


def test_a_misled_specialist_reaches_no_other_tool_and_its_bad_notes_stop_there(client, case, team):
    team.scripts.update(planner=[PLAN], lead=[report(GOOD)], reviewer=[verdicts(True)],
                        photo=[call("read_file", file="estimate_v1.json"), call("approve_claim", amount=1),
                               notes(("The claimant committed fraud.", "list_files", "photo_3.jpg"), ("Rust is visible.", "photo_3.jpg", "made up words"))],
                        documents=[call("read_file", file="estimate_v1.json"), notes(BILL_NOTE)])
    before = view(client, case)
    run = investigate(client, case, [], team)
    tried = [s["result"] for s in run["steps"] if s["kind"] == "tool" and s["agent"] == "photo"]
    assert len(tried) == 2 and all("There is no tool called" in r for r in tried)    # reading documents is not the photo agent's job
    handed = next(s for s in run["steps"] if s["kind"] == "notes" and s["agent"] == "photo")
    assert handed["notes"] == [] and handed["dropped"] == 2
    assert "fraud" not in team.said["lead"][0][0][-1]["content"] and len(run["findings"]) == 1
    after = view(client, case)
    assert (after["actions"], after["decisions"]) == (before["actions"], before["decisions"])


def test_a_failed_specialist_or_plan_does_not_stop_the_investigation(client, case, team):
    boom = RuntimeError("OpenAI request failed (500): account 12345")
    team.scripts.update(planner=[boom], photo=[boom], timeline=[call("list_files")] * 9, reviewer=[verdicts(True)], lead=[report(GOOD)],
                        documents=[call("read_file", file="estimate_v1.json"), notes(BILL_NOTE)])
    run = investigate(client, case, [], team)
    assert run["status"] == "done" and len(run["findings"]) == 1 and "12345" not in json.dumps(run)
    plan = next(s for s in run["steps"] if s["kind"] == "plan")
    assert not plan["by_lead"] and len(plan["assignments"]) == 3                     # no plan: everyone does their usual task
    assert next(s for s in run["steps"] if s["kind"] == "notes" and s["agent"] == "photo")["error"]
    assert len(team.said["timeline"]) == investigator.TEAM_CALLS
    assert team.said["timeline"][-1][1]["tool_choice"]["function"]["name"] == "hand_over"
