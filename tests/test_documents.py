"""Documents as people really send them: any layout, scans, phone photos, iPhone files. And a person has the last word."""
import io
import json
import uuid

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageFilter

from app import ai, forms, ocr, reading, worker
from tests.conftest import auth

GARAGE = [["ABC Motors Ltd", "01234 567890"], ["Invoice No: INV-2291", "Date: 14/03/2026"], ["Reg No", "AB12 CDE"],
          ["Description", "Qty", "Price"], ["Rear bumper", "1", "450.00"], ["N/S tail light", "1", "120.00"],
          ["Labour", "3", "£180.00"], ["Sub Total", "", "£750.00"], ["VAT @ 20%", "", "£150.00"], ["Grand Total", "", "£900.00"]]
POLICE = [["METROPOLITAN POLICE"], ["Crime Ref: 4412/26"], ["Date of incident: 05/03/2026"], ["Time of incident: 18:40"], ["VRM: AB12 CDE"]]


def pdf(rows):
    with pymupdf.open() as doc:
        page = doc.new_page()
        for y, row in enumerate(rows):
            for x, cell in zip((50, 300, 430) if len(row) != 2 else (50, 300), row):
                page.insert_text((x, 60 + 18 * y), cell, fontsize=10)
        return doc.tobytes()


