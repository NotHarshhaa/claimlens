"""The case summary: drafted from the record, checked and signed by a person.

No model writes any of it. Each line comes from an event, says what kind of record it is (fact, inference, human decision)
and names its files, so there is nothing in it to make up. The view of the claim is the person's own, in their own words.
A signed summary is kept as it was. If the claim changes later, it says so and lists what is different.
"""
import hashlib
import html
import io
import threading
from datetime import datetime

import pymupdf

from . import workqueue
from .auth import USERS
from .projection import answered, current_facts, open_issues, photo_damage
from .rules import _dt

MIN_VIEW = 10
MAX_TEXT = 10_000
LABELS = {"RECORDED_FACT": "Fact", "AI_INFERENCE": "Inference", "USER_INPUT": "Entered by a person", "AUTOMATED_ACTION": "Automated",
          "HUMAN_DECISION": "Human decision"}
_HIDDEN = {"phash", "gps", "wording_period", "estimate_line_sum", "invoice_line_sum"}  # for the checks, not for a reader
_WORDS = {"capture_time": "taken", "video_creation_time": "recorded", "expert_consistent_with_loss": "damage consistent with the loss"}
_MONEY = ("total", "line_sum", "excess", "sum_insured", "cost", "contents_value", "amount")
_LEVEL = {"strong_support": "strong support", "some_support": "some support", "contested": "evidence points both ways",
          "contradicted": "contradicted by the evidence"}
_PDF_LOCK = threading.Lock()  # PyMuPDF must not be used from two threads at once


def _person(user_id: str) -> str:
    return USERS.get(user_id, {}).get("name", str(user_id))


def _when(value, time: bool = True) -> str:
    d = _dt(value)
    if not d:
        return str(value)
    return f"{d.day} {d:%B %Y}" + (f", {d:%H:%M}" if time and "T" in str(value) and (d.hour, d.minute, d.second) not in ((0, 0, 0), (23, 59, 59)) else "")


def _value(field: str, value) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        return ", ".join(_value(field, v) for v in value)
    if isinstance(value, (int, float)):
        return f"£{value:,.2f}".removesuffix(".00") if any(w in field for w in _MONEY) else f"{value:g}"
    if isinstance(value, dict):
        return ", ".join(f"{k.replace('_', ' ')} {_value(k, v)}" for k, v in value.items())
    text = str(value)
    return _when(text) if text[:4].isdigit() and text[4:5] == "-" and _dt(text) else text.replace("_", " ") if text.islower() and " " not in text else text


def _label(field: str, kind: str) -> str:
    if field in _WORDS:
        return _WORDS[field]
    for prefix in (kind, kind.split("_")[0]):
        if field.startswith(prefix + "_") and len(field) > len(prefix) + 1:
            field = field[len(prefix) + 1:]
            break
    return field.replace("_", " ")


