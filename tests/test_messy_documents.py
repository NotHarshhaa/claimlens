"""The measured document set, as a floor: layouts that work keep working, and nothing wrong passes without a warning."""
import subprocess
import sys
from pathlib import Path

import pytest

from app import forms, reading

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "evals"), str(ROOT / "scripts")]
import measure_documents  # noqa: E402
import messy  # noqa: E402


def facts(kind, *rows):
    found, problems = forms.read(kind, [list(rows)])
    return {f["field"]: f for f in found}, problems


@pytest.mark.parametrize("name", messy.PRACTICE)
def test_practice_layouts_are_read_in_full(name):
    r = measure_documents.one(("practice", name, "original PDF"))
    assert {f: v for f, v in r["fields"].items() if v[0] != "right"} == {}
    assert r["sum"] is None or r["sum"]["did"] == r["sum"]["should"]


def test_held_out_layouts_do_not_get_worse_and_never_mislead():
    s = measure_documents.score([measure_documents.one(("held_out", name, "original PDF")) for name in messy.HELD_OUT])
    assert s["right"] >= 25 and s["wrong_quiet"] == 0 and s["false_alarms"] == 0 and s["bad_sums_found"] == s["bad_sums"]


def test_the_timing_claims_hold_exactly_the_planted_problems():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "timing_kit.py"), "--check"], capture_output=True, text=True, encoding="utf-8", timeout=240)
    assert r.returncode == 0 and r.stdout.count("FOUND") == 10, r.stdout + r.stderr[-2000:]


@pytest.mark.parametrize("text, time", [
    ("about 6.40pm", "18:40"), ("1840 hrs", "18:40"), ("18:40:00", "18:40"), ("12.05 am", "00:05"), ("7 pm", "19:00"), ("£18.40", None),
    ("on 03.03.2026", None), ("25:10", None), ("between 18:10 and 18:40", None), ("13.30pm", None)])
def test_times_as_people_write_them(text, time):
    assert forms.time_in(text) == time


def test_a_detail_without_a_label_waits_for_a_person():
    got, _ = facts("police_report", "We attended a collision on Mill Road at 6.40pm on 3 March 2026.", "The car was AB12 CDE.")
    assert got["police_incident_date"]["value"] == "2026-03-03" and got["police_incident_time"]["value"] == "18:40"
    assert all(f["unconfirmed"] for f in got.values())


def test_two_candidates_without_a_label_are_never_chosen_between():
    got, _ = facts("police_report", "The collision was on 3 March 2026.", "Another caller said the accident was on 4 March 2026.")
    assert "police_incident_date" not in got
    got, _ = facts("invoice", "Printed 6 March 2026", "Work done 5 March 2026", "Door   100.00", "Total   100.00")
    assert "invoice_date" not in got


def test_a_heading_row_over_items_is_not_taken_for_the_total():
    got, _ = facts("invoice", "Date   Description   Total", "01/03/2026   Rear bumper   100.00", "02/03/2026   Labour   50.00", "Grand total   150.00")
    assert got["invoice_total"]["value"] == "150.00" and got["invoice_line_sum"]["value"] == 150


@pytest.mark.parametrize("rows", [
    ["Date   Reg   Total", "01/03/2026   AB12 CDE   100.00", "Grand total   100.00"],
    ["Date   Ref   Description", "01/03/2026   77   Rear bumper", "Grand total   100.00"],
    ["Date   Description   Total", "01/03/2026   Rear bumper   100.00", "Grand total   100.00"]])
def test_the_day_of_one_job_is_not_taken_for_the_date_of_the_bill(rows):
    got, _ = facts("invoice", *rows)
    assert "invoice_number" not in got and ("invoice_date" not in got or got["invoice_date"].get("unconfirmed"))
    got, _ = facts("invoice", "Invoice date: 12/03/2026", *rows)
    assert got["invoice_date"]["value"] == "12/03/2026"


