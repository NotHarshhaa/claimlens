"""The case summary: every line comes from the record, a person signs it, and it says when the claim has moved on."""
import json

import pymupdf
import pytest

from app import summary
from app.db import session_scope
from app.services import state
from tests.conftest import auth
from tests.test_documents import scan
from tests.test_workqueue import POLICY, case  # noqa: F401  (the fixture)

VIEW = "Pay for the rear repairs only."


def get(client, cid, user="ada", **params):
    r = client.get(f"/cases/{cid}/summary", params=params, headers=auth(client, user))
    assert r.status_code == 200, r.text
    return r.json()


def sign(client, cid, user="ada", **more):
    v = get(client, cid)
    return client.post(f"/cases/{cid}/summary", headers=auth(client, user), json={"signature": v["signature"], "overview": v["opening"], "assessment": VIEW, **more})


def lines(v, title=None):
    return [x for s in v["sections"] if title in (None, s["title"]) for x in s["lines"]]


def pdf_text(client, cid):
    r = client.get(f"/cases/{cid}/summary.pdf", headers=auth(client, "otto"))
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    with pymupdf.open("pdf", r.content) as doc:
        return " ".join(" ".join(p.get_text() for p in doc).split())


@pytest.fixture(scope="module")
def hero(client):
    h = auth(client, "ada")
    cid = client.post("/admin/load-sample", headers=h).json()["case_id"]
    client.post(f"/cases/{cid}/sample-evidence", json={"name": "police_report.pdf"}, headers=h)
    client.post("/admin/run-worker", headers=h)
    return cid


# ---------- the draft ----------

def test_every_line_says_what_it_is_and_where_it_comes_from(client, hero):
    v = get(client, hero)
    with session_scope() as s:
        st = state(s, hero)
    assert {x["type"] for x in lines(v)} <= set(summary.LABELS)
    for x in lines(v, "What the files say") + lines(v, "What does not add up"):
        assert x["sources"] and all(st["evidence"][f["evidence_id"]]["filename"] == f["filename"] for f in x["sources"]), x
    estimate = next(x["text"] for x in lines(v, "What the files say") if x["text"].startswith("Estimate"))
    assert "total: £3,810" in estimate and "date: 5 March 2026" in estimate and "phash" not in json.dumps(v)
    clash = {i["title"] for i in st["issues"].values() if i["status"] == "open" and i["type"].startswith("contradiction")}
    assert clash and all(any(x["text"].startswith(t) for x in lines(v, "What does not add up")) for t in clash)  # none is missing
    assert "6 open contradictions" in v["opening"]
    assert get(client, hero)["signature"] == v["signature"]


def test_the_same_record_gives_the_same_summary_and_the_past_can_be_read(client, case):  # noqa: F811
    c = case()
    before = get(client, c.id)
    when = client.get(f"/cases/{c.id}/audit", headers=auth(client, "ada")).json()[-1]["recorded_at"]
    c.send("policy", "p.json", json.dumps(POLICY).encode())
    assert get(client, c.id)["signature"] != before["signature"] == get(client, c.id, as_of=when)["signature"]


def test_doubtful_readings_are_marked(client, case, monkeypatch):  # noqa: F811
    c = case()
    c.send("estimate", "empty.json", b"{}")
    c.send("invoice", "scan.pdf", scan([["Mill Rd Motors"], ["Invoice number: INV-7"], ["Invoice date: 05/03/2026"], ["Total: 900.00"]]))
    found = {f["filename"]: x["warn"] for x in lines(get(client, c.id), "What the files say") for f in x["sources"]}
    assert "could not be read" in found["empty.json"] and found["scan.pdf"]


def test_an_empty_claim_still_has_a_summary(client, case):  # noqa: F811
    c = case()
    v = get(client, c.id)
    assert "no files" in v["opening"] and "No decision has been recorded." in [x["text"] for x in lines(v)]
    assert "DRAFT. No person has checked this." in pdf_text(client, c.id)


# ---------- signing ----------

