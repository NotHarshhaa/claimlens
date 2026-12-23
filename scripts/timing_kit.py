"""Time a person checking a claim by hand against the same work in ClaimLens.

    python scripts/timing_kit.py            write two test claims, the stopwatch page and the instructions to data/timing-kit
    python scripts/timing_kit.py --check    run both claims through ClaimLens (no AI) and list what it finds and misses

The claims are invented. Each has five planted problems of the same kinds of difficulty, and files that look like real post.
Do not read ANSWERS below if you are going to be timed.
"""
import argparse
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evals")]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
OUT = ROOT / "data" / "timing-kit"

# What is wrong with each claim: (how the app's own finding starts, the files it must be about, the problem in words).
ANSWERS = {
    "A": [("report-date", "police_report.pdf", "The police report gives a different date for the crash than the claim form (15 April, not 14 April)"),
          ("arith", "invoice.pdf", "The invoice total is £200 more than its lines and VAT add up to"),
          ("vehicle-reg", "invoice.pdf", "The invoice is for a different registration (LD19 KPX, not LD19 KPV)"),
          ("temporal", "photo_3.jpg", "One damage photo was taken before the crash (11 April)"),
          ("narrative", "witness_1.txt witness_2.txt", "The two witnesses disagree about the weather")],
    "B": [("policy-dates", "policy.pdf", "The policy had ended 9 days before the crash"),
          ("arith", "estimate.pdf", "The estimate total is £150 more than its lines and VAT add up to"),
          ("old-document", "estimate.pdf", "The estimate is dated before the crash (5 May, crash on 9 May)"),
          ("temporal", "photo_3.jpg", "One damage photo was taken before the crash (6 May)"),
          ("vehicle-reg", "police_report.pdf", "The police report names a different registration (YK21 ZTB, not YK21 ZTR)")],
}
CLAIMS = {
    "A": {"claim_type": "motor_collision", "policy_number": "MV-204418", "loss_time": "2026-04-14T08:25:00", "loss_location": "Ring Road, Selby",
          "description": "I was waiting at the lights and a red car ran into the back of me."},
    "B": {"claim_type": "motor_collision", "policy_number": "MV-317752", "loss_time": "2026-05-09T17:10:00", "loss_location": "Castle Street, Ripon",
          "description": "I slowed for a crossing and the car behind did not stop."},
}


def files() -> dict:
    """claim -> [(kind, file name, bytes)]"""
    import messy

    from app import sample
    row = messy.rows

    def form(c, who, reg):
        when = f"{int(c['loss_time'][8:10])} {'April' if c['loss_time'][5:7] == '04' else 'May'} 2026"
        return messy.draw(["<h1>Motor claim form</h1><table class='b'>" + row(("Name", who), ("Policy number", c["policy_number"]), ("Vehicle", reg), ("Date of accident", when),
                           ("Time of accident", c["loss_time"][11:16]), ("Place", c["loss_location"]), ("What happened", c["description"])) + "</table>"])

    def photos(days):
        with tempfile.TemporaryDirectory() as tmp:
            for n, day in enumerate(days, 1):
                sample.MY_PHOTOS, kept = Path(tmp) / "none", sample.MY_PHOTOS
                sample.photo(f"photo_{n}.jpg", day, out=Path(tmp))
                sample.MY_PHOTOS = kept
            return [("photo", f"photo_{n}.jpg", (Path(tmp) / f"photo_{n}.jpg").read_bytes()) for n in range(1, len(days) + 1)]

    def bill(title, ref, day, reg, lines, net, vat, total):
        return (f"<h1>{title}</h1><table><tr><td>{ref}</td><td class='r'>Date: {day}</td></tr><tr><td>Vehicle reg: {reg}</td><td></td></tr></table><table class='b'>"
                "<tr><th>Description</th><th>Qty</th><th>Price</th></tr>" + row(*lines) + "</table><table>" + row(("Subtotal", net), ("VAT 20%", vat), ("Total inc VAT", total)) + "</table>")

    def police(ref, day, at, place, regs):
        return ("<h1>Collision report</h1><table class='b'>" + row(("Report number", ref), ("Date of collision", day), ("Time of collision", at), ("Location", place)) + "</table>"
                + "".join(f"<h2>Vehicle {n}</h2><table class='b'>" + row(("Registration", r), ("Make", m)) + "</table>" for n, (r, m) in enumerate(regs, 1)))

    def policy(number, start, end, reg):
        return "<h1>Policy schedule</h1><table class='b'>" + row(("Policy number", number), ("Start date", start), ("End date", end), ("Vehicle registration", reg), ("Cover", "Comprehensive"), ("Excess", "£300")) + "</table>"

    a, b = CLAIMS["A"], CLAIMS["B"]
    return {
        "A": [("claim_form", "claim_form.pdf", form(a, "Mr T Oakes", "LD19 KPV")),
              ("policy", "policy.pdf", messy.make([policy("MV-204418", "1 September 2025", "31 August 2026", "LD19 KPV")], "office scan")),
              ("police_report", "police_report.pdf", messy.make([police("NY-26-30417", "15/04/2026", "08:25", "Ring Road, Selby", [("LD19 KPV", "Vauxhall"), ("FG68 RTO", "Seat")])], "phone photo")),
              ("invoice", "invoice.pdf", messy.make([bill("Selby Bodyshop", "Invoice no: SB-2207", "29/04/2026", "LD19 KPX", [("Rear bumper", "1", "372.00"), ("Tailgate repair", "1", "418.00"),
               ("O/S tail light", "1", "134.00"), ("Labour", "8", "416.00"), ("Paint", "1", "210.00")], "1,550.00", "310.00", "2,060.00")], "chat app picture")),
              ("witness_statement", "witness_1.txt", b"I was on the pavement by the lights at about 08:25. It was raining hard and the red car slid into the back of the Vauxhall."),
              ("witness_statement", "witness_2.txt", b"I was behind the red car. The road was dry and it was a clear morning. The red car hit the back of the car in front at around 08:25."),
              *photos(["2026-04-14T08:41:00", "2026-04-14T08:42:30", "2026-04-11T16:05:00"])],
        "B": [("claim_form", "claim_form.pdf", form(b, "Ms J Fenn", "YK21 ZTR")),
              ("policy", "policy.pdf", messy.make([policy("MV-317752", "1 May 2025", "30 April 2026", "YK21 ZTR")], "phone photo")),
              ("police_report", "police_report.pdf", messy.make([police("NY-26-41190", "09/05/2026", "17:10", "Castle Street, Ripon", [("YK21 ZTB", "Skoda"), ("BD17 LMO", "Honda")])], "office scan")),
              ("estimate", "estimate.pdf", messy.make([bill("Ripon Motor Repairs", "Estimate no: 7718", "05/05/2026", "YK21 ZTR", [("Rear bumper", "1", "345.00"), ("Boot lid", "1", "560.00"),
               ("N/S tail light", "1", "128.00"), ("Labour", "7", "343.00"), ("Paint", "1", "224.00")], "1,600.00", "320.00", "2,070.00")], "chat app picture")),
              ("witness_statement", "witness_1.txt", b"At about 17:10 I saw the Honda run into the back of the Skoda at the crossing. It was dry."),
              ("witness_statement", "witness_2.txt", b"I heard a bang at 17:10 on Castle Street. The road was dry. The Honda had hit the car in front from behind."),
              *photos(["2026-05-09T17:22:00", "2026-05-09T17:23:10", "2026-05-06T12:30:00"])],
    }


