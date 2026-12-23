"""Deterministic extractors per evidence kind. Free text goes to app.ai."""
import io
import json
import os
import re
import uuid
from pathlib import Path

import cv2
import pymupdf
from PIL import Image

from . import ai, forms, ocr, reading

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


MAX_SCANNED = 15  # pages of one file read from pictures; each takes a few seconds


def is_document(kind: str, path: str) -> bool:
    """A PDF, or a picture of a document. (A `photo` is a picture of the damage, so there are no words to read.)"""
    suffix = Path(path).suffix.lower()
    return suffix == ".pdf" or (kind in PDF_KINDS and suffix in ocr.SUFFIXES)


def pages(path: str) -> list[dict]:
    """Each page as {text, rows, scanned}. A page with no text layer is read from its picture, once per file."""
    kept = Path(f"{path}.pages1.json")
    if kept.exists():
        return json.loads(kept.read_text(encoding="utf-8"))
    out, scanned = [], 0

    def look(im) -> dict:
        lines = ocr.read_image(im)
        return {"text": "\n".join(lines), "rows": lines, "scanned": True}

    if Path(path).suffix.lower() != ".pdf":
        with Image.open(path) as im:
            out, scanned = [look(im)], 1
    else:
        with pymupdf.open(path) as doc:
            for page in doc:
                text = page.get_text()
                if len("".join(text.split())) < 15 and page.get_images() and scanned < MAX_SCANNED:
                    scanned += 1
                    out.append(look(Image.open(io.BytesIO(page.get_pixmap(dpi=200).tobytes("png")))))
                else:
                    out.append({"text": text, "rows": ocr.rows([w[:5] for w in page.get_text("words")]), "scanned": False})
    if scanned:
        part = Path(f"{kept}.{uuid.uuid4().hex}")
        part.write_text(json.dumps(out), encoding="utf-8")
        os.replace(part, kept)
    return out


def pdf_pages(path: str) -> list[str]:
    return [p["text"] for p in pages(path)]


def extract_document(s, kind: str, path: str, sha256: str, use_ai: bool = True) -> tuple[list[dict], dict]:
    """Details from a document in any layout. Fixed labels first; the AI only looks for what they did not find.
    Whatever came from a scan or from the AI is unconfirmed until a person agrees with it."""
    read = pages(path)
    scanned = any(p["scanned"] for p in read)
    prov = {"kind": "parser", "id": f"form-{kind}", "version": "2", **({"scanned": True} if scanned else {})}
    if kind == "policy_wording":
        for n, p in enumerate(read, 1):
            m = re.search(r"Policy period:\s*(.{8,60})", p["text"], re.I)
            ends = reading.dates_in(m.group(1)) if m else []
            if len(ends) == 2:
                return [{"field": "wording_period", "value": ends, "quote": m.group(0).strip(), "locator": {"page": n},
                         **({"unconfirmed": True} if scanned else {})}], prov
        return [], prov
    facts, unsure = forms.read(kind, [p["rows"] for p in read])
    usable, _, _ = reading.check(kind, facts)
    wanted = set(reading.missing(kind, usable)) - set(unsure)
    if use_ai and ai.settings.ai_mode != "mock" and (wanted or not usable):
        text = "\n".join(row for p in read for row in p["rows"])
        have = {f["field"] for f in facts} | set(unsure)
        if text.strip():
            facts += [f for f in ai.read_document(s, kind, text, sha256) if f["field"] not in have]
    if scanned:
        facts = [{**f, "unconfirmed": True} for f in facts]
    return facts, {**prov, "unsure": unsure}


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


def words(kind: str, path: str) -> str | None:
    """All the text a person could read in a document, or None for files that are not made of words."""
    if is_document(kind, path):
        return "\n\n".join(pdf_pages(path))
    return read_text(path) if kind in TEXT_KINDS else None


def document_text(kind: str, path: str) -> str:
    """The words of a file, for the search index. Photos and videos contribute a description of what was extracted."""
    suffix = Path(path).suffix.lower()
    if is_document(kind, path):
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


TEXT_KINDS = {"witness_statement"}  # plain text, or a PDF or picture of the statement
JSON_KINDS = {"claim_form", "invoice", "estimate", "video_metadata", "policy", "photo_damage_tags", "valuation", "item_list"}
# Sent as a PDF, a scan or a photo of the paper.
PDF_KINDS = {"policy_wording", "witness_statement", *forms.FIELDS}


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


def _is_picture(filename: str, data: bytes) -> bool:
    if Path(filename).suffix.lower() not in ocr.SUFFIXES:
        return False
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        return True
    except Exception:
        return False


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
            return f"{filename} is not a picture the app can read. Send a JPG, PNG or HEIC, or choose another type."
    if kind in PDF_KINDS and is_pdf and Path(filename).suffix.lower() == ".pdf":
        return _broken_pdf(filename, data)
    if kind in PDF_KINDS and _is_picture(filename, data):
        return None
    if kind in JSON_KINDS:
        try:
            ok = isinstance(json.loads(data), dict)
        except ValueError:
            ok = False
        return None if ok else f"{filename} is not a {label} the app can read. Send " + (
            "a PDF, a photo of it or a JSON file" if kind in PDF_KINDS else "a JSON file") + ", or choose another type."
    if kind in TEXT_KINDS:
        return (f"{filename} is not text, a PDF or a picture the app can read. Send the {label} as one of those, or choose another type."
                if is_pdf or b"\0" in data else None)
    if kind in PDF_KINDS:
        return f"{filename} is not a PDF or a picture. Send the {label} as a PDF or a photo of it, or choose another type."
    return None


def extract(s, kind: str, path: str, sha256: str, use_ai: bool = True) -> tuple[list[dict], dict]:
    if kind == "photo":
        return extract_photo(path), {"kind": "parser", "id": "exif+ahash", "version": "1"}
    if kind == "video":
        return extract_video(path), {"kind": "parser", "id": "opencv", "version": "1"}
    if is_document(kind, path) and kind not in TEXT_KINDS:
        return extract_document(s, kind, path, sha256, use_ai)
    if kind in JSON_KINDS:
        return extract_json(kind, path), {"kind": "parser", "id": f"json-{kind}", "version": "1"}
    if kind in TEXT_KINDS:
        facts, prov = ai.extract_text_facts(s, words(kind, path), sha256, use_ai)
        if is_document(kind, path) and any(p["scanned"] for p in pages(path)):
            facts = [{**f, "unconfirmed": True} for f in facts]
        return facts, prov
    return [], {"kind": "none", "id": "unsupported", "version": "1"}