def test_a_year_that_runs_into_the_time_is_still_the_year():
    assert reading.dates_in("07/03/2614:22") == ["2026-03-07"] and reading.dates_in("07/03/2026 14:22") == ["2026-03-07"]


def test_an_engineer_report_that_is_silent_on_earlier_damage_says_so():
    found, _ = forms.read("expert_report", [["Date of inspection: 10/03/2026", "The scuffs on the front bumper are old."]])
    _, problems, unreadable = reading.check("expert_report", found, "words")
    assert not unreadable and "earlier damage" in problems[0]


@pytest.mark.parametrize("label, answer, value", [
    ("Consistent with accident:", "Yes", True), ("Is the damage consistent with the reported accident?", "Yes", True), ("Consistent with loss:", "No, the height is wrong", False),
    ("Consistent with accident:", "Unable to determine", None), ("Consistent with accident:", "No opinion", None), ("Consistent with accident:", "Not known", None),
    ("Is the damage inconsistent with the reported accident?", "Yes", None), ("Is the damage not consistent with the reported accident?", "Yes", None),
    ("Not consistent with accident:", "Yes", None), ("Consistent with accident:", "N/A", None)])
def test_an_expert_answer_is_never_turned_round_or_guessed(label, answer, value):
    found, unsure = forms.read("expert_report", [[f"{label} {answer}", "Date of inspection: 10/03/2026"]])
    got = {f["field"]: f["value"] for f in found}
    assert got.get("expert_consistent_with_loss") is value
    _, problems, _ = reading.check("expert_report", found, "words", unsure)
    assert value is not None or "the damage fits the loss" in " ".join(problems)


@pytest.mark.parametrize("answer, parts, sure", [
    ("Front bumper scuffed, N/S front wing dented", ["front_bumper", "wing"], True), ("front_bumper", ["front_bumper"], True), ("None visible", [], True),
    ("No previous damage", [], True), ("Corrosion under the sill", ["Corrosion under the sill"], False), ("Unable to determine", None, True), ("Not assessed", None, True)])
def test_earlier_damage_is_only_taken_from_a_clear_answer(answer, parts, sure):
    got, unsure = facts("expert_report", f"Pre-accident damage: {answer}")
    if parts is None:
        assert "expert_pre_existing_parts" not in got and "earlier damage is not clear" in unsure["expert_pre_existing_parts"]
    else:
        assert got["expert_pre_existing_parts"]["value"] == parts and bool(got["expert_pre_existing_parts"].get("unconfirmed")) is not sure


def test_a_short_part_name_in_capitals_is_not_taken_for_a_work_code():
    got, _ = facts("estimate", "ROOF   Repair   100.00", "DOOR   Paint   50.00", "WING   Fit   40.00", "RPL   Bonnet   10.00", "Grand total   200.00")
    assert got["estimate_parts"]["value"] == ["bonnet", "door", "roof", "wing"] and got["estimate_line_sum"]["value"] == 200


def test_two_dates_or_times_in_one_sentence_still_count_as_two():
    got, _ = facts("police_report", "The collision was on 3 March 2026 or 4 March 2026. The accident was on 5 March 2026.")
    assert "police_incident_date" not in got
    got, _ = facts("police_report", "The collision was on 3 March 2026 at 18:10 or 18:40. The accident of 3 March 2026 was logged at 19:00.")
    assert got["police_incident_date"]["value"] == "2026-03-03" and "police_incident_time" not in got


def test_the_day_a_web_page_was_printed_is_not_the_day_of_the_crash():
    got, _ = facts("police_report", "https://reports.example/incident/88120 printed 22/03/2026", "Incident number   88120")
    assert "police_incident_date" not in got


def test_short_lines_of_a_letter_are_not_one_sentence():
    got, _ = facts("police_report", "Date: 19 March 2026", "Dear Sir", "Collision on 3 March 2026", "Officers went to the junction after a call from a member of the public and spoke to both drivers.")
    assert got["police_incident_date"]["value"] == "2026-03-03"
