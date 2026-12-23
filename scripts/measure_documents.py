"""Score how well the app reads messy documents, against answers written in advance (evals/messy.py). No AI is used.

    python scripts/measure_documents.py                  every document, five ways, about 160 readings
    python scripts/measure_documents.py --set practice   only the documents that may be used to improve the reader
    python scripts/measure_documents.py --save after     keep the scores as evals/documents-after.json and rewrite docs/documents.md

The number that matters most is "wrong and nobody was told": a wrong value that is not marked for a person to check.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evals")]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
SETS = ("practice", "held_out")
FROZEN_RIGHT, FROZEN_QUIET = 123, 22  # held-out values read, and missing with no warning, when that set was first scored
CACHE = Path(tempfile.gettempdir()) / "claimlens-ocr"


def plain(field: str, value):
    """Compare what a value means, not how it is typed."""
    from app import reading
    if field in reading.MONEY or field == "policy_excess":
        return reading.money(value)
    if field in reading.DATES:
        return str(value)[:10]
    if isinstance(value, (list, bool)):
        return sorted(value) if isinstance(value, list) else value
    if field.endswith("_time") and (m := re.fullmatch(r"(\d\d):(\d\d)(:00)?", str(value))):
        return f"{m[1]}:{m[2]}"
    return re.sub(r"[^A-Z0-9]", "", str(value).upper())


def one(job: tuple[str, str, str]) -> dict:
    import messy

    from app import extractors, reading
    group, name, how = job
    kind, pages, want = getattr(messy, group.upper())[name]
    data = messy.make(pages, how)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "file.pdf"
        path.write_bytes(data)
        # Reading a picture takes seconds and the same picture always reads the same, so it is kept until the reading code changes.
        code = b"".join((ROOT / f).read_bytes() for f in ("app/ocr.py", "app/extractors.py", "evals/messy.py"))
        kept = CACHE / hashlib.sha256(code + repr(job).encode()).hexdigest()
        beside = Path(f"{path}.pages1.json")
        if kept.exists():
            beside.write_bytes(kept.read_bytes())
        facts, prov = extractors.extract_document(None, kind, str(path), hashlib.sha256(data).hexdigest(), use_ai=False)
        facts, problems, unreadable = reading.check(kind, facts, extractors.words(kind, str(path)), prov.get("unsure"))
        if beside.exists() and not kept.exists():
            CACHE.mkdir(exist_ok=True)
            kept.write_bytes(beside.read_bytes())
    got = {f["field"]: f for f in facts}
    out = {}
    for field, right in want.items():
        f = got.get(field)
        if f is None:
            out[field] = ["missing", "told" if problems else "quiet", None]
        else:
            same = plain(field, f["value"]) == plain(field, right)
            out[field] = ["right" if same else "wrong", "told" if f.get("unconfirmed") or problems else "quiet", None if same else str(f["value"])]
    bill = f"{kind}_line_sum" in want
    said = {k: plain(f"{kind}_{k}", got[f"{kind}_{k}"]["value"]) if f"{kind}_{k}" in got else None for k in ("total", "line_sum")}
    return {"set": group, "document": name, "how": how, "fields": out, "problems": problems, "unreadable": unreadable,
            "sum": {"should": abs(want[f"{kind}_total"] - want[f"{kind}_line_sum"]) > .01,
                    "did": None not in said.values() and abs(said["total"] - said["line_sum"]) > .01} if bill else None}


def score(results: list[dict]) -> dict:
    n = Counter((r, t) for x in results for r, t, _ in x["fields"].values())
    sums = [x["sum"] for x in results if x["sum"]]
    return {"values": sum(n.values()), "right": n["right", "told"] + n["right", "quiet"], "missing": n["missing", "told"] + n["missing", "quiet"], "missing_quiet": n["missing", "quiet"],
            "wrong_told": n["wrong", "told"], "wrong_quiet": n["wrong", "quiet"],
            "bad_sums": sum(s["should"] for s in sums), "bad_sums_found": sum(s["should"] and s["did"] for s in sums),
            "good_sums": sum(not s["should"] for s in sums), "false_alarms": sum(s["did"] and not s["should"] for s in sums)}


def report() -> None:
    """docs/documents.md, from the saved runs."""
    runs = {n: json.loads((ROOT / "evals" / f"documents-{n}.json").read_text(encoding="utf-8"))["results"] for n in ("before", "after")}

    def cells(group: str, how: str = "all") -> list[dict]:
        return [score([r for r in runs[n] if r["set"] == group and how in ("all", r["how"])]) for n in ("before", "after")]
    share = lambda s, k: f"{round(100 * s[k] / s['values'])}% ({s[k]} of {s['values']})"  # noqa: E731
    out = ["# Reading messy documents", "", "Written by `python scripts/measure_documents.py --save after`. No AI is used, so anyone can repeat it for free.", "",
           "Sixteen invented documents, each as an original PDF, an office scan, a phone photo, a fax and a chat app picture. The right answers were",
           "written before the reader was changed. Eight documents were used to improve it (practice). The other eight were only scored (held out).",
           "**Quote the held-out numbers:** the practice ones show what happens on layouts the reader was fixed for.", ""]
    for group, title in (("held_out", "Held-out documents: layouts the reader was not fixed for"), ("practice", "Practice documents")):
        b, a = cells(group)
        out += [f"## {title}", "", "| | Before | After |", "|---|---|---|"]
        out += [f"| {words} | {share(b, k)} | {share(a, k)} |" for words, k in (("Values read correctly", "right"), ("Not found", "missing"), ("of those, with no warning", "missing_quiet"),
                                                                             ("Wrong, and marked for a person to check", "wrong_told"), ("**Wrong, and nobody told**", "wrong_quiet"))]
        if group == "held_out":
            first = {**a, "missing_quiet": FROZEN_QUIET}
            out[-3] = f"| of those, with no warning | {share(b, 'missing_quiet')} | {share(first, 'missing_quiet')} when first scored, {share(a, 'missing_quiet')} with an alert added because of it |"
        out += [f"| Bills that do not add up, noticed | {b['bad_sums_found']} of {b['bad_sums']} | {a['bad_sums_found']} of {a['bad_sums']} |",
                f"| False alarms on bills that do add up | {b['false_alarms']} of {b['good_sums']} | {a['false_alarms']} of {a['good_sums']} |", ""]
    out += ["## Held-out documents by how they arrived", "", "| | Before | After |", "|---|---|---|"]
    out += [f"| {how.capitalize() if how != 'original PDF' else 'Original PDF'} | {share(cells('held_out', how)[0], 'right')} | {share(cells('held_out', how)[1], 'right')} |" for how in dict.fromkeys(r["how"] for r in runs["after"])]
    out += ["", "## Held-out documents: every value not read from the original PDF", ""]
    for r in runs["after"]:
        if r["set"] == "held_out" and r["how"] == "original PDF" and (bad := {f: v for f, v in r["fields"].items() if v[0] != "right"}):
            out.append(f"- **{r['document'].capitalize()}**: " + "; ".join(f"{f.replace('_', ' ')} {v[0]}" + (f" (read as {v[2]})" if v[2] else "") for f, v in bad.items())
                       + ("." if any(v[1] == "told" for v in bad.values()) else ". No warning was given."))
    out += ["", "## Limits", "",
            "- The documents are invented and the damage is made by a program. Handwriting, folds, stamps and thumbs in the picture are not covered.",
            "- One author wrote the documents and the reader, and knew the held-out layouts while improving it. No wording was added because a held-out",
            "  document uses it, but documents from real senders are a stronger test.",
            "- The five versions of a document share a layout, so 190 held-out values are 38 different ones, each read five ways.",
            "- The reader was frozen before the held-out set was scored. One change came after, because of what that showed: an engineer's report with no",
            "  clear answer on earlier damage is now flagged. It changes which gaps are warned about, not any value read,",
            "  so the lower \"no warning\" figure is not a held-out result.",
            "- Code review later led to stricter rules on dates, reference numbers and unclear expert answers. Checking those showed the date a web page",
            "  was printed being taken for the date of the crash on a held-out document, so web addresses and table rows are no longer read as sentences.",
            f"  Held-out values read: {FROZEN_RIGHT} when first scored, {cells('held_out')[1]['right']} now.",
            "- \"With no warning\" means a detail the app did not find and did not mention. A warning on the file counts as telling a person.",
            "- With an AI provider set, the AI also looks for needed details the labels miss, and a person confirms them. That is not measured here.", ""]
    (ROOT / "docs" / "documents.md").write_text("\n".join(out), encoding="utf-8")


def main() -> None:
    import messy
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", choices=SETS)
    ap.add_argument("--save", metavar="NAME")
    ap.add_argument("--show", action="store_true", help="list every value that is not right")
    args = ap.parse_args()
    os.environ.update(AI_MODE="mock", DATABASE_URL="sqlite://")  # the reading processes started below inherit this
    jobs = [(g, name, how) for g in SETS if args.set in (None, g) for name in getattr(messy, g.upper()) for how in messy.DAMAGE]
    with ProcessPoolExecutor(3) as pool:
        results = list(pool.map(one, jobs))
    for g in SETS:
        for how in [*messy.DAMAGE, "all"]:
            if part := [r for r in results if r["set"] == g and how in ("all", r["how"])]:
                s = score(part)
                print(f"{g:9} {how:17} right {s['right']:3}/{s['values']:<3} missing {s['missing']:2}  wrong, marked {s['wrong_told']:2}  WRONG, NOBODY TOLD {s['wrong_quiet']:2}"
                      f"  bad sums found {s['bad_sums_found']}/{s['bad_sums']}  false alarms {s['false_alarms']}/{s['good_sums']}")
    if args.show:
        for r in results:
            if bad := {f: v for f, v in r["fields"].items() if v[0] != "right"}:
                print(f"\n{r['set']} | {r['document']} | {r['how']}\n   {bad}\n   {r['problems']}")
    if args.save:
        out = ROOT / "evals" / f"documents-{args.save}.json"
        out.write_text(json.dumps({"scores": {g: {how: score([r for r in results if r["set"] == g and how in ("all", r["how"])]) for how in [*messy.DAMAGE, "all"]}
                                              for g in SETS if args.set in (None, g)}, "results": results}, separators=(",", ":")), encoding="utf-8")
        if not args.set and args.save == "after":
            report()


if __name__ == "__main__":
    main()