def test_a_person_signs_and_what_they_leave_out_stays_visible(client, case):  # noqa: F811
    c = case()
    out = lines(get(client, c.id))[1]
    r = sign(client, c.id, left_out=[out["key"]], overview="In short: <script>alert(1)</script>")
    assert r.status_code == 201, r.text
    s = get(client, c.id)["signed"]
    assert s["signed_by"].startswith("Ada") and s["assessment"] == VIEW and not s["out_of_date"]
    assert [x["text"] for x in s["left_out"]] == [out["text"]] and out["key"] not in [x["key"] for x in lines(s)]
    text = pdf_text(client, c.id)
    assert VIEW in text and "Left out by Ada" in text and "<script>alert(1)</script>" in text and "DRAFT" not in text
    event = client.get(f"/cases/{c.id}/audit", headers=auth(client, "ada")).json()[-1]
    assert event["type"] == "summary.signed" and event["actor"] == "ada" and client.get(f"/cases/{c.id}/audit/verify", headers=auth(client, "ada")).json()["ok"]
    assert "summaries" not in client.get(f"/cases/{c.id}", headers=auth(client, "ada")).json()


def test_a_signed_summary_never_changes_but_says_what_is_new(client, case):  # noqa: F811
    c = case()
    sign(client, c.id)
    first = get(client, c.id)["signed"]
    c.send("policy", "p.json", json.dumps(POLICY).encode())
    s = get(client, c.id)["signed"]
    assert s["out_of_date"] and s["sections"] == first["sections"]
    assert any("POL-1" in t and t.startswith("Policy") for t in s["added"]) and any("policy" in t.lower() for t in s["removed"])
    assert "has changed since this was signed" in pdf_text(client, c.id)
    assert sign(client, c.id, "sam").status_code == 201
    v = get(client, c.id)
    assert v["times_signed"] == 2 and v["signed"]["signed_by"].startswith("Sam") and not v["signed"]["out_of_date"]


def test_a_decision_makes_the_summary_out_of_date(client, case):  # noqa: F811
    c = case()
    sign(client, c.id)
    c.post(f"/cases/{c.id}/decisions", {"kind": "settlement", "outcome": "approve", "amount": 1250.5, "rationale": "rear only"})
    s = get(client, c.id)["signed"]
    assert any("£1,250.50" in t and "Ada" in t for t in s["added"])


def test_nobody_signs_what_they_have_not_seen(client, case):  # noqa: F811
    c = case()
    old = get(client, c.id)["signature"]
    c.send("policy", "p.json", json.dumps(POLICY).encode())
    assert sign(client, c.id, signature=old).status_code == 409
    for wrong in ({"assessment": " "}, {"assessment": "ok"}, {"overview": "  "}, {"left_out": ["nothing"]}):
        assert sign(client, c.id, **wrong).status_code == 400, wrong
    assert sign(client, c.id, assessment="x" * 10_001).status_code == 422
    assert [sign(client, c.id, u).status_code for u in ("otto", "svc-nba")] == [403, 403]
    assert get(client, c.id)["signed"] is None


def test_a_long_summary_runs_over_pages(client, case):  # noqa: F811
    c = case()
    assert sign(client, c.id, assessment=" ".join(f"w{n}" for n in range(1500))).status_code == 201
    text = pdf_text(client, c.id)
    words = set(text.split())
    assert [n for n in range(1500) if f"w{n}" not in words] == [] and "page 2 of" in text  # nothing is lost at a page break


def test_the_file_name_is_safe():
    assert summary.filename({"claim_number": '../a"b\r\nc', "signed": None}).startswith("___a_b__c-summary-draft-")


def test_ai_findings_name_their_files_and_say_when_they_are_old(client, hero):
    with session_scope() as s:
        st = state(s, hero)
    ev = next(iter(st["evidence"].values()))
    newest = max(e["seq"] for e in st["evidence"].values())
    st["investigation"] = {"status": "done", "seq": newest + 1, "findings": [
        {"statement": "The bumper was already worn.", "evidence": [{"source": ev["filename"], "quote": "worn", "evidence_id": ev["evidence_id"]}]}]}

    def found():
        return next(x for s in summary.sections(st) for x in s["lines"] if "already worn" in x["text"])
    assert [f["filename"] for f in found()["sources"]] == [ev["filename"]] and found()["warn"] is None
    st["investigation"]["seq"] = newest - 1
    assert "run the investigation again" in found()["warn"]