def sections(st: dict) -> list[dict]:
    """Everything on record, in the order a reader needs it. Same events, same lines."""
    names = {e["evidence_id"]: e["filename"] for e in st["evidence"].values()}
    out: list[dict] = []

    def section(title: str) -> None:
        out.append({"title": title, "lines": []})

    def line(type_: str, text: str, evidence=(), warn: str | None = None) -> None:
        files = list(dict.fromkeys(e for e in evidence if e in names))
        key = hashlib.sha256("|".join([out[-1]["title"], type_, text, warn or "", *files]).encode()).hexdigest()[:16]
        if all(x["key"] != key for x in out[-1]["lines"]):
            out[-1]["lines"].append({"key": key, "type": type_, "text": text, "warn": warn,
                                     "sources": [{"evidence_id": e, "filename": names[e]} for e in files]})

    c = st["case"]
    section("The claim")
    line("RECORDED_FACT", f"{_value('', c.get('claim_type')).capitalize()} under policy {c.get('policy_number')}. Loss reported for {_when(c.get('loss_time'))}, "
                          f"at {c.get('loss_location')}. The claim was opened on {_when(c.get('opened_at'), time=False)}.")
    if c.get("description"):
        line("RECORDED_FACT", f"The report says: {c['description']}")

    section("What the files say")
    facts = [f for f in current_facts(st) if f["field"] not in _HIDDEN and f["value"] not in (None, "", [])]
    seen = photo_damage(st)
    for e in st["evidence"].values():
        if e["status"] != "active":
            continue
        kind, mine = e["kind"].replace("_", " "), [f for f in facts if f["evidence_id"] == e["evidence_id"]]
        doubt = f"{'could not be read' if e.get('unreadable') else 'only partly read'}, and no person has checked it" if e.get("read_problems") else None
        groups: dict = {}
        for f in mine:
            groups.setdefault((f["epistemic_type"], bool(f.get("unconfirmed"))), []).append(f)
        for (type_, unsure), fs in groups.items():
            line(type_, f"{kind.capitalize()} - " + "; ".join(f"{_label(f['field'], e['kind'])}: {_value(f['field'], f['value'])}" for f in fs) + ".",
                 [e["evidence_id"]], doubt or ("not confirmed by a person yet" if unsure else None))
        if not mine:
            line("RECORDED_FACT", f"{kind.capitalize()} received.", [e["evidence_id"]], doubt)
        damage = (seen.get(e["evidence_id"]) or {}).get("value")
        if isinstance(damage, list) and damage:
            line("AI_INFERENCE", "The AI sees damage to: " + _value("", damage) + ".", [e["evidence_id"]])
    if not out[-1]["lines"]:
        line("RECORDED_FACT", "No files have been received.")

    issues = open_issues(st)
    order = {"high": 0, "medium": 1, "low": 2}

    def list_issues(title: str, wanted: list[dict], none: str | None) -> None:
        section(title)
        for i in sorted(wanted, key=lambda i: order[i["severity"]]):
            detail = "; ".join(f"{k.replace('_', ' ')}: {_value(k, v)}" for k, v in (i.get("detail") or {}).items()
                               if isinstance(v, (str, int, float)) or isinstance(v, list) and all(isinstance(x, (str, int, float)) for x in v))
            line("AI_INFERENCE", f"{i['title']}" + (f" ({detail})" if detail else "") + f". {i['severity'].capitalize()} severity.", i.get("evidence", []))
        if not out[-1]["lines"] and none:
            line("AUTOMATED_ACTION", none)
    list_issues("What does not add up", [i for i in issues if i["type"].startswith("contradiction")], "The checks found no contradictions.")
    if st["checks_failed"]:
        line("AUTOMATED_ACTION", "The checks did not finish, so this list may be incomplete.", warn="run the checks again")
    list_issues("Still missing or to check", [i for i in issues if not i["type"].startswith("contradiction")], "Nothing is missing.")

    section("Possible explanations")
    for hid in sorted(st["hypotheses"]):
        h = st["hypotheses"][hid]
        if not h["assessments"]:
            continue
        why = {e: "; ".join(a["reason"] for a in h["assessments"] if a["effect"] == e) for e in ("supports", "weakens")}
        line("AI_INFERENCE", f"{h['title']}: {_LEVEL.get(h['level'], h['level'].replace('_', ' '))}."
             + (f" For: {why['supports']}." if why["supports"] else "") + (f" Against: {why['weakens']}." if why["weakens"] else ""),
             [a["evidence_id"] for a in h["assessments"]])
        if r := h.get("review"):
            line("USER_INPUT", f"{h['title']} was {r['status'].replace('_', ' ') if r['status'] != 'open' else 'left open'} by {_person(r['actor'])}: {r['reason']}")
    run = st["investigation"]
    if run.get("status") == "done":
        late = any(e["seq"] > run["seq"] for e in st["evidence"].values())
        for f in run.get("findings") or []:
            line("AI_INFERENCE", f"AI investigator: {f['statement']}", [q.get("evidence_id") for q in f.get("evidence") or []],
                 warn="files have arrived since: run the investigation again" if late else None)

    if clauses := st["agents"].get("policy_clauses"):
        section("Policy clauses to consider")
        for p in clauses:
            line("RECORDED_FACT", p["text"], [p["evidence_id"]])

    section("What has been done")
    for a in st["actions"].values():
        what, day = workqueue._action_words(a["action_type"], a["params"]), _when(a["updated_at"], time=False)
        if a["status"] == "executed":
            waiting = a["action_type"] == "request_evidence" and not answered(st, a)
            line("AUTOMATED_ACTION", f"{what}: done on {day}." + (" No answer yet." if waiting else ""))
        else:
            state = {"pending_approval": "waiting for approval", "failed": "failed", "rejected": "rejected", "approved": "being sent"}.get(a["status"], a["status"].replace("_", " "))
            line("AUTOMATED_ACTION", f"{what}: {state}.")
    if not out[-1]["lines"]:
        line("AUTOMATED_ACTION", "Nothing has been requested or ordered.")

    section("Human decisions")
    for d in st["decisions"]:
        again = any(r["decision_id"] == d["decision_id"] for r in st["review_required"])
        money = f", {_value('amount', d['amount'])}" if d.get("amount") is not None else ""
        line("HUMAN_DECISION", f"{d['kind'].capitalize()}: {d['outcome']}{money}, by {_person(d['actor'])}. Reason: {d['rationale']}", d.get("evidence_ids", []),
             "evidence it relied on has changed since" if again else None)
    if not st["decisions"]:
        line("AUTOMATED_ACTION", "No decision has been recorded.")
    return [s for s in out if s["lines"]]


def signature(parts: list[dict]) -> str:
    return hashlib.sha256("|".join(x["key"] for s in parts for x in s["lines"]).encode()).hexdigest()[:32]