def build() -> None:
    for name, sent in files().items():
        folder = OUT / f"claim-{name}"
        folder.mkdir(parents=True, exist_ok=True)
        for _, filename, data in sent:
            (folder / filename).write_bytes(data)
    page = (ROOT / "evals" / "timing.html").read_text(encoding="utf-8")
    (OUT / "stopwatch.html").write_text(page.replace("/*ANSWERS*/{}", json.dumps({k: [words for _, _, words in v] for k, v in ANSWERS.items()})), encoding="utf-8")
    print(f"Open {OUT / 'stopwatch.html'} in a browser. It explains the test and keeps the times.")


def check() -> bool:
    tmp = Path(tempfile.mkdtemp(prefix="claimlens-timing-"))
    os.environ.update(AI_MODE="mock", EMBEDDINGS="local", DATABASE_URL=f"sqlite:///{(tmp / 'check.db').as_posix()}", FILES_DIR=str(tmp / "files"), AI_CACHE_DIR="", INLINE_WORKER="0",
                      APP_ENV="development", ALLOW_DEMO_AUTH="auto", JWT_SECRET="t" * 40, ANONYMIZED_TELEMETRY="False")
    from fastapi.testclient import TestClient

    from app import worker
    from app.main import app
    logging.disable(logging.INFO)
    good = True
    with TestClient(app) as c:
        h = {"Authorization": "Bearer " + c.post("/auth/token", json={"user_id": "ada"}).json()["access_token"]}
        for name, sent in files().items():
            began = time.monotonic()
            cid = c.post("/cases", headers=h, json={"claim_number": f"TIMING-{name}", **CLAIMS[name]}).json()["case_id"]
            for kind, filename, data in sent:
                r = c.post(f"/cases/{cid}/evidence", headers=h, data={"kind": kind}, files={"file": (filename, data)})
                assert r.status_code == 201, r.text
            worker.run_until_idle()
            took = time.monotonic() - began
            case = c.get(f"/cases/{cid}", headers=h).json()
            issues = [i for i in case["issues"].values() if i["status"] == "open"]
            clashes = [i for i in issues if i["type"].startswith("contradiction")]
            print(f"\nClaim {name}: {took:.0f} seconds of computer time")
            about = [(i["key"].split(":")[0], " ".join(sorted(case["evidence"][e]["filename"] for e in i["evidence"]))) for i in clashes]
            for key, names, words in ANSWERS[name]:
                hit = (key, names) in about  # the right problem, in the right file
                good &= hit
                print(f"  {'FOUND ' if hit else 'MISSED'} {words}")
            wanted = [(key, names) for key, names, _ in ANSWERS[name]]
            for i, found in zip(clashes, about):
                if found in wanted:
                    wanted.remove(found)  # the same finding twice is one too many
                else:
                    good = False
                    print(f"  EXTRA  {found[0]}: {i['title']} ({found[1]})")
            for i in issues:
                if i not in clashes:
                    print(f"  to do  {i['title']}")
    return good


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    if ap.parse_args().check:
        sys.exit(0 if check() else 1)
    build()
