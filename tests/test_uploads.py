"""Uploads: the file must fit its type, and a wrong type can be corrected without losing the file."""
import io
import uuid

import pytest
from PIL import Image

from tests.conftest import auth

RAIN = b"It was raining and the road was wet when the van hit the car at 18:40."


def picture():
    out = io.BytesIO()
    Image.new("RGB", (32, 32), "red").save(out, "JPEG")
    return out.getvalue()


@pytest.fixture
def send(client):
    ada = auth(client, "ada")
    case = client.post("/cases", headers=ada, json={
        "claim_number": f"UP-{uuid.uuid4().hex[:8]}", "claim_type": "motor_collision", "policy_number": "POL-1",
        "loss_time": "2026-03-03T18:40", "loss_location": "Mill Rd", "description": "Hit from behind"}).json()["case_id"]

    def go(kind, name, data, **extra):
        return client.post(f"/cases/{case}/evidence", headers=ada, data={"kind": kind, **extra}, files={"file": (name, data)})

    def view():
        client.post("/admin/run-worker", headers=ada)
        return client.get(f"/cases/{case}", headers=ada).json()
    go.view = view
    return go


@pytest.mark.parametrize("kind, name, data", [
    ("photo", "statement.txt", RAIN), ("photo", "report.pdf", b"%PDF-1.7 x"),
    ("estimate", "statement.txt", RAIN), ("invoice", "photo.jpg", b"not a picture"), ("policy", "list.json", b"[1]"),
    ("police_report", "report.txt", RAIN), ("witness_statement", "photo.jpg", b"\0not a picture"),
    ("witness_statement", "report.pdf", b"%PDF-1.7 x")])
def test_a_file_that_does_not_fit_its_type_is_refused(send, kind, name, data):
    r = send(kind, name, data)
    assert r.status_code == 400 and name in r.json()["detail"]
    assert not send.view()["evidence"]


def test_a_wrong_type_can_be_corrected_and_the_file_still_counts(send):
    doc = b'{"number": "1", "total": 10, "lines": [{"part": "door", "amount": 10}]}'
    wrong = send("invoice", "bill.json", doc).json()["evidence_id"]
    right = send("estimate", "bill.json", doc, supersedes=wrong).json()
    st = send.view()
    assert right["duplicate_of"] is None
    assert st["evidence"][wrong]["status"] == "superseded" and st["evidence"][right["evidence_id"]]["status"] == "active"
    assert any(f["field"] == "estimate_total" and f["status"] == "current" for f in st["facts"])
    assert send("estimate", "bill.json", doc).json()["duplicate_of"] == right["evidence_id"]


def test_correcting_a_file_with_itself_is_refused(send):
    first = send("witness_statement", "a.txt", RAIN).json()["evidence_id"]
    assert send("witness_statement", "a.txt", RAIN, supersedes=first).status_code == 400
    assert send.view()["evidence"][first]["status"] == "active"


def test_an_old_version_sent_again_does_not_come_back(send):
    old = send("witness_statement", "a.txt", RAIN).json()["evidence_id"]
    send("witness_statement", "b.txt", RAIN + b" Corrected.", supersedes=old)
    assert send("witness_statement", "a.txt", RAIN).json()["duplicate_of"] == old
