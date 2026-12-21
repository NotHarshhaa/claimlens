"""Synthetic hero case CLM-2026-0142 (motor rear-end collision). Everything here is invented for the demo."""
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path("data/sample/CLM-2026-0142")
LOSS_GPS = (51.5072, -0.1276)


def _deg(v: float):
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60, 2)
    return (float(d), float(m), float(s))


def photo(name: str, taken: str, gps=LOSS_GPS, seed: int = 0, software: str | None = None) -> None:
    rnd = random.Random(seed)  # each photo gets its own random blocks, so they don't look alike
    im = Image.new("RGB", (320, 240), (40, 60, 90))
    dr = ImageDraw.Draw(im)
    for _ in range(12):
        x, y = rnd.randrange(0, 280), rnd.randrange(0, 200)
        dr.rectangle([x, y, x + rnd.randrange(30, 120), y + rnd.randrange(30, 120)],
                     fill=tuple(rnd.randrange(0, 256) for _ in range(3)))
    exif = Image.Exif()
    exif.get_ifd(0x8769)[36867] = taken.replace("-", ":").replace("T", " ")
    if software:
        exif[305] = software
    g = exif.get_ifd(0x8825)
    g[1], g[2] = ("N" if gps[0] >= 0 else "S"), _deg(gps[0])
    g[3], g[4] = ("E" if gps[1] >= 0 else "W"), _deg(gps[1])
    im.save(OUT / name, "JPEG", exif=exif)


def write(name: str, obj) -> None:
    p = OUT / name
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj, indent=2))


# (kind, file name) in the order a handler would receive them
UPLOADS = [("photo", "photo_1.jpg"), ("photo", "photo_2.jpg"), ("photo", "photo_3.jpg"), ("photo", "photo_4.jpg"),
           ("photo", "photo_1.jpg"), ("photo_damage_tags", "damage_tags.json"), ("estimate", "estimate_v1.json"),
           ("policy", "policy.json"), ("witness_statement", "witness_1.txt"), ("witness_statement", "witness_2.txt")]
LATE = [("video_metadata", "dashcam_meta.json"), ("estimate", "estimate_v2.json")]


def generate(out: Path | None = None) -> Path:
    global OUT
    OUT = Path(out) if out else OUT
    OUT.mkdir(parents=True, exist_ok=True)
    write("fnol.json", {
        "claim_number": "CLM-2026-0142", "claim_type": "motor_collision", "policy_number": "POL-778812",
        "loss_time": "2026-03-03T18:40:00", "loss_location": "Junction of Mill Rd and Station St",
        "loss_gps": list(LOSS_GPS), "sla_days": 14,
        "description": "Stationary at junction, hit from behind by a white van."})
    photo("photo_1.jpg", "2026-03-03T18:52:10", seed=0)
    photo("photo_2.jpg", "2026-03-03T18:53:40", seed=1)
    photo("photo_3.jpg", "2026-03-01T10:12:00", seed=2)  # two days BEFORE the loss
    photo("photo_4.jpg", "2026-03-01T10:13:30", seed=3)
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
    write("policy.json", {"policy_number": "POL-778812", "start": "2025-06-01T00:00:00",
                          "end": "2026-05-31T23:59:59", "cover": "comprehensive", "excess": 250})
    write("witness_1.txt", "I was waiting to cross at about 18:40. The road was dry and the van "
                           "went straight into the back of the blue car. It was a rear impact.")
    write("witness_2.txt", "It had been raining all evening. I heard a bang around 18:45 and saw the van "
                           "stopped behind the car.")
    return OUT
