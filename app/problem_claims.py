"""Ready-made problem claims for demos and tests: expired cover, outdated papers, mismatches and gaps.

Each one has a known set of problems (`finds`, the start of each issue key), so a test can check that the app
finds exactly those. Everything here is invented. The files are written fresh, like the main sample in sample.py.
"""
from pathlib import Path

from . import property_claims, sample

FAR_AWAY = (51.7520, -1.2577)  # about 80 km from the reported place

CLAIMS = {
    "expired_policy": {
        "title": "Expired insurance", "summary": "The crash is genuine, but the policy ended 33 days earlier.",
        "finds": ["policy-dates:"],
        "fnol": {"claim_number": "CLM-2026-0310", "policy_number": "POL-550913", "loss_time": "2026-03-05T08:25:00",
                 "loss_location": "Station Rd roundabout",
                 "description": "Hit from behind by a van while waiting at the roundabout. I believed my policy had renewed by itself."}},
    "outdated_papers": {
        "title": "Outdated documents", "summary": "The estimate, a photo and the policy wording are all older than the crash.",
        "finds": ["temporal:", "old-document:", "old-wording:"],
        "fnol": {"claim_number": "CLM-2026-0320", "policy_number": "POL-661204", "loss_time": "2026-04-10T17:15:00",
                 "loss_location": "High St, outside the library",
                 "description": "Hit from behind by a van at the traffic lights. Repair estimate attached."}},
    "mismatches": {
        "title": "Details that do not match", "summary": "Policy number, car, date, place, weather and total all disagree.",
        "finds": ["policy-number:", "vehicle-reg:", "report-date:", "spatial:", "narrative:weather", "arith:"],
        "fnol": {"claim_number": "CLM-2026-0330", "policy_number": "POL-772018", "loss_time": "2026-05-02T13:30:00",
                 "loss_location": "Park Lane car park exit",
                 "description": "Hit from behind by a van while leaving the car park."}},
    "missing_evidence": {
        "title": "Missing evidence", "summary": "Only an estimate and one statement. No photo, policy or police report.",
        "finds": ["gap:photo", "gap:policy", "gap:police_report"],
        "fnol": {"claim_number": "CLM-2026-0340", "policy_number": "POL-883377", "loss_time": "2026-05-18T19:05:00",
                 "loss_location": "Bridge St",
                 "description": "Another car hit mine from behind and drove off. I have no photos."}},
}
CLAIMS |= property_claims.CLAIMS
LINES = [{"part": "rear_bumper", "amount": 820}, {"part": "tailgate", "amount": 1240},
         {"part": "rear_light_left", "amount": 210}, {"desc": "labour", "amount": 880}]


def build(name: str, out: Path) -> tuple[dict, list[tuple[str, str]]]:
    """Write one claim's files into `out`. Returns the claim form and (kind, file name) in upload order."""
    if name in property_claims.CLAIMS:
        return property_claims.build(name, out)
    c = CLAIMS[name]
    out.mkdir(parents=True, exist_ok=True)
    fnol = {"claim_type": "motor_collision", "loss_gps": list(sample.LOSS_GPS), "sla_days": 14, **c["fnol"]}
    day, clock = fnol["loss_time"].split("T")
    number, reg = fnol["policy_number"], "AB12 CDE"
    files: list[tuple[str, str]] = []

    def text(file: str, obj, kind: str) -> None:
        sample.write(file, obj, out)
        files.append((kind, file))

    def picture(file: str, taken: str, gps=sample.LOSS_GPS) -> None:
        sample.photo(file, taken, gps, out=out)
        files.append(("photo", file))

    def policy(start: str, end: str, number: str = number) -> None:
        text("policy.json", {"policy_number": number, "vehicle_registration": reg, "start": f"{start}T00:00:00",
                             "end": f"{end}T23:59:59", "cover": "comprehensive", "excess": 250}, "policy")

    def wording(period: str) -> None:
        lines = [f"Policy number: {number}        Vehicle registration: {reg}",
                 f"Cover: comprehensive         Policy period: {period}         Excess: GBP 250", *sample.POLICY_WORDING[2:]]
        at = next(i for i, x in enumerate(lines) if x.startswith("2.3"))
        lines.insert(at + 1, "2.4 Loss or damage that happens before the policy period starts or after it ends.")
        sample.pdf("policy_wording.pdf", "Motor policy wording (extract)", lines, out)
        files.append(("policy_wording", "policy_wording.pdf"))

    def police(date: str = day) -> None:
        sample.pdf("police_report.pdf", "Police incident report", [
            f"Report number: PR-{fnol['claim_number'][-4:]}", "Reporting officer: PC A. Rahman", f"Incident date: {date}",
            f"Incident time: {clock[:5]}", f"Location: {fnol['loss_location']}", f"Vehicle registration: {reg}", "", "Narrative:",
            "A van had struck the rear of a stationary car. No injuries. Both drivers exchanged details."], out)
        files.append(("police_report", "police_report.pdf"))

    def estimate(date: str, total: int = 3150) -> None:
        text("estimate.json", {"number": f"EST-{fnol['claim_number'][-4:]}", "vendor": "Mill Rd Motors", "date": date,
                               "lines": LINES, "total": total}, "estimate")

    tags = lambda: text("damage_tags.json", {"parts": ["rear_bumper", "tailgate", "rear_light_left"],  # noqa: E731
                                             "source": "assessor"}, "photo_damage_tags")

    if name == "expired_policy":
        wording("1 February 2025 to 31 January 2026")
        policy("2025-02-01", "2026-01-31")
        picture("photo_1.jpg", "2026-03-05T08:34:00")
        tags()
        estimate("2026-03-07")
        police()
        text("witness.txt", "At about 08:25 I saw a van run into the back of a car that was waiting at the roundabout. "
             "The road was dry.", "witness_statement")
    elif name == "outdated_papers":
        wording("1 July 2024 to 30 June 2025")
        policy("2025-07-01", "2026-06-30")
        picture("photo_1.jpg", "2025-11-20T10:05:00")
        picture("photo_2.jpg", "2026-04-10T17:26:00")
        tags()
        estimate("2025-11-24")
        police()
    elif name == "mismatches":
        policy("2025-09-01", "2026-08-31", "POL-772081")
        picture("photo_1.jpg", "2026-05-02T13:41:00", FAR_AWAY)
        tags()
        estimate("2026-05-04", total=3650)
        police("2026-05-03")
        sample.pdf("invoice.pdf", "Repair invoice", [
            "Invoice number: INV-0330", "Vendor: Mill Rd Motors", "Invoice date: 2026-05-12", "Vehicle registration: KX19 LMR", "",
            *[f"Line: {x.get('part', 'labour')} | {x['amount']}" for x in LINES], "Total: 3150"], out)
        files.append(("invoice", "invoice.pdf"))
        text("witness_1.txt", "It was about 13:30 and the road was dry. The van went into the back of the car.", "witness_statement")
        text("witness_2.txt", "It was raining when I heard the bang at about 13:30. The van was behind the car.", "witness_statement")
    else:
        estimate("2026-05-20")
        text("witness.txt", "I heard a bang at about 19:05 and saw a car driving away. I did not see the crash itself.",
             "witness_statement")
    return fnol, files
