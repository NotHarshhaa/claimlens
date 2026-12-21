"""Deterministic extractors per evidence kind. Free text goes to app.ai."""
import json
from pathlib import Path

from PIL import Image

from . import ai

EXIF_IFD, GPS_IFD = 0x8769, 0x8825
DATETIME_ORIGINAL, SOFTWARE = 36867, 305


def _gps_to_deg(values, ref) -> float | None:
    try:
        d, m, s = (float(v) for v in values)
        deg = d + m / 60 + s / 3600
        return round(-deg if ref in ("S", "W") else deg, 6)
    except Exception:
        return None


def average_hash(path: str) -> str:
    """8x8 average hash: a cheap perceptual fingerprint for near-duplicate photos."""
    with Image.open(path) as im:
        px = list(im.convert("L").resize((8, 8)).tobytes())
    avg = sum(px) / len(px)
    return f"{int(''.join('1' if p >= avg else '0' for p in px), 2):016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def extract_photo(path: str) -> list[dict]:
    facts = []
    with Image.open(path) as im:
        exif = im.getexif()
        sub = exif.get_ifd(EXIF_IFD)
        gps = exif.get_ifd(GPS_IFD)
    if sub.get(DATETIME_ORIGINAL):
        raw = str(sub[DATETIME_ORIGINAL])  # "YYYY:MM:DD HH:MM:SS"
        iso = raw[:10].replace(":", "-") + "T" + raw[11:]
        facts.append({"field": "capture_time", "value": iso, "locator": {"exif": "DateTimeOriginal"}})
    if exif.get(SOFTWARE):
        facts.append({"field": "editing_software", "value": str(exif[SOFTWARE]), "locator": {"exif": "Software"}})
    if gps.get(2) and gps.get(4):
        lat, lon = _gps_to_deg(gps[2], gps.get(1)), _gps_to_deg(gps[4], gps.get(3))
        if lat is not None and lon is not None:
            facts.append({"field": "gps", "value": [lat, lon], "locator": {"exif": "GPSInfo"}})
    facts.append({"field": "phash", "value": average_hash(path), "locator": {"pixels": "8x8 average hash"}})
    return facts


def extract_json(kind: str, path: str) -> list[dict]:
    doc = json.loads(Path(path).read_text())
    loc = lambda key: {"json_key": key}  # noqa: E731
    facts = []
    if kind in ("invoice", "estimate"):
        lines = doc.get("lines", [])
        for key in ("number", "vendor", "date", "total"):
            if key in doc:
                facts.append({"field": f"{kind}_{key}", "value": doc[key], "locator": loc(key)})
        facts.append({"field": f"{kind}_line_sum", "value": round(sum(float(l["amount"]) for l in lines), 2),
                      "locator": loc("lines[*].amount")})
        facts.append({"field": f"{kind}_parts", "value": sorted({l["part"] for l in lines if l.get("part")}),
                      "locator": loc("lines[*].part")})
    elif kind == "video_metadata":
        for key in ("creation_time", "duration_s", "device"):
            if key in doc:
                facts.append({"field": f"video_{key}", "value": doc[key], "locator": loc(key)})
        if doc.get("gps"):
            facts.append({"field": "gps", "value": doc["gps"], "locator": loc("gps")})
    elif kind == "policy":
        for key in ("policy_number", "start", "end", "cover", "excess"):
            if key in doc:
                facts.append({"field": f"policy_{key}", "value": doc[key], "locator": loc(key)})
    elif kind == "photo_damage_tags":  # optional sidecar from a vision model or an assessor
        facts.append({"field": "visible_damage_parts", "value": sorted(doc.get("parts", [])), "locator": loc("parts")})
    else:  # claim_form and anything else structured
        for key, value in doc.items():
            facts.append({"field": key, "value": value, "locator": loc(key)})
    return facts


TEXT_KINDS = {"witness_statement", "expert_report", "police_report"}
JSON_KINDS = {"claim_form", "invoice", "estimate", "video_metadata", "policy", "photo_damage_tags"}


def extract(s, kind: str, path: str, sha256: str) -> tuple[list[dict], dict]:
    if kind == "photo":
        return extract_photo(path), {"kind": "parser", "id": "exif+ahash", "version": "1"}
    if kind in JSON_KINDS:
        return extract_json(kind, path), {"kind": "parser", "id": f"json-{kind}", "version": "1"}
    if kind in TEXT_KINDS:
        return ai.extract_text_facts(s, Path(path).read_text(errors="replace"), sha256)
    return [], {"kind": "none", "id": "unsupported", "version": "1"}
