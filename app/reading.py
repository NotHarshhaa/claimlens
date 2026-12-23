"""Was a file really read? Checks what the extractors found before any rule relies on it.

A value the rules cannot use is left out and reported, never passed on. A file that gave nothing useful is marked
unreadable, so it does not count as received evidence and a person is asked to look at it.
"""
import math
import re
from datetime import date, datetime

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
    "expert_report": [("expert_pre_existing_parts", "whether there was earlier damage"),
                      ("expert_consistent_with_loss", "whether the damage fits the loss")],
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


_MONTHS = {m: n for n, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_NUMERIC = re.compile(r"(?<![\d/.-])(\d{1,2})\s?([/.-])\s?(\d{1,2})\s?\2\s?(?:((?:19|20)\d{2})(?![\d/:-])|(\d{2})(?=\d{2}:\d{2})|(\d{2})(?![\d/-]))")
_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_WORDED = re.compile(r"(?<!\d)(\d{1,2})\s*(?:st|nd|rd|th)?\s*(?:of\s+)?[-/ ]?([a-z]{3,9})\.?,?[-/ ]?\s*(\d{4}|\d{2})(?!\d)"
                     r"|(?<![a-z])([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})(?!\d)", re.I)


def dates_in(text) -> list[str]:
    """Every date in a piece of text as YYYY-MM-DD, in order. 05/03/2026 is 5 March, as written in the UK."""
    text, found = str(text), []

    def add(at, y, m, d):
        try:
            found.append((at, date(int(y) + (2000 if int(y) < 100 else 0), m, int(d)).isoformat()))
        except ValueError:
            pass  # 31 February and the like
    for m in _ISO.finditer(text):
        add(m.start(), m[1], int(m[2]), m[3])
    for m in _NUMERIC.finditer(text):
        day, month = int(m[1]), int(m[3])
        if month > 12 >= day:  # only possible with the month first
            day, month = month, day
        add(m.start(), m[4] or m[5] or m[6], month, day)  # m[5]: a time printed straight after a two-digit year
    for m in _WORDED.finditer(text):
        day, word, year = (m[1], m[2], m[3]) if m[1] else (m[5], m[4], m[6])
        month = _MONTHS.get(word[:3].lower())
        if month and "january february march april may june july august september sept october november december".find(word.lower()) >= 0:
            add(m.start(), year, month, day)
    return [d for _, d in sorted(found)]


def parse_date(value) -> str | None:
    """One date as YYYY-MM-DD (or the full time when it is already in that form), or None when it is missing or unclear."""
    if is_date(value):
        return str(value)
    found = set(dates_in(value))
    return found.pop() if len(found) == 1 else None


def is_gps(value) -> bool:
    return (isinstance(value, (list, tuple)) and len(value) == 2 and all(money(v) is not None for v in value)
            and all(isinstance(v, (int, float)) for v in value) and abs(value[0]) <= 90 and abs(value[1]) <= 180)


def _short(value) -> str:
    text = str(value)
    return text if len(text) <= 40 else text[:39] + "\u2026"


def missing(kind: str, facts: list[dict]) -> list[str]:
    """Fields the checks need that are not among these facts."""
    found = {f["field"] for f in facts}
    if kind == "valuation":
        return [] if found & {"rebuild_cost", "contents_value"} else ["rebuild_cost", "contents_value"]
    return [field for field, _ in EXPECTED.get(kind, []) if field not in found]


def check(kind: str, facts: list[dict], text: str | None = None, unsure: dict[str, str] | None = None) -> tuple[list[dict], list[str], bool]:
    """(usable facts, problems in plain words, unreadable). `text` is the file's text where the text itself matters."""
    unsure = unsure or {}  # field -> why no value was taken for it
    good, problems, mentioned = [], list(unsure.values()), set(unsure)
    for f in facts:
        field, value = f["field"], f["value"]
        name = field.replace("_", " ")
        problem = None
        if field == "phash" and kind != "photo":
            continue
        if field in MONEY:
            amount = money(value)
            problem = f'The {name} "{_short(value)}" is not an amount the app understands' if amount is None else None
            if not isinstance(value, (int, float)):
                f = {**f, "value": amount, "locator": {**(f.get("locator") or {}), "as_written": _short(value)}}
        elif field in DATES and not is_date(value):
            day = parse_date(value)
            problem = f'The {name} "{_short(value)}" is not a date the app understands' if day is None else None
            f = {**f, "value": day, "locator": {**(f.get("locator") or {}), "as_written": _short(value)}}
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
    if kind in ("photo", "video", "witness_statement", "policy_wording", "claim_form"):
        return good, problems, False  # these are useful even when no single detail stands out
    if not good:
        return good, problems or [NOTHING_FOUND], True
    if kind == "valuation" and not found & {"rebuild_cost", "contents_value"} and not mentioned:
        problems.append("Could not find the rebuild cost or the contents value")
    absent = [words for field, words in EXPECTED.get(kind, []) if field not in found | mentioned]
    if absent:
        problems.append(f"Could not find {' or '.join(absent)}")
    return good, problems, False
