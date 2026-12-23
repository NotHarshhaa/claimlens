"""Ready-made home and building claims: fire, flood, theft and structural damage. Same rules as problem_claims.py:
each has a known set of problems, everything is invented, and the files are written fresh."""
from pathlib import Path

from . import sample

CLAIMS = {
    "kitchen_fire": {
        "title": "Kitchen fire", "summary": "The home may be underinsured, and the estimate charges for a roof with no visible damage.",
        "finds": ["underinsured:", "quantum-parts:"], "address": "14 Oak Avenue, Leeds LS6 2AB",
        "fnol": {"claim_number": "CLM-2026-0410", "claim_type": "property_fire", "policy_number": "HOME-410552",
                 "loss_time": "2026-02-14T19:20:00", "loss_gps": [53.8190, -1.5750],
                 "description": "A pan caught fire on the hob. The fire service put it out. The kitchen is badly damaged."}},
    "home_flood": {
        "title": "Flooded living room", "summary": "The policy record does not list flood cover, and the valuation is years old.",
        "finds": ["event:", "old-valuation:"], "address": "8 River Street, York YO1 7EP",
        "fnol": {"claim_number": "CLM-2026-0420", "claim_type": "property_flood", "policy_number": "HOME-420871",
                 "loss_time": "2026-01-22T03:30:00", "loss_gps": [53.9560, -1.0850],
                 "description": "The river came over its bank in the night and water entered the living room."}},
    "burglary": {
        "title": "Break-in and theft", "summary": "The item list does not add up, is over the insured amount, and the police date differs.",
        "finds": ["arith:", "over-limit:", "report-date:"], "address": "3 Chapel Lane, Derby DE1 3GT",
        "fnol": {"claim_number": "CLM-2026-0430", "claim_type": "property_theft", "policy_number": "HOME-430119",
                 "loss_time": "2026-03-28T22:10:00", "loss_gps": [52.9230, -1.4760],
                 "description": "We came home and found the front door forced open. Jewellery and electronics are gone."}},
    "wall_cracks": {
        "title": "Cracked walls", "summary": "A photo shows the crack months earlier, and the estimate is for another address.",
        "finds": ["temporal:", "address:"], "address": "27 Hill Road, Bath BA2 4QN",
        "fnol": {"claim_number": "CLM-2026-0440", "claim_type": "property_structural", "policy_number": "HOME-440306",
                 "loss_time": "2026-04-19T06:45:00", "loss_gps": [51.3760, -2.3700],
                 "description": "We heard a loud crack early in the morning. The ground moved and the walls cracked."}},
}
WORDING = [
    "Section 1. What we cover",
    "1.1 We cover sudden damage to the buildings and contents caused by an event that the schedule lists.",
    "1.2 The events are fire, theft, storm, flood and subsidence. We only cover an event if the schedule lists it.",
    "1.3 Theft is covered when there are signs that someone forced their way in or out.",
    "",
    "Section 2. What we do not cover",
    "2.1 Damage that existed before the loss, including old cracks, wear, damp and slow settlement of a new building.",
    "2.2 Repairs that improve the property beyond its condition before the loss.",
    "2.3 Loss or damage at an address that is not the insured address on the schedule.",
    "2.4 Loss or damage that happens before the policy period starts or after it ends.",
    "2.5 Theft or water damage while the home has been empty for more than 60 days in a row.",
    "",
    "Section 3. How much we pay",
    "3.1 The most we pay is the sum insured shown in the schedule for buildings or for contents.",
    "3.2 If the sum insured is less than the full rebuild cost, a payment may be reduced in the same proportion.",
    "3.3 We pay the reasonable cost of repair, less the excess.",
    "",
    "Section 4. Making a claim",
    "4.1 Tell us about the loss as soon as reasonably possible, and in any case within 14 days.",
    "4.2 Send us photographs, a repair estimate or a list of the items, and any fire or police report.",
    "4.3 Giving us false or misleading information may affect your claim. Only a senior claims decision-maker",
    "or the Special Investigations Unit can decide that.",
]


