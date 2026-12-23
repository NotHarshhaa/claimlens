"""Messy files and crashed workers: nothing may fail without the case saying so."""
import json
import uuid

import pymupdf
import pytest

from app import ai, extractors, hypotheses, main, rag, reading, rules, worker
from app.db import session_scope
from app.models import Job
from app.services import state
from tests.conftest import auth

LOSS = "2026-03-03T18:40:00"


def pdf(text="", **save):
    with pymupdf.open() as doc:
        page = doc.new_page()
        if text:
            page.insert_text((50, 60), text)
        return doc.tobytes(**save)


def js(**doc):
    return json.dumps(doc).encode()


BAD_SUM = ("invoice", "bill.json", js(total=1, lines=[{"part": "door", "amount": 50}]))


@pytest.fixture
def claim(client):
    ada = auth(client, "ada")

    class Claim:
        headers = ada
        id = client.post("/cases", headers=ada, json={
            "claim_number": f"RB-{uuid.uuid4().hex[:8]}", "claim_type": "motor_collision", "policy_number": "POL-1",
            "loss_time": LOSS, "loss_location": "Mill Rd", "loss_gps": [51.5, -0.1]}).json()["case_id"]

        def send(self, kind, name, data, **extra):
            return client.post(f"/cases/{self.id}/evidence", headers=ada, data={"kind": kind, **extra}, files={"file": (name, data)})

        def view(self):
            worker.run_until_idle()
            return client.get(f"/cases/{self.id}", headers=ada).json()

        def add(self, *file):
            """Send one file and return (its evidence record, titles of open issues, keys of open issues)."""
            eid = self.send(*file).json()["evidence_id"]
            st = self.view()
            opened = [i for i in st["issues"].values() if i["status"] == "open"]
            return st["evidence"][eid], [i["title"] for i in opened], {i["key"] for i in opened}
    return Claim()


# ---------- files ----------

@pytest.mark.parametrize("kind, name, data, says", [
    ("police_report", "scan.pdf", pdf(), "no readable text"),
    ("police_report", "met.pdf", pdf("Crime Ref: 4412/26\nDate of incident: 05/03/2026"), "None of the expected details"),
    ("estimate", "odd.json", js(lines="none"), "not laid out"),
    ("estimate", "empty.json", b"{}", "None of the expected details")])
def test_an_unreadable_file_is_flagged_and_does_not_count_as_received(claim, kind, name, data, says):
    ev, titles, keys = claim.add(kind, name, data)
    assert ev["unreadable"] and says in ev["read_problems"][0]
    assert f"{name} could not be read: a person needs to check it" in titles
    assert f"gap:{kind}" in keys


@pytest.mark.parametrize("kind, name, data, says", [
    ("police_report", "uk.pdf", pdf("Incident date: 05/03/2026\nReport number: 7"), '"05/03/2026" is not a date'),
    ("estimate", "a.json", js(total="about 900", lines=[{"part": "door", "amount": 900}]), '"about 900" is not an amount'),
    ("estimate", "b.json", js(total=10, lines=[{"part": "door"}]), "the amount of every line"),
    ("video_metadata", "v.json", js(gps="51.5,-0.1", creation_time="2026-03-03T18:41:00"), "not a latitude"),
    ("policy", "p.json", js(policy_number="POL-1", start="2026-01-01"), "the end date")])
def test_a_partly_read_file_says_what_was_not_checked(claim, kind, name, data, says):
    ev, titles, keys = claim.add(kind, name, data)
    assert not ev["unreadable"] and says in " ".join(ev["read_problems"])
    assert f"{name} was only partly read: a person needs to check it" in titles
    assert f"gap:{kind}" not in keys


@pytest.mark.parametrize("bad", [
    ("estimate", "a.json", js(total="see attached", lines=[{"part": "door", "amount": 1}])),
    ("estimate", "a.json", js(total=1, lines=[{"part": ["door"], "amount": 1}])),
    ("video_metadata", "v.json", js(gps="51.5,-0.1", creation_time=LOSS)),
    ("claim_form", "c.json", js(gps={"lat": 1}, phash="zz", capture_time=5))])
