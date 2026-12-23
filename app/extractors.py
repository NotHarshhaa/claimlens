"""Deterministic extractors per evidence kind. Free text goes to app.ai."""
import io
import json
import re
from datetime import datetime
from pathlib import Path

import cv2
import pymupdf
from PIL import Image

from . import ai, reading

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
    raw = str(sub.get(DATETIME_ORIGINAL) or "").strip("\0 ")  # "YYYY:MM:DD HH:MM:SS"
    if raw and not raw.startswith("0000"):  # zeros mean the camera clock was never set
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


def read_text(path: str) -> str:
    """UTF-8, or the Windows encoding that older office software still writes. Never the encoding of this computer."""
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def extract_json(kind: str, path: str) -> list[dict]:
    doc = json.loads(read_text(path))
    loc = lambda key: {"json_key": key}  # noqa: E731
    facts = []
    if doc.get("property_address") and kind != "policy":
        facts.append({"field": "property_address", "value": doc["property_address"], "locator": loc("property_address")})
    if kind in ("invoice", "estimate", "item_list"):
        lines = doc.get("lines", [])
        for key in ("number", "vendor", "date", "total"):
            if key in doc:
                facts.append({"field": f"{kind}_{key}", "value": doc[key], "locator": loc(key)})
        amounts = [reading.money(l.get("amount")) for l in lines]
        if lines and None not in amounts:  # a sum that skips a line would be wrong, so there is none
            facts.append({"field": f"{kind}_line_sum", "value": round(sum(amounts), 2), "locator": loc("lines[*].amount")})
        if lines:
            facts.append({"field": f"{kind}_parts", "value": sorted({l["part"] for l in lines if l.get("part")}),
                          "locator": loc("lines[*].part")})
    elif kind == "video_metadata":
        for key in ("creation_time", "duration_s", "device"):
            if key in doc:
                facts.append({"field": f"video_{key}", "value": doc[key], "locator": loc(key)})
        if doc.get("gps"):
            facts.append({"field": "gps", "value": doc["gps"], "locator": loc("gps")})
    elif kind == "policy":
        for key in ("policy_number", "vehicle_registration", "start", "end", "cover", "excess",
                    "property_address", "buildings_sum_insured", "contents_sum_insured", "covers"):
            if key in doc:
                facts.append({"field": f"policy_{key}", "value": doc[key], "locator": loc(key)})
    elif kind == "valuation":
        for key in ("valuer", "valuation_date", "rebuild_cost", "contents_value"):
            if key in doc:
                facts.append({"field": key, "value": doc[key], "locator": loc(key)})
    elif kind == "photo_damage_tags":  # optional sidecar from a vision model or an assessor
        facts.append({"field": "visible_damage_parts", "value": sorted(doc.get("parts", [])), "locator": loc("parts")})
    else:  # claim_form and anything else structured
        for key, value in doc.items():
            facts.append({"field": key, "value": value, "locator": loc(key)})
    return facts


def pdf_pages(path: str) -> list[str]:
    with pymupdf.open(path) as doc:
        return [page.get_text() for page in doc]


def _labelled_lines(path: str) -> list[tuple[int, str, str, str]]:
    """(page, label, value, whole line) for every 'Label: value' line of a form-like PDF."""
    out = []
    for n, text in enumerate(pdf_pages(path), 1):
        for line in text.splitlines():
            m = re.match(r"^\s*([A-Za-z][A-Za-z \-]{2,40}):\s*(.+?)\s*$", line)
            if m:
                out.append((n, m.group(1).strip().lower(), m.group(2), line.strip()))
    return out


def extract_pdf(kind: str, path: str) -> list[dict]:
    """Structured fields from partner forms. Each fact carries the line it was read from and its page."""
    facts: list[dict] = []
    if kind == "policy_wording":
        for page, text in enumerate(pdf_pages(path), 1):
            m = re.search(r"Policy period:\s*(\d{1,2} \w+ \d{4}) to (\d{1,2} \w+ \d{4})", text)
            try:
                period = m and [datetime.strptime(d, "%d %B %Y").date().isoformat() for d in m.groups()]
            except ValueError:
                continue
            if period:
                return [{"field": "wording_period", "value": period, "quote": m.group(0), "locator": {"page": page}}]
        return []
    lines = _labelled_lines(path)

    def add(field, value, page, line):
        facts.append({"field": field, "value": value, "quote": line, "locator": {"page": page}})

    parts, amounts = [], []
    for page, label, value, line in lines:
        if label == "property address":
            add("property_address", value, page, line)
        elif kind == "fire_report":
            if label in ("incident date", "report number", "cause", "damaged areas"):
                add({"incident date": "fire_incident_date", "report number": "fire_report_number", "cause": "fire_cause",
                     "damaged areas": "fire_damaged_areas"}[label], value, page, line)
        elif kind == "valuation":
            if label in ("valuer", "valuation date"):
                add(label.replace(" ", "_"), value, page, line)
            elif label in ("rebuild cost", "contents value") and reading.money(value) is not None:
                add(label.replace(" ", "_"), reading.money(value), page, line)
        elif kind == "police_report":
            if label == "incident date":
                add("police_incident_date", value, page, line)
            elif label == "incident time":
                add("police_incident_time", value, page, line)
            elif label == "report number":
                add("police_report_number", value, page, line)
            elif label == "vehicle registration":
                add("vehicle_registration", value.upper(), page, line)
        elif kind == "invoice":
            if label in ("invoice number", "vendor", "invoice date"):
                add({"invoice number": "invoice_number", "vendor": "invoice_vendor",
                     "invoice date": "invoice_date"}[label], value, page, line)
            elif label == "vehicle registration":
                add("vehicle_registration", value.upper(), page, line)
            elif label == "total" and reading.money(value) is not None:
                add("invoice_total", reading.money(value), page, line)
            elif label == "line":
                part, _, amount = (x.strip() for x in value.partition("|"))
                if reading.money(amount) is not None:
                    amounts.append(reading.money(amount))
                    if part not in ("labour", "labor"):
                        parts.append(part)
        elif kind == "expert_report":
            if label == "pre-existing damage":
                add("expert_pre_existing_parts", sorted(p.strip() for p in value.split(",") if p.strip()), page, line)
            elif label == "consistent with reported loss":
                add("expert_consistent_with_loss", value.lower().startswith("y"), page, line)
            elif label == "recommended action":
                add("expert_recommendation", value, page, line)
            elif label == "inspection date":
                add("expert_inspection_date", value, page, line)
    if kind == "invoice" and amounts:
        facts.append({"field": "invoice_line_sum", "value": round(sum(amounts), 2), "locator": {"lines": "Line: * | amount"}})
        facts.append({"field": "invoice_parts", "value": sorted(set(parts)), "locator": {"lines": "Line: part | *"}})
    return facts