def opening(st: dict) -> str:
    """A first paragraph for the person to change."""
    c, issues = st["case"], open_issues(st)
    files = sum(e["status"] == "active" for e in st["evidence"].values())
    count = lambda n, word: f"{n or 'no'} {word}{'' if n == 1 else 's'}"  # noqa: E731
    clash = sorted((i for i in issues if i["type"].startswith("contradiction")), key=lambda i: {"high": 0, "medium": 1, "low": 2}[i["severity"]])
    gaps = sum(i["type"].startswith("gap") for i in issues)
    text = (f"Claim {c.get('claim_number')} is a {_value('', c.get('claim_type'))} claim for an incident reported for {_when(c.get('loss_time'))}, at {c.get('loss_location')}. "
            f"We hold {count(files, 'file')}. The checks found {count(len(clash), 'open contradiction')}")
    text += f", starting with: {clash[0]['title'][0].lower()}{clash[0]['title'][1:]}." if clash else "."
    if gaps:
        text += f" {count(gaps, 'required file').capitalize()} {'is' if gaps == 1 else 'are'} still missing."
    return text


def _lines(parts: list[dict]) -> list[dict]:
    return [x for s in parts for x in s["lines"]]


def view(st: dict) -> dict:
    """The draft as the claim stands now, and the last signed summary with what changed since."""
    now = sections(st)
    signed = st["summaries"][-1] if st["summaries"] else None
    if signed:
        old, new = _lines(signed["sections"]) + signed["left_out"], _lines(now)
        before, after = {x["key"] for x in old}, {x["key"] for x in new}
        signed = {**signed, "signed_by": _person(signed["actor"]), "added": [x["text"] for x in new if x["key"] not in before],
                  "removed": [x["text"] for x in old if x["key"] not in after]}
        signed["out_of_date"] = bool(signed["added"] or signed["removed"])
    return {"claim_number": st["case"].get("claim_number"), "opening": opening(st), "sections": now, "signature": signature(now), "signed": signed,
            "times_signed": len(st["summaries"])}


# ---------- PDF ----------

_CSS = """body{font-family:sans-serif;font-size:10pt;color:#111} h1{font-size:18pt;margin:0} h2{font-size:12pt;margin:14pt 0 4pt}
p{margin:0 0 5pt} .meta{color:#555;font-size:9pt} .warn{color:#a32100;font-weight:bold} .src{color:#555;font-size:8.5pt}"""


def pdf(v: dict) -> bytes:
    """The signed summary as a file note. Without one, the draft, marked as unchecked on every page."""
    signed = v["signed"]
    e = lambda t: html.escape(str(t)).replace("\n", "<br/>")  # noqa: E731
    body = [f"<h1>Case summary: {e(v['claim_number'])}</h1>", "<p class='meta'>Internal file note. Not for the claimant or other parties.</p>"]
    if signed:
        body.append(f"<p class='meta'>Checked and signed by {e(signed['signed_by'])} on {e(_when(signed['recorded_at']))} UTC.</p>")
        if signed["out_of_date"]:
            body.append(f"<p class='warn'>The claim has changed since this was signed: {len(signed['added'])} new and {len(signed['removed'])} no longer applying.</p>")
    else:
        body.append("<p class='warn'>DRAFT. No person has checked this.</p>")
    body.append(f"<h2>Overview</h2><p>{e(signed['overview'] if signed else v['opening'])}</p>")
    if signed:
        body.append(f"<h2>View of {e(signed['signed_by'])}</h2><p>{e(signed['assessment'])}</p>")
    for s in signed["sections"] if signed else v["sections"]:
        body.append(f"<h2>{e(s['title'])}</h2>")
        body += [f"<p>{e(x['text'])}" + (f" <span class='warn'>({e(x['warn'])})</span>" if x["warn"] else "")
                 + f" <span class='src'>[{e(LABELS[x['type']])}{''.join(', ' + e(f['filename']) for f in x['sources'])}]</span></p>" for x in s["lines"]]
    if signed and signed["left_out"]:
        body.append(f"<h2>Left out by {e(signed['signed_by'])}</h2>" + "".join(f"<p>{e(x['text'])}</p>" for x in signed["left_out"]))
    foot = f"{v['claim_number']}  |  " + ("signed summary" if signed else "DRAFT, not checked") + "  |  page "
    page = pymupdf.paper_rect("a4")
    with _PDF_LOCK:
        story, buffer = pymupdf.Story("".join(body), user_css=_CSS), io.BytesIO()
        writer, more = pymupdf.DocumentWriter(buffer), 1
        while more:
            device = writer.begin_page(page)
            more, _ = story.place(page + (50, 50, -50, -60))
            story.draw(device)
            writer.end_page()
        writer.close()
        with pymupdf.open("pdf", buffer.getvalue()) as doc:
            for n, p in enumerate(doc, 1):
                p.insert_text((50, page.height - 30), foot.encode("latin-1", "replace").decode("latin-1") + f"{n} of {doc.page_count}", fontsize=8, color=(.35, .35, .35))
            doc.subset_fonts()
            doc.set_metadata({"title": f"Case summary {v['claim_number']}", "creationDate": pymupdf.get_pdf_now()})
            return doc.tobytes(garbage=3, deflate=True)


def filename(v: dict) -> str:
    safe = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in str(v["claim_number"]))[:60]
    return f"{safe}-summary{'' if v['signed'] else '-draft'}-{datetime.now():%Y%m%d}.pdf"