def test_one_bad_file_never_hides_a_problem_in_another(claim, bad):
    claim.send(*bad)
    _, titles, _ = claim.add(*BAD_SUM)
    assert "Invoice total does not match its lines" in titles


def test_money_written_with_a_pound_sign_is_checked(claim):
    ev, titles, _ = claim.add("estimate", "e.json", js(total="£1,200.00", lines=[{"part": "door", "amount": "£900"}]))
    assert not ev.get("read_problems") and "Estimate total does not match its lines" in titles


@pytest.mark.parametrize("text, value", [("1,200.50", 1200.5), ("GBP 40", 40), (7, 7), ("1.200,00", None), ("1,20", None),
                                         ("", None), (True, None), (float("nan"), None), (None, None)])
def test_money_is_never_guessed(text, value):
    assert reading.money(text) == value


def test_a_readable_copy_clears_the_flag(claim):
    ev, _, _ = claim.add("police_report", "scan.pdf", pdf())
    claim.send("police_report", "good.pdf", pdf("Incident date: 2026-03-03"), supersedes=ev["evidence_id"])
    st = claim.view()
    assert not [i for i in st["issues"].values() if i["status"] == "open" and i["key"].startswith(("unread:", "gap:police"))]


def test_a_readable_file_adds_no_reading_event(claim, client):
    claim.add(*BAD_SUM)
    assert "evidence.checked" not in {e["type"] for e in client.get(f"/cases/{claim.id}/audit", headers=claim.headers).json()}


