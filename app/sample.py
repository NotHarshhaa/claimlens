"""Synthetic hero case CLM-2026-0142 (motor rear-end collision). Everything here is invented for the demo."""
import json
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image

OUT = Path("data/sample/CLM-2026-0142")
LOSS_GPS = (51.5072, -0.1276)


def _deg(v: float):
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60, 2)
    return (float(d), float(m), float(s))


PHOTOS = Path(__file__).with_name("sample_photos")
MY_PHOTOS = Path(__file__).parent.parent / "data" / "photos"  # photo_1..4.jpg used in place of the drawings


def photo(name: str, taken: str, gps=LOSS_GPS, software: str | None = None,
          out: Path | None = None) -> None:
    """A picture of the insured car, stamped with camera metadata: from data/photos if it is there, else the drawing."""
    mine = MY_PHOTOS / name
    im = Image.open(mine if mine.exists() else PHOTOS / name).convert("RGB")
    exif = Image.Exif()
    exif.get_ifd(0x8769)[36867] = taken.replace("-", ":").replace("T", " ")
    if software:
        exif[305] = software
    g = exif.get_ifd(0x8825)
    g[1], g[2] = ("N" if gps[0] >= 0 else "S"), _deg(gps[0])
    g[3], g[4] = ("E" if gps[1] >= 0 else "W"), _deg(gps[1])
    im.save((out or OUT) / name, "JPEG", quality=88, exif=exif)


def write(name: str, obj, out: Path | None = None) -> None:
    p = (out or OUT) / name
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj, indent=2))