def extract_video(path: str) -> list[dict]:
    cap = cv2.VideoCapture(path)
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.set(cv2.CAP_PROP_POS_FRAMES, frames // 2)
        ok, mid = cap.read()
    finally:
        cap.release()
    facts = [{"field": "video_file_duration_s", "value": round(frames / fps, 2) if fps else 0, "locator": {"cv2": "frames/fps"}},
             {"field": "video_frame_count", "value": frames, "locator": {"cv2": "CAP_PROP_FRAME_COUNT"}},
             {"field": "video_resolution", "value": f"{w}x{h}", "locator": {"cv2": "frame size"}}]
    if ok:
        gray = cv2.resize(cv2.cvtColor(mid, cv2.COLOR_BGR2GRAY), (8, 8)).flatten()
        bits = "".join("1" if v >= gray.mean() else "0" for v in gray)
        facts.append({"field": "video_keyframe_hash", "value": f"{int(bits, 2):016x}", "locator": {"frame": frames // 2}})
    return facts


def document_text(kind: str, path: str) -> str:
    """The words of a file, for the search index. Photos and videos contribute a description of what was extracted."""
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        return "\n\n".join(f"[page {n}]\n{t}" for n, t in enumerate(pdf_pages(path), 1))
    if suffix in (".txt", ".md"):
        return read_text(path)
    if suffix == ".json":
        try:
            doc = json.loads(read_text(path))
        except ValueError:
            return ""
        return "\n".join(f"{k}: {json.dumps(v) if isinstance(v, (list, dict)) else v}" for k, v in doc.items())
    return ""


TEXT_KINDS = {"witness_statement"}
JSON_KINDS = {"claim_form", "invoice", "estimate", "video_metadata", "policy", "photo_damage_tags", "valuation", "item_list"}
PDF_KINDS = {"police_report", "invoice", "expert_report", "policy_wording", "fire_report", "valuation"}


KINDS = {"photo", "video"} | TEXT_KINDS | JSON_KINDS | PDF_KINDS


def _broken_pdf(filename: str, data: bytes) -> str | None:
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                return f"{filename} is locked with a password. Send a copy without one."
            if doc.page_count:
                return None
    except Exception:
        pass
    return f"{filename} is damaged and cannot be opened. Send it again."


def wrong_type(kind: str, filename: str, data: bytes) -> str | None:
    """Why this file cannot be the kind of evidence it was sent as, or None if it can."""
    label = kind.replace("_", " ")
    if kind not in KINDS:
        return f"{label} is not a type of evidence the app knows. Choose one of: {', '.join(sorted(KINDS)).replace('_', ' ')}."
    is_pdf = data.lstrip()[:5] == b"%PDF-"
    if kind == "photo":
        try:
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
            return None
        except Exception:
            return f"{filename} is not a picture the app can read. Send a JPG or PNG, or choose another type."
    if kind in PDF_KINDS and is_pdf and Path(filename).suffix.lower() == ".pdf":
        return _broken_pdf(filename, data)
    if kind in JSON_KINDS:
        try:
            ok = isinstance(json.loads(data), dict)
        except ValueError:
            ok = False
        return None if ok else f"{filename} is not a {label} the app can read. Send a JSON file" + (
            " or a PDF" if kind in PDF_KINDS else "") + ", or choose another type."
    if kind in PDF_KINDS:
        return f"{filename} is not a PDF. Send the {label} as a PDF, or choose another type."
    if kind in TEXT_KINDS and (is_pdf or b"\0" in data):
        return f"{filename} is not a text file. Send the {label} as plain text, or choose another type."
    return None


def extract(s, kind: str, path: str, sha256: str) -> tuple[list[dict], dict]:
    if kind == "photo":
        return extract_photo(path), {"kind": "parser", "id": "exif+ahash", "version": "1"}
    if kind == "video":
        return extract_video(path), {"kind": "parser", "id": "opencv", "version": "1"}
    if Path(path).suffix.lower() == ".pdf" and kind in PDF_KINDS:
        return extract_pdf(kind, path), {"kind": "parser", "id": f"pdf-{kind}", "version": "1"}
    if kind in JSON_KINDS:
        return extract_json(kind, path), {"kind": "parser", "id": f"json-{kind}", "version": "1"}
    if kind in TEXT_KINDS:
        return ai.extract_text_facts(s, read_text(path), sha256)
    return [], {"kind": "none", "id": "unsupported", "version": "1"}