def build(name: str, out: Path) -> tuple[dict, list[tuple[str, str]]]:
    c = CLAIMS[name]
    out.mkdir(parents=True, exist_ok=True)
    fnol = {"sla_days": 14, "loss_location": c["address"], **c["fnol"]}
    day, clock = fnol["loss_time"].split("T")
    number, ref = fnol["policy_number"], fnol["claim_number"][-4:]
    files: list[tuple[str, str]] = []

    def text(file: str, obj, kind: str) -> None:
        sample.write(file, obj, out)
        files.append((kind, file))

    def form(file: str, title: str, lines: list[str], kind: str) -> None:
        sample.pdf(file, title, lines, out)
        files.append((kind, file))

    def policy(buildings: int, contents: int, covers: list[str]) -> None:
        form("policy_wording.pdf", "Home policy wording (extract)", [
            f"Policy number: {number}        Insured address: {c['address']}",
            "Policy period: 1 July 2025 to 30 June 2026         Excess: GBP 350",
            f"Schedule: buildings GBP {buildings:,}, contents GBP {contents:,}. Events listed: {', '.join(covers)}.", "", *WORDING],
            "policy_wording")
        text("policy.json", {"policy_number": number, "property_address": c["address"], "start": "2025-07-01T00:00:00",
                             "end": "2026-06-30T23:59:59", "cover": "home", "excess": 350, "buildings_sum_insured": buildings,
                             "contents_sum_insured": contents, "covers": covers}, "policy")

    def picture(file: str, taken: str) -> None:
        sample.photo(file, taken, fnol["loss_gps"], out=out)
        files.append(("photo", file))

    def tags(*parts: str) -> None:
        text("damage_tags.json", {"parts": list(parts), "source": "assessor"}, "photo_damage_tags")

    def estimate(date: str, lines: list[dict], address: str = c["address"]) -> None:
        text("estimate.json", {"number": f"EST-{ref}", "vendor": "Northway Building Repairs", "date": date, "property_address": address,
                               "lines": lines, "total": sum(x["amount"] for x in lines)}, "estimate")

    def valuation(date: str, rebuild: int, contents: int) -> None:
        form("valuation.pdf", "Property valuation", [
            "Valuer: P. Lindqvist, chartered surveyor", f"Valuation date: {date}", f"Property address: {c['address']}",
            f"Rebuild cost: GBP {rebuild:,}", f"Contents value: GBP {contents:,}"], "valuation")

    if name == "kitchen_fire":
        policy(240000, 40000, ["fire", "theft", "storm"])
        picture("kitchen_fire.jpg", "2026-02-14T20:35:00")
        tags("ceiling", "kitchen_units", "wall")
        form("fire_report.pdf", "Fire service incident report", [
            f"Report number: FR-{ref}", f"Incident date: {day}", f"Incident time: {clock[:5]}", f"Property address: {c['address']}",
            "Cause: unattended cooking", "Damaged areas: kitchen only", "", "Narrative:",
            "Crew found a pan fire on the hob. The fire was put out in the kitchen and did not reach other rooms or the roof."],
            "fire_report")
        estimate("2026-02-17", [{"part": "kitchen_units", "amount": 6200}, {"part": "ceiling", "amount": 1850},
                                {"part": "wall", "amount": 1400}, {"part": "roof", "amount": 3900}, {"desc": "labour", "amount": 2650}])
        valuation("2025-11-05", 320000, 36000)
        text("witness.txt", "At about 19:20 I saw smoke coming from next door's kitchen window and called the fire service.",
             "witness_statement")
    elif name == "home_flood":
        policy(210000, 35000, ["fire", "theft", "storm"])
        picture("flood_room.jpg", "2026-01-22T07:50:00")
        tags("floor", "furniture", "wall")
        estimate("2026-01-26", [{"part": "floor", "amount": 4300}, {"part": "wall", "amount": 2750},
                                {"desc": "drying equipment", "amount": 1200}, {"desc": "labour", "amount": 1900}])
        valuation("2021-05-10", 195000, 30000)
        text("witness.txt", "It had been raining for two days. At about 03:30 the river came over the bank and into the houses on our side.",
             "witness_statement")
    elif name == "burglary":
        policy(180000, 15000, ["fire", "theft", "storm"])
        picture("forced_door.jpg", "2026-03-28T23:05:00")
        tags("door")
        form("police_report.pdf", "Police incident report", [
            f"Report number: PR-{ref}", "Reporting officer: PC D. Okoro", "Incident date: 2026-03-27", f"Property address: {c['address']}",
            "", "Narrative:", "The front door had been forced near the lock. The owners reported jewellery and electronics missing."],
            "police_report")
        text("item_list.json", {"date": "2026-03-30", "lines": [
            {"item": "gold necklace", "amount": 5200}, {"item": "wrist watch", "amount": 4800}, {"item": "laptop", "amount": 2100},
            {"item": "camera and lenses", "amount": 3400}, {"item": "television", "amount": 1400}], "total": 18900}, "item_list")
    else:
        policy(260000, 30000, ["fire", "theft", "storm", "flood", "subsidence"])
        picture("wall_crack_1.jpg", "2025-12-02T11:15:00")
        picture("wall_crack_2.jpg", "2026-04-19T08:10:00")
        tags("wall")
        estimate("2026-04-27", [{"part": "wall", "amount": 9400}, {"desc": "crack monitoring", "amount": 800},
                                {"desc": "labour", "amount": 5100}], "72 Hill Road, Bath BA2 4QN")
        form("expert_report.pdf", "Structural survey report", [
            "Inspector: S. Haddad, structural engineer", "Inspection date: 2026-04-24", f"Property address: {c['address']}", "", "Findings:",
            "The crack in the outside wall has old paint and dirt inside it. Part of it is older than the reported date.",
            "Pre-existing damage: wall", "Consistent with reported loss: no",
            "Recommended action: monitor the crack for movement before any repair is agreed"], "expert_report")
        valuation("2025-02-18", 245000, 28000)
    return fnol, files