def picture(rows, fmt="PNG", angle=0.0, rough=False):
    with pymupdf.open(stream=pdf(rows)) as doc:
        im = Image.open(io.BytesIO(doc[0].get_pixmap(dpi=170).tobytes("png"))).convert("RGB")
    im = im.crop((0, 0, im.width, im.height // 2))
    if angle:
        im = im.rotate(angle, expand=True, fillcolor="white")
    if rough:
        px = np.asarray(im.filter(ImageFilter.GaussianBlur(.8))).astype(int)
        noise = np.random.default_rng(1).normal(0, 14, (*px.shape[:2], 1)).astype(int)
        im = Image.fromarray((px + noise).clip(0, 255).astype("uint8"))
    out = io.BytesIO()
    im.save(out, fmt)
    return out.getvalue()


def scan(rows, **how):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_image(pymupdf.Rect(0, 0, 595, 421), stream=picture(rows, **how))
        return doc.tobytes()


@pytest.fixture
def claim(client):
    ada = auth(client, "ada")

    class Claim:
        id = client.post("/cases", headers=ada, json={
            "claim_number": f"DOC-{uuid.uuid4().hex[:8]}", "claim_type": "motor_collision", "policy_number": "POL-1",
            "loss_time": "2026-03-03T18:40:00", "loss_location": "Mill Rd"}).json()["case_id"]

        def add(self, kind, name, data):
            r = client.post(f"/cases/{self.id}/evidence", headers=ada, data={"kind": kind}, files={"file": (name, data)})
            assert r.status_code == 201, r.text
            self.last = r.json()["evidence_id"]
            return self.view()

        def view(self):
            worker.run_until_idle()
            self.st = client.get(f"/cases/{self.id}", headers=ada).json()
            self.ev = self.st["evidence"][self.last]
            self.open = {i["key"].split(":")[0]: i for i in self.st["issues"].values() if i["status"] == "open"}
            return {f["field"]: f for f in self.st["facts"] if f["evidence_id"] == self.last and f["status"] == "current"}

        def confirm(self, values=None, note=None, user="ada"):
            return client.post(f"/cases/{self.id}/evidence/{self.last}/confirm", headers=auth(client, user),
                               json={"values": values or {}, "note": note})
    return Claim()


def values(facts):
    return {k: f["value"] for k, f in facts.items()}


# ---------- layouts ----------

@pytest.mark.parametrize("kind", ["invoice", "estimate"])
def test_a_normal_garage_bill_is_read(claim, kind):
    rows = [[c.replace("Invoice", kind.capitalize()) for c in r] for r in GARAGE]
    facts = claim.add(kind, "bill.pdf", pdf(rows))
    got = values(facts)
    assert got[f"{kind}_total"] == 900 and got[f"{kind}_line_sum"] == 900 and got[f"{kind}_date"] == "2026-03-14"
    assert got[f"{kind}_parts"] == ["rear_bumper", "rear_light_left"] and got["vehicle_registration"] == "AB12 CDE"
    assert facts[f"{kind}_date"]["locator"]["as_written"] == "14/03/2026"
    assert not claim.ev.get("read_problems") and not {"arith", "confirm", "unread"} & set(claim.open)


def test_a_bill_that_does_not_add_up_is_a_finding_marked_as_unconfirmed(claim):
    facts = claim.add("invoice", "bill.pdf", pdf([*GARAGE[:-1], ["Grand Total", "", "£990.00"]]))
    assert facts["invoice_line_sum"]["unconfirmed"] and claim.open["arith"]["detail"]["unconfirmed"]
    assert claim.confirm().status_code == 201
    claim.view()
    assert "confirm" not in claim.open and not claim.open["arith"]["detail"].get("unconfirmed")


def test_a_uk_date_on_a_police_report_is_compared_with_the_claim(claim):
    got = values(claim.add("police_report", "met.pdf", pdf(POLICE)))
    assert got["police_incident_date"] == "2026-03-05" and got["police_report_number"] == "4412/26"
    assert claim.open["report-date"]["title"].startswith("Police report gives a different accident date")


def test_other_peoples_vehicles_are_not_taken_for_the_insured_one(claim):
    claim.add("policy", "p.json", json.dumps({"policy_number": "POL-1", "start": "2025-06-01", "end": "2026-05-31",
                                              "vehicle_registration": "AB12 CDE"}).encode())
    got = values(claim.add("police_report", "two.pdf", pdf([*POLICE[:-1], ["VRM: ZZ99 ZZZ"], ["Vehicle 2 is a blue car, AB12 CDE"]])))
    assert got["vehicles_mentioned"] == ["AB12CDE", "ZZ99ZZZ"] and "vehicle_registration" not in got
    assert "vehicle-reg" not in claim.open
    claim.add("police_report", "none.pdf", pdf([*POLICE[:-1], ["VRM: ZZ99 ZZZ"], ["VRM: KL11 MNO"]]))
    assert "None of the vehicles" in claim.open["vehicle-reg"]["title"]


def test_a_policy_schedule_pdf_is_read(claim):
    got = values(claim.add("policy", "schedule.pdf", pdf([["Policy Number: POL-1"], ["Period of insurance: 1st June 2025 to 31 May 2026"],
                                                         ["Registration mark", "AB12 CDE"]])))
    assert (got["policy_start"], got["policy_end"]) == ("2025-06-01", "2026-05-31") and not claim.ev.get("read_problems")


def test_two_different_totals_are_left_for_a_person(claim):
    got = values(claim.add("invoice", "two.pdf", pdf([*GARAGE[:7], ["Total", "", "£750.00"], ["Total", "", "£900.00"]])))
    assert "invoice_total" not in got and "more than one total: £750.00 and £900.00" in claim.ev["read_problems"][0]


@pytest.mark.parametrize("text, day", [
    ("05/03/2026", "2026-03-05"), ("5.3.26", "2026-03-05"), ("Thursday 5th March 2026 at 18:40", "2026-03-05"), ("5 Mar 26", "2026-03-05"),
    ("March 5, 2026", "2026-03-05"), ("03/25/2026", "2026-03-25"), ("2026-03-05T10:00:00", "2026-03-05T10:00:00"),
    ("31/02/2026", None), ("1/3/2026 or 2/3/2026", None), ("last week", None), ("01234 567890", None), ("12/2026", None)])
def test_dates_as_people_write_them(text, day):
    assert reading.parse_date(text) == day


@pytest.mark.parametrize("words, part", [
    ("N/S headlamp unit", "headlight_left"), ("OSR tail light", None), ("O/S/R tail light", "rear_light_right"), ("rear light", None),
    ("Boot lid", "tailgate"), ("Rear bumper cover", "rear_bumper"), ("rear_bumper", "rear_bumper"), ("Labour 3 hrs", None), ("Paint", None)])
def test_billed_items_get_the_names_used_for_photos(words, part):
    assert forms.part_name(words) == part


# ---------- scans and pictures ----------

@pytest.mark.parametrize("name, data", [
    ("scan.pdf", lambda: scan(GARAGE)), ("photo.jpg", lambda: picture(GARAGE, "JPEG")),
    ("IMG_1.HEIC", lambda: picture(GARAGE, "HEIF")), ("sideways.png", lambda: picture(GARAGE, angle=90)),
    ("upside_down.png", lambda: picture(GARAGE, angle=180)), ("tilted.pdf", lambda: scan(GARAGE, angle=-4))])
def test_a_scan_is_read_and_waits_for_a_person(claim, name, data):
    facts = claim.add("invoice", name, data())
    got = values(facts)
    assert got["invoice_total"] == 900 and got["invoice_line_sum"] == 900 and got["invoice_date"] == "2026-03-14"
    assert all(f["unconfirmed"] for f in facts.values()) and "a person to confirm" in claim.open["confirm"]["title"]
    assert claim.confirm().status_code == 201
    assert not any(f.get("unconfirmed") for f in claim.view().values()) and "confirm" not in claim.open


def test_a_misread_amount_on_a_rough_scan_never_passes_quietly(claim):
    """OCR can take £900.00 for £900.03 on a noisy page. That is why its values wait, and why the lines are added up."""
    facts = claim.add("invoice", "rough.pdf", scan(GARAGE, angle=1.2, rough=True))
    assert facts["invoice_line_sum"]["value"] == 900 and all(f["unconfirmed"] for f in facts.values())
    if facts["invoice_total"]["value"] != 900:
        assert claim.open["arith"]["detail"]["unconfirmed"]
        claim.confirm({"invoice_total": "£900.00"})
        claim.view()
    else:
        claim.confirm()
        claim.view()
    assert "arith" not in claim.open and "confirm" not in claim.open


def test_a_scanned_statement_is_read_and_can_be_searched(claim, client):
    facts = claim.add("witness_statement", "statement.pdf", scan([["It was raining at 18:40 on Mill Rd."]]))
    assert facts["weather"]["value"] == "rain" and facts["weather"]["unconfirmed"]
    hits = client.post(f"/cases/{claim.id}/search", headers=auth(client, "ada"), json={"query": "raining Mill Rd"}).json()["hits"]
    assert hits[0]["filename"] == "statement.pdf"


def test_a_picture_with_no_words_is_flagged(claim):
    out = io.BytesIO()
    Image.new("RGB", (300, 300), "red").save(out, "PNG")
    claim.add("police_report", "red.png", out.getvalue())
    assert claim.ev["unreadable"] and "gap" in claim.open


def test_an_iphone_photo_of_the_damage_is_accepted_and_shown_as_jpeg(claim, client):
    claim.add("photo", "IMG_2.HEIC", picture([["x"]], "HEIF"))
    url, ada = f"/evidence/{claim.last}/file", auth(client, "ada")
    shown, original = client.get(url + "?preview=true", headers=ada), client.get(url, headers=ada)
    assert shown.headers["content-type"] == "image/jpeg" and Image.open(io.BytesIO(shown.content)).format == "JPEG"
    assert Image.open(io.BytesIO(original.content)).format == "HEIF"


def test_a_file_is_only_read_from_its_picture_once(claim, monkeypatch):
    claim.add("invoice", "once.pdf", scan(GARAGE))
    monkeypatch.setattr(ocr, "read_image", lambda im: 1 / 0)
    from app import extractors
    from app.db import session_scope
    from app.models import EvidenceVersion
    with session_scope() as s:
        assert "INV-2291" in extractors.document_text("invoice", s.get(EvidenceVersion, claim.last).path)


# ---------- the AI helps with unusual wording ----------

LETTER = [["Dear Sirs, we attended the crash which took place on the evening of 5 March 2026."], ["Our log is 99-A. Letter written 9 March 2026."]]


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(ai, "settings", type(ai.settings)(**{**ai.settings.__dict__, "ai_mode": "openai"}))
    monkeypatch.setattr(ai, "can_see", lambda: False)
    seen = {"calls": 0, "facts": []}

    def answer(text, system):
        seen.update(calls=seen["calls"] + 1, text=text, system=system)
        if isinstance(seen["facts"], Exception):
            raise seen["facts"]
        return seen["facts"], 1, 1
    monkeypatch.setattr(ai, "_openai_extract", answer)
    return seen


def said(field, value, quote):
    return {"field": field, "value": value, "quote": quote}


def test_the_ai_finds_what_labels_miss_and_a_person_confirms(claim, model):
    model["facts"] = [said("police_incident_date", "2026-03-05", "took place on the evening of 5 March 2026")]
    facts = claim.add("police_report", "letter.pdf", pdf(LETTER))
    f = facts["police_incident_date"]
    assert f["value"] == "2026-03-05" and f["unconfirmed"] and f["epistemic_type"] == "AI_INFERENCE"
    assert "report-date" in claim.open and claim.open["report-date"]["detail"]["unconfirmed"]


@pytest.mark.parametrize("fact", [
    said("police_incident_date", "2026-03-04", "took place on the evening of 5 March 2026"),   # value is not in the quote
    said("police_incident_date", "2026-03-05", "the crash happened on 5 March 2026"),          # quote is not in the file
    said("decision", "approve", "Dear Sirs"), said("police_incident_date", "2026-03-05", "")])
def test_the_ai_cannot_change_or_invent_a_value(claim, model, fact):
    model["facts"] = [fact]
    assert not claim.add("police_report", f"{uuid.uuid4().hex}.pdf", pdf([*LETTER, [uuid.uuid4().hex]]))
    assert claim.ev["unreadable"]


def test_the_ai_reads_the_lines_of_an_unusual_bill(claim, model):
    model["facts"] = [said("invoice_line", "450", "To supplying one new rear bumper at 450 pounds"),
                      said("invoice_line", "180", "and fitting it at 180 pounds"), said("invoice_total", "700", "We ask for 700 pounds in all")]
    got = values(claim.add("invoice", "prose.pdf", pdf([["To supplying one new rear bumper at 450 pounds"], ["and fitting it at 180 pounds"],
                                                       ["We ask for 700 pounds in all"]])))
    assert got["invoice_line_sum"] == 630 and got["invoice_parts"] == ["rear_bumper"] and claim.open["arith"]["detail"]["unconfirmed"]


def test_the_ai_is_not_asked_when_the_labels_are_enough(claim, model):
    claim.add("police_report", "met.pdf", pdf(POLICE))
    assert model["calls"] == 0


def test_when_the_ai_is_down_the_rest_is_kept_and_can_be_tried_again(claim, client, model):
    rows = [["Crime Ref: 77/26"], *LETTER, [uuid.uuid4().hex]]
    model["facts"] = RuntimeError("busy")
    facts = claim.add("police_report", "later.pdf", pdf(rows))
    assert facts["police_report_number"]["value"] == "77/26" and claim.ev["can_retry"]
    model["facts"] = [said("police_incident_date", "2026-03-05", "on the evening of 5 March 2026")]
    assert client.post(f"/cases/{claim.id}/evidence/{claim.last}/retry", headers=auth(client, "ada")).status_code == 202
    facts = claim.view()
    assert set(facts) == {"police_report_number", "police_incident_date"} and not claim.ev["read_problems"]
    assert sum(f["field"] == "police_report_number" and f["status"] == "current" for f in claim.st["facts"]) == 1


# ---------- a person has the last word ----------

def test_a_person_corrects_a_misread_value(claim):
    claim.add("police_report", "scan.pdf", scan(POLICE))
    assert "report-date" in claim.open
    assert claim.confirm({"police_incident_date": "3 March 2026"}).status_code == 201
    f = claim.view()["police_incident_date"]
    assert f["value"] == "2026-03-03" and f["epistemic_type"] == "USER_INPUT" and "report-date" not in claim.open
    assert claim.confirm().status_code == 409  # nothing is waiting any more


def test_a_person_fills_in_an_unreadable_file(claim):
    claim.add("police_report", "odd.pdf", pdf([["See attached."]]))
    assert claim.ev["missing"] == ["police_incident_date"] and "gap" in claim.open
    for wrong, says in (({}, "or write a note"), ({"police_incident_date": "tuesday"}, "not a date"), ({"decision": "pay"}, "not a detail")):
        r = claim.confirm(wrong)
        assert r.status_code == 400 and says in r.json()["detail"]
    assert claim.confirm({"police_incident_date": "03/03/2026"}, user="otto").status_code == 403
    assert claim.confirm({"police_incident_date": "03/03/2026"}).status_code == 201
    claim.view()
    assert not claim.ev["unreadable"] and "gap:police_report" not in {k for k, i in claim.st["issues"].items() if i["status"] == "open"}


def test_a_note_can_explain_why_a_value_cannot_be_given(claim, client):
    claim.add("police_report", "odd.pdf", pdf([["See attached."]]))
    assert claim.confirm(note="Police confirm by phone there is no date").status_code == 201
    claim.view()
    assert "unread" not in claim.open and claim.ev["confirmed_by"] == "ada"
    log = client.get(f"/cases/{claim.id}/audit", headers=auth(client, "otto")).json()
    assert [e["payload"]["not_given"] for e in log if e["type"] == "evidence.confirmed"] == [["police_incident_date"]]