@pytest.mark.parametrize("kind, data, says", [
    ("police_report", b"%PDF-1.7 broken", "damaged"),
    ("police_report", pdf("x", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b"), "password"),
    ("banana", b"x", "not a type of evidence")])
def test_a_file_nobody_could_open_is_refused_at_the_door(claim, kind, data, says):
    r = claim.send(kind, "f.pdf", data)
    assert r.status_code == 400 and says in r.json()["detail"]


def test_text_is_read_the_same_on_every_computer(tmp_path):
    for name, data in (("a", "£5 café".encode()), ("b", "£5 café".encode("cp1252")), ("c", "£5 café".encode("utf-8-sig"))):
        (tmp_path / name).write_bytes(data)
        assert extractors.read_text(str(tmp_path / name)) == "£5 café"


# ---------- checks ----------

def test_a_broken_check_is_reported_and_the_rest_still_run(claim, monkeypatch):
    _, titles, _ = claim.add(*BAD_SUM)
    assert "Invoice total does not match its lines" in titles

    def _check_totals(*_):
        raise RuntimeError("bug")
    monkeypatch.setattr(rules, "CHECKS", [_check_totals if c.__name__ == "_check_totals" else c for c in rules.CHECKS])
    _, titles, keys = claim.add("witness_statement", "w.txt", b"It was raining.")
    assert "The totals check could not run, so its result is unknown" in titles and "gap:photo" in keys
    assert "Invoice total does not match its lines" in titles  # unknown now, so it must not be closed
    monkeypatch.undo()
    _, _, keys = claim.add("witness_statement", "x.txt", b"It was raining hard.")
    assert "check-failed:totals" not in keys


def test_broken_hypotheses_and_search_do_not_stop_the_checks(claim, monkeypatch):
    def down(*_, **__):
        raise RuntimeError("down")
    monkeypatch.setattr(hypotheses, "assess", down)
    monkeypatch.setattr(rag, "search_case", down)
    _, titles, keys = claim.add(*BAD_SUM)
    assert "Invoice total does not match its lines" in titles
    assert {"check-failed:hypotheses", "check-failed:policy_search"} <= keys


def test_a_dead_evaluation_shows_on_the_case_and_clears(claim, monkeypatch):
    real = worker.agents.investigate
    monkeypatch.setattr(worker.agents, "investigate", lambda *a: 1 / 0)
    assert claim.view()["checks_failed"]
    monkeypatch.setattr(worker.agents, "investigate", real)
    claim.send(*BAD_SUM)
    assert not claim.view()["checks_failed"]


# ---------- the AI is down ----------

def test_a_statement_can_be_read_again_after_the_ai_was_down(claim, client, monkeypatch):
    real = ai.extract_text_facts
    monkeypatch.setattr(ai, "extract_text_facts", lambda *a: 1 / 0)
    ev, titles, _ = claim.add("witness_statement", "w.txt", b"It was raining at 18:40.")
    assert ev["unreadable"] and ev["can_retry"] and "w.txt could not be read: a person needs to check it" in titles
    monkeypatch.setattr(ai, "extract_text_facts", real)
    url = f"/cases/{claim.id}/evidence/{ev['evidence_id']}/retry"
    assert client.post(url, headers=auth(client, "otto")).status_code == 403
    assert client.post(url, headers=claim.headers).status_code == 202
    assert client.post(url, headers=claim.headers).status_code == 409  # a second click adds nothing
    st = claim.view()
    assert not st["evidence"][ev["evidence_id"]]["read_problems"]
    assert [f["value"] for f in st["facts"] if f["field"] == "weather"] == ["rain"]


# ---------- crashed workers ----------

def _crash_with(claim):
    """A worker takes the case's first job and dies."""
    worker.run_until_idle()
    with session_scope() as s:
        worker.enqueue(s, "evaluate", claim.id, {})
    return worker._claim()


def _status(job_id):
    with session_scope() as s:
        return s.get(Job, job_id).status


def test_a_job_left_by_a_crashed_worker_runs_again_when_its_lease_ends(claim, monkeypatch):
    held = _crash_with(claim)
    worker.run_until_idle()
    assert _status(held) == "running"  # the lease still protects a worker that is only slow
    worker.recover_unfinished()
    worker.run_until_idle()
    assert _status(held) == "done"


def test_a_slow_worker_whose_job_was_taken_over_writes_nothing(claim, monkeypatch):
    held = _crash_with(claim)

    def slow(s, job):
        worker.append_event(s, claim.id, "note.added", "USER_INPUT", {"text": "late"}, actor="slow")
        monkeypatch.setattr(worker, "_still_mine", lambda *a: False)
    monkeypatch.setitem(worker.HANDLERS, "evaluate", slow)
    assert worker.run_job(held) == "taken over"
    monkeypatch.undo()
    with session_scope() as s:
        assert not state(s, claim.id)["notes"]
        job = s.get(Job, held)
        assert worker._still_mine(s, job, job.attempts) and not worker._still_mine(s, job, job.attempts - 1)
    worker.recover_unfinished()
    worker.run_until_idle()


def test_a_job_that_always_kills_the_worker_is_given_up_on(claim):
    held = _crash_with(claim)
    for _ in range(worker.MAX_ATTEMPTS):
        worker.recover_unfinished()
        assert worker._claim() == held
    assert worker.run_job(held) == "dead" and claim.view()["checks_failed"]


# ---------- new claims ----------

@pytest.mark.parametrize("wrong", [{"loss_time": "last tuesday"}, {"claim_type": "banana"}, {"loss_gps": [51.5]},
                                   {"loss_gps": [510, 0]}, {"sla_days": 10**9}, {"claim_number": ""}])
def test_a_claim_that_could_not_be_checked_is_refused(client, wrong):
    body = {"claim_number": f"RB-{uuid.uuid4().hex[:8]}", "claim_type": "theft", "policy_number": "P", "loss_time": LOSS,
            "loss_location": "x", **wrong}
    assert client.post("/cases", headers=auth(client, "ada"), json=body).status_code == 422


def test_starting_the_app_frees_cut_off_jobs_only_when_it_is_the_only_worker(monkeypatch):
    from dataclasses import replace

    from fastapi.testclient import TestClient
    freed = []
    monkeypatch.setattr(worker, "recover_unfinished", lambda: freed.append(1))
    monkeypatch.setattr(worker, "start_inline", lambda stop: None)
    for inline, url, expected in (("1", "sqlite:///x", 1), ("0", "sqlite:///x", 1), ("1", "postgresql://x", 1)):
        monkeypatch.setattr(main, "settings", replace(main.settings, inline_worker=inline, database_url=url))
        with TestClient(main.app):
            pass
        assert len(freed) == expected
