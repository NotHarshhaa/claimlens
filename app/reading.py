"""Was a file really read? Checks what the extractors found before any rule relies on it.

A value the rules cannot use is left out and reported, never passed on. A file that gave nothing useful is marked
unreadable, so it does not count as received evidence and a person is asked to look at it.
"""
import math
import re
from datetime import datetime

MONEY = {"invoice_total", "estimate_total", "item_list_total", "invoice_line_sum", "estimate_line_sum",
         "item_list_line_sum", "rebuild_cost", "contents_value", "policy_buildings_sum_insured",
         "policy_contents_sum_insured"}
DATES = {"capture_time", "video_creation_time", "police_incident_date", "fire_incident_date", "invoice_date",
         "estimate_date", "valuation_date", "expert_inspection_date", "policy_start", "policy_end"}
LISTS = {"visible_damage_parts", "invoice_parts", "estimate_parts", "item_list_parts", "expert_pre_existing_parts",
         "policy_covers"}
_LINES = [("{}_total", "the total"), ("{}_line_sum", "the amount of every line")]
# What the checks need from each kind of file: field -> how to name it to a person.
EXPECTED = {
    **{k: [(f.format(k), words) for f, words in _LINES] for k in ("invoice", "estimate", "item_list")},
    "police_report": [("police_incident_date", "the incident date")],
    "fire_report": [("fire_incident_date", "the incident date")],
    "policy": [("policy_policy_number", "the policy number"), ("policy_start", "the start date"),
               ("policy_end", "the end date")],
    "video_metadata": [("video_creation_time", "the recording time")],
}
NOTHING_FOUND = "None of the expected details could be found in it"


def money(value) -> float | None:
    """A sum of money as people write it (1200, "1,200.00", "£1,200", "GBP 1200"), or None. Never a guess."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    text = re.sub(r"GBP|\u00a3|\s", "", str(value), flags=re.I)
    if not re.fullmatch(r"-?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?", text):
        return None
    return float(text.replace(",", ""))


def is_date(value) -> bool:
    try:
        datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def is_gps(value) -> bool:
    return (isinstance(value, (list, tuple)) and len(value) == 2 and all(money(v) is not None for v in value)
            and all(isinstance(v, (int, float)) for v in value) and abs(value[0]) <= 90 and abs(value[1]) <= 180)


def _short(value) -> str:
    text = str(value)
    return text if len(text) <= 40 else text[:39] + "\u2026"


def check(kind: str, facts: list[dict], text: str | None = None) -> tuple[list[dict], list[str], bool]:
    """(usable facts, problems in plain words, unreadable). `text` is the file's text where the text itself matters."""
    good, problems, mentioned = [], [], set()
    for f in facts:
        field, value = f["field"], f["value"]
        name = field.replace("_", " ")
        problem = None
        if field == "phash" and kind != "photo":
            continue
        if field in MONEY:
            amount = money(value)
            problem = f'The {name} "{_short(value)}" is not an amount the app understands' if amount is None else None
            f = {**f, "value": value if isinstance(value, (int, float)) else amount}
        elif field in DATES and not is_date(value):
            problem = f'The {name} "{_short(value)}" is not a date the app understands'
        elif field == "gps" and not is_gps(value):
            problem = f'The location "{_short(value)}" is not a latitude and longitude'
        elif field in LISTS and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            problem = f"The {name} is not a list of names"
        if problem:
            problems.append(f"{problem}, so it was not checked")
            mentioned.add(field)
        else:
            good.append(f)

    found = {f["field"] for f in good}
    if text is not None and not text.strip():
        return good, ["It has no readable text. It may be a scan or a picture"], True
    if kind == "video" and not any(f["field"] == "video_frame_count" and f["value"] > 0 for f in good):
        return [], ["No picture could be read from the video"], True
    if kind in ("photo", "video", "witness_statement", "policy_wording"):
        return good, problems, False  # these are useful even when no single detail stands out
    if not good:
        return good, problems or [NOTHING_FOUND], True
    if kind == "valuation" and not found & {"rebuild_cost", "contents_value"} and not mentioned:
        problems.append("Could not find the rebuild cost or the contents value")
    missing = [words for field, words in EXPECTED.get(kind, []) if field not in found | mentioned]
    if missing:
        problems.append(f"Could not find {' or '.join(missing)}")
    return good, problems, False