def pdf(name: str, title: str, lines: list[str], out: Path | None = None) -> None:
    """A one-or-two page text PDF, like a form a partner would send."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((54, 64), title, fontsize=15)
    y = 96
    for line in lines:
        if y > 780:
            page = doc.new_page()
            y = 64
        if line == "":
            y += 8
            continue
        page.insert_text((54, y), line, fontsize=10)
        y += 15
    doc.set_metadata({"title": title, "creationDate": "D:20260305000000Z", "modDate": "D:20260305000000Z",
                      "producer": "claimlens-sample"})  # fixed, so the same file has the same bytes every time
    doc.save((out or OUT) / name, deflate=True, garbage=3, no_new_id=True)
    doc.close()


def video(name: str, seconds: int = 3, fps: int = 10) -> None:
    w, h = 160, 120
    out = cv2.VideoWriter(str(OUT / name), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(seconds * fps):
        frame = np.full((h, w, 3), (90, 70, 40), np.uint8)
        cv2.rectangle(frame, (10 + i * 4, 50), (60 + i * 4, 90), (220, 220, 220), -1)  # the "van" closing in
        cv2.rectangle(frame, (100, 52), (150, 92), (180, 60, 40), -1)                   # the stationary car
        out.write(frame)
    out.release()


POLICY_WORDING = [
    "Policy number: POL-778812        Vehicle registration: AB12 CDE",
    "Cover: comprehensive         Policy period: 1 June 2025 to 31 May 2026         Excess: GBP 250",
    "",
    "Section 1. What we cover",
    "1.1 We cover accidental damage to the insured vehicle caused by a collision with another vehicle.",
    "1.2 We pay the reasonable cost of repair at an approved repairer, less the excess.",
    "",
    "Section 2. What we do not cover",
    "2.1 Damage that existed before the loss (pre-existing damage), including wear, corrosion and earlier unrepaired impacts.",
    "2.2 Repairs that improve the vehicle beyond its condition before the loss.",
    "2.3 Loss or damage if the insured vehicle was not the vehicle named on the policy schedule.",
    "",
    "Section 3. Making a claim",
    "3.1 Tell us about the loss as soon as reasonably possible, and in any case within 14 days.",
    "3.2 Send us the repair estimate, the repairer's invoice and any police report reference.",
    "3.3 We may ask for photographs, dashcam footage, witness details and an independent inspection.",
    "3.4 Giving us false or misleading information may affect your claim. Only a senior claims decision-maker",
    "    or our special investigations unit can make that finding.",
    "",
    "Section 4. How we settle",
    "4.1 Settlement decisions are made by an authorised claims handler, never by an automated system.",
]
POLICE_REPORT = [
    "Report number: PR-2026-55871",
    "Reporting officer: PC A. Rahman",
    "Incident date: 2026-03-04",
    "Incident time: 18:40",
    "Location: Junction of Mill Rd and Station St",
    "Vehicle registration: AB12 CDE",
    "",
    "Narrative:",
    "Officers attended after a report of a collision at the junction. A white van had struck the rear of a",
    "stationary car. No injuries. Both drivers exchanged details. The road surface was wet.",
]
INVOICE = [
    "Invoice number: INV-4471",
    "Vendor: Mill Rd Motors",
    "Invoice date: 2026-03-12",
    "Vehicle registration: AB12 CDF",
    "",
    "Line: rear_bumper | 820",
    "Line: tailgate | 1240",
    "Line: rear_light_left | 210",
    "Line: labour | 880",
    "Total: 3150",
]
EXPERT_REPORT = [
    "Inspector: J. Okafor, independent vehicle assessor",
    "Inspection date: 2026-03-10",
    "",
    "Findings:",
    "Damage to the rear bumper, tailgate and left rear light is consistent with a rear impact.",
    "Pre-existing damage: front_bumper",
    "Consistent with reported loss: yes",
    "Recommended action: pay for rear repairs only; the front bumper scuffing and corrosion pre-date the loss",
    "by an estimated three months or more.",
]

# (kind, file name) in the order a handler would receive them
UPLOADS = [("policy_wording", "policy_wording.pdf"), ("photo", "photo_1.jpg"), ("photo", "photo_2.jpg"), ("photo", "photo_3.jpg"), ("photo", "photo_4.jpg"),
           ("photo", "photo_1.jpg"), ("photo_damage_tags", "damage_tags.json"), ("estimate", "estimate_v1.json"),
           ("policy", "policy.json"), ("witness_statement", "witness_1.txt"), ("witness_statement", "witness_2.txt")]
LATE = [("video_metadata", "dashcam_meta.json"), ("estimate", "estimate_v2.json"),
        ("police_report", "police_report.pdf"), ("invoice", "invoice_v1.pdf"),
        ("expert_report", "expert_report.pdf"), ("video", "dashcam.mp4")]


def generate(out: Path | None = None) -> Path:
    global OUT
    OUT = Path(out) if out else OUT
    OUT.mkdir(parents=True, exist_ok=True)
    write("fnol.json", {
        "claim_number": "CLM-2026-0142", "claim_type": "motor_collision", "policy_number": "POL-778812",
        "loss_time": "2026-03-03T18:40:00", "loss_location": "Junction of Mill Rd and Station St",
        "loss_gps": list(LOSS_GPS), "sla_days": 14,
        "description": "Stationary at junction, hit from behind by a white van."})
    photo("photo_1.jpg", "2026-03-03T18:52:10")               # the back, after the crash
    photo("photo_2.jpg", "2026-03-03T18:53:40")
    photo("photo_3.jpg", "2026-03-01T10:12:00")  # two days BEFORE the loss: a worn front bumper
    photo("photo_4.jpg", "2026-03-01T10:13:30")
    write("damage_tags.json", {"parts": ["rear_bumper", "tailgate", "rear_light_left"], "source": "assessor"})
    write("dashcam_meta.json", {"creation_time": "2026-03-03T18:39:20", "duration_s": 180,
                                "device": "DashCam X2", "gps": list(LOSS_GPS)})
    write("estimate_v1.json", {"number": "EST-9912", "vendor": "Mill Rd Motors", "date": "2026-03-05",
                               "lines": [{"part": "rear_bumper", "amount": 820}, {"part": "tailgate", "amount": 1240},
                                         {"part": "front_bumper", "amount": 690}, {"desc": "labour", "amount": 960}],
                               "total": 3810})  # lines add up to 3710
    write("estimate_v2.json", {"number": "EST-9912-R1", "vendor": "Mill Rd Motors", "date": "2026-03-09",
                               "lines": [{"part": "rear_bumper", "amount": 820}, {"part": "tailgate", "amount": 1240},
                                         {"part": "rear_light_left", "amount": 210}, {"desc": "labour", "amount": 880}],
                               "total": 3150})
    write("policy.json", {"policy_number": "POL-778812", "vehicle_registration": "AB12 CDE", "start": "2025-06-01T00:00:00",
                          "end": "2026-05-31T23:59:59", "cover": "comprehensive", "excess": 250})
    write("witness_1.txt", "I was waiting to cross at about 18:40. The road was dry and the van "
                           "went straight into the back of the car in front. It was a rear impact.")
    write("witness_2.txt", "It had been raining all evening. I heard a bang around 18:45 and saw the van "
                           "stopped behind the car.")
    pdf("policy_wording.pdf", "Motor policy wording (extract)", POLICY_WORDING)
    pdf("police_report.pdf", "Police incident report", POLICE_REPORT)
    pdf("invoice_v1.pdf", "Repair invoice", INVOICE)
    pdf("expert_report.pdf", "Independent inspection report", EXPERT_REPORT)
    video("dashcam.mp4")
    return OUT
