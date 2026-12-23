"""Find the details the checks need in a document, whatever words and layout its sender used. No model is called.

Works on rows of text whose columns are at least two spaces apart (see ocr.rows). When a detail appears twice with
different values it is reported and left out: which one is right is for a person to say. A detail that has no label of
its own, such as a date in a sentence, is only taken when there is one candidate, and is unconfirmed until a person agrees.
"""
import re
import unicodedata

from . import reading

# field -> labels, best first. Labels are compared after `canon`, so "Reg. No" and "Registration number" are the same.
_REG = ["vehicle reg", "vehicle reg no", "reg", "reg no", "reg mark", "vrm", "vehicle reg mark", "no plate"]
_ADDRESS = ["property address", "insured address", "address of property", "address of insured property", "risk address",
            "site address", "address of loss", "address of incident"]
_TOTAL = ["grand total", "total inc vat", "total including vat", "invoice total", "estimate total", "total payable", "total to pay",
          "total due", "total amount", "total cost", "total", "amount due", "total claimed", "total value"]


_EVENTS = ["incident", "offence", "accident", "collision", "occurrence", "loss", "fire", "event", "call"]


def _incident(prefix: str) -> dict:
    return {f"{prefix}_incident_date": [x for e in _EVENTS for x in (f"{e} date", f"date of {e}", f"date and time of {e}",
                                                                     f"date time of {e}", f"{e} date and time", f"{e} date time")]
            + ["occurred on", "date occurred", "occurred"]}


FIELDS: dict[str, dict[str, list[str]]] = {
    "police_report": {**_incident("police"),
                      "police_incident_time": ["incident time", "time of incident", "time of offence", "time of accident",
                                               "time of collision", "time occurred"],
                      "police_report_number": ["report no", "report ref", "crime ref", "crime ref no", "crime no", "incident no",
                                               "incident ref", "police ref", "police ref no", "urn", "cad no", "collision ref", "collision no", "accident ref",
                                               "accident no", "ref no", "ref", "our ref"],
                      "vehicle_registration": _REG, "property_address": _ADDRESS},
    "fire_report": {**_incident("fire"),
                    "fire_report_number": ["report no", "report ref", "incident no", "incident ref", "ref no", "ref"],
                    "fire_cause": ["cause", "cause of fire", "probable cause", "likely cause", "supposed cause", "most likely cause"],
                    "fire_damaged_areas": ["damaged areas", "areas damaged", "extent of damage", "rooms affected"],
                    "property_address": _ADDRESS},
    "valuation": {"valuer": ["valuer", "surveyor", "valued by", "prepared by"],
                  "valuation_date": ["valuation date", "date of valuation", "inspection date", "date of inspection", "date"],
                  "rebuild_cost": ["rebuild cost", "rebuilding cost", "reinstatement cost", "reinstatement value",
                                   "cost of rebuilding", "cost to rebuild", "total rebuild cost"],
                  "contents_value": ["contents value", "value of contents", "contents", "total contents value"],
                  "property_address": [*_ADDRESS, "property"]},
    "expert_report": {"expert_pre_existing_parts": ["pre existing damage", "pre accident damage", "pre incident damage", "pre loss damage",
                                                    "previous damage", "prior damage", "old damage"],
                      "expert_consistent_with_loss": ["consistent with reported loss", "consistent with loss",
                                                      "consistent with incident", "consistent with reported incident",
                                                      "consistent with accident", "consistent with reported accident"],
                      "expert_recommendation": ["recommended action", "recommendation", "recommendations"],
                      "expert_inspection_date": ["inspection date", "date of inspection", "inspected on", "date inspected"],
                      "vehicle_registration": _REG, "property_address": _ADDRESS},
    "policy": {"policy_policy_number": ["policy no", "policy ref", "certificate no"],
               "policy_start": ["start date", "cover starts", "effective date", "inception date", "effective from", "valid from",
                                "cover start date", "start"],
               "policy_end": ["end date", "cover ends", "expiry date", "expires", "expires on", "valid to", "valid until",
                              "renewal date", "cover end date", "end"],
               "policy_vehicle_registration": _REG,
               "policy_cover": ["cover", "type of cover", "cover type", "level of cover"],
               "policy_excess": ["excess", "policy excess", "total excess"],
               "policy_property_address": _ADDRESS,
               "policy_buildings_sum_insured": ["buildings sum insured", "buildings", "sum insured buildings", "buildings cover"],
               "policy_contents_sum_insured": ["contents sum insured", "contents", "sum insured contents", "contents cover"]},
    "claim_form": {"vehicle_registration": _REG, "property_address": _ADDRESS},
}
for _kind, _name in (("invoice", "invoice"), ("estimate", "estimate"), ("item_list", "list")):
    FIELDS[_kind] = {f"{_kind}_number": [f"{_name} no", f"{_name} ref", "quote no", "quotation no", "quote ref", "job no", "ref no", "ref", "no"],
                     f"{_kind}_vendor": ["vendor", "repairer", "garage", "from", "company", "supplier"],
                     f"{_kind}_date": [f"{_name} date", f"date of {_name}", "quote date", "quotation date", "tax point", "issue date",
                                       "date issued", "date of issue", "date"],
                     f"{_kind}_total": _TOTAL, "vehicle_registration": _REG, "property_address": _ADDRESS}
FIELDS["item_list"].pop("vehicle_registration")
BILLS = ("invoice", "estimate", "item_list")
_PERIOD = {"policy period", "period of insurance", "period of cover", "cover period", "insurance period", "period", "cover dates"}

_SHORT = {"number": "no", "num": "no", "nr": "no", "nos": "no", "reference": "ref", "registration": "reg", "incl": "inc"}
_PLATE = re.compile(r"\b[A-Z]{2}\d{2}\s?[A-Z]{3}\b")
_VALUE_THEN_LABEL = re.compile(r"(\s{2,})(\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|[A-Z]{2}\d{2}\s?[A-Z]{3}) (?=[A-Z][a-z])")  # columns set close together
_MONEY = r"-?\s*(?:£|GBP)?\s*-?\d[\d,]*(?:\.\d{1,2})?"
_AMOUNT = re.compile(rf"^(?:-?\s*(?:£|GBP)\s*-?\d[\d,]*(?:\.\d{{1,2}})?|-?\d[\d,]*\.\d{{2}})$", re.I)  # clearly money: a sign or pence
_NOT_ITEMS = re.compile(r"^(?:net|total|grand|balance|amount|paid|payment|deposit|less|excess|due|carried|brought"
                        r"|card|cash|change|visa|mastercard|debit|credit card|contactless)\b|\bsub ?total\b")
_ITEM_HEADINGS = {"description", "item", "details", "work", "work done", "qty", "quantity", "price", "unit price", "amount", "cost", "net", "hours", "hrs"}
_LABEL = r"[A-Za-z][A-Za-z0-9 /.()'&\-]{0,60}?"
_TIME = re.compile(r"(?<![\d:./])(\d{1,2})[:.](\d{2})(?::\d{2})?\s*([ap])\.?m\b|(?<![\d:./])(\d{1,2}):(\d{2})(?!\d)|(?<![\d:./])(\d{2})(\d{2})\s*(?:hrs?|hours)\b"
                   r"|(?<![\d:./])(\d{1,2})\s*([ap])\.?m\b", re.I)

# The names used for damage in photos, so a bill can be compared with a picture. Nearside is a car's left in the UK.
_SIDE = {"left": "left", "nearside": "left", "n s": "left", "ns": "left", "lh": "left", "passenger side": "left",
         "right": "right", "offside": "right", "o s": "right", "os": "right", "rh": "right", "driver side": "right", "drivers side": "right"}
_PARTS = [(r"(front|frt) bumper", "front_bumper"), (r"(rear|back|rr) bumper", "rear_bumper"), (r"bonnet|hood", "bonnet"),
          (r"tailgate|boot ?lid|boot door", "tailgate"), (r"windscreen|windshield", "windscreen"),
          (r"rear (window|screen)|back window", "rear_window"), (r"wings?|fenders?", "wing"), (r"wheels?|alloys?", "wheel"),
          (r"doors?", "door"), (r"roof", "roof"), (r"ceilings?", "ceiling"), (r"walls?|plaster(ing|work)?", "wall"),
          (r"floor(ing|s|boards?)?|carpets?", "floor"), (r"windows?", "window"), (r"stairs?|staircase", "stairs"),
          (r"chimney", "chimney"), (r"kitchen (units?|cabinets?|cupboards?)", "kitchen_units"),
          (r"electrics|electrical|rewir(e|ing)|wiring", "electrics"), (r"furniture|sofas?", "furniture")]


def canon(label: str) -> str:
    plain = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()  # a speck on a fax is read as an accent
    words = re.sub(r"[^a-z0-9]+", " ", plain.lower()).split()
    return " ".join(_SHORT.get(w, w) for w in words)


def part_name(words: str) -> str | None:
    """The photo word for a billed item ("N/S headlamp unit" -> headlight_left), or None for labour, paint and the like."""
    text = f" {canon(words)} "
    lamp = "headlight" if re.search(r" (headlights?|headlamps?|head (light|lamp)s?) ", text) else \
        "rear_light" if re.search(r" ((rear|tail|back) (light|lamp)s?|tail(light|lamp)s?) ", text) else None
    if lamp:
        sides = {side for word, side in _SIDE.items() if f" {word} " in text}
        return f"{lamp}_{sides.pop()}" if len(sides) == 1 else None  # the side matters, so it is never guessed
    return next((name for pattern, name in _PARTS if re.search(rf" ({pattern}) ", text)), None)


def times_in(text: str) -> set[str]:
    """Every time of day in a piece of text as HH:MM (18:40, 6.40pm, 1840 hrs)."""
    found = set()
    for m in _TIME.finditer(text):
        hour, minute, half = (m[1], m[2], m[3]) if m[1] else (m[4], m[5], None) if m[4] else (m[6], m[7], None) if m[6] else (m[8], 0, m[9])
        hour, minute = int(hour), int(minute)
        if half:
            hour = hour % 12 + (12 if half.lower() == "p" else 0) if 1 <= hour <= 12 else 99
        if hour < 24 and minute < 60:
            found.add(f"{hour:02}:{minute:02}")
    return found


def time_in(text: str) -> str | None:
    """The one time of day in a piece of text, or None when there is none or more than one."""
    found = times_in(text)
    return found.pop() if len(found) == 1 else None


def _pairs(row: str) -> list[tuple[str, str, str]]:
    """(label, value, words it was read from) for each label in a row, with or without a colon."""
    out, cells = [], re.split(r"\s{2,}", row.strip())
    for i, cell in enumerate(cells):
        after = cells[i + 1] if i + 1 < len(cells) else ""
        cell = re.sub(r"\s*#\s*:?\s*", " no: ", cell, count=1).strip()
        m = re.match(rf"^({_LABEL})\s*[:?]\s*(.*)$", cell)
        if m and m.group(2):
            out.append((canon(m.group(1)), m.group(2).strip(), cell))
        elif m and after:
            out.append((canon(m.group(1)), after, f"{cell} {after}"))
        elif not m and after and not re.match(rf"^{_LABEL}(?<=[A-Za-z.)])\s*[:#]", after):
            out.append((canon(cell), after if len(cells) == 2 else cells[-1] if _AMOUNT.match(cells[-1]) else after, row.strip()))
        if not m and (t := re.match(rf"^([A-Za-z][A-Za-z ().]*?)\s+({_MONEY})$", cell)):
            out.append((canon(t.group(1)), t.group(2).strip(), cell))
    return out


def _same(field: str, value):
    if field in reading.MONEY:
        return reading.money(value)
    if field in reading.DATES:
        return reading.parse_date(value)
    return canon(str(value)).replace(" ", "")


def _fact(field: str, value, page: int, quote: str, **extra) -> dict:
    return {"field": field, "value": value, "quote": quote, "locator": {"page": page}, **extra}


_UNCLEAR = re.compile(r"\b(unable|unknown|undetermined|unclear|uncertain|inconclusive|cannot|could not|can t|couldn t|possibly|tbc|to be confirmed"
                      r"|not (yet )?(known|determined|assessed|inspected|examined|possible|clear|stated|recorded|sure|applicable|available)"
                      r"|no (opinion|comment|conclusion|information|access|answer|view))\b")


def _yes_or_no(value: str) -> bool | None:
    """An expert's answer, or None when it is neither: "unable to determine" is not a no."""
    said = canon(value)
    if _UNCLEAR.search(said):
        return None
    if re.match(r"(yes|y|true|consistent|fully consistent)\b", said):
        return True
    return False if re.match(r"(no|false|not consistent|inconsistent)\b|n$", said) else None


def _old_damage(value: str) -> tuple[list[str], bool] | None:
    """(parts, whether each is one the app knows), an empty list for "none", or None when the answer is unclear."""
    if _UNCLEAR.search(canon(value)):
        return None
    parts, known = set(), True
    for p in (p.strip() for p in re.split(r",|;| and ", value)):
        name = p if re.fullmatch(r"[a-z]+(_[a-z]+)+", p) else part_name(p)
        if name or (p and not re.match(r"(none|no|nil|n a)\b", canon(p))):
            parts.add(name or p)
            known &= bool(name)
    return sorted(parts), known


def _typed(field: str, value: str):
    if field.endswith("vehicle_registration"):
        return value.upper()
    if field.endswith("_incident_time"):
        return time_in(value) or value
    return value


def _inline(cell: str, rank: dict) -> tuple[str, str] | None:
    """(label, value) from a cell such as "Invoice no 77120", where only words separate the two. The value must look right."""
    words = re.sub(r"(?<=[A-Za-z])/(?=[A-Za-z]{3})", " ", cell).split()
    for start in range(min(3, len(words))):
        for end in range(min(len(words) - 1, start + 6), start, -1):
            label = canon(" ".join(words[start:end]))
            if label not in rank or (start and " " not in label):
                continue
            field, value = rank[label][0], " ".join(words[end:])
            if (field in reading.DATES and reading.parse_date(value)) or (field.endswith("registration") and _PLATE.fullmatch(value.upper())) \
                    or (field.endswith("_number") and re.fullmatch(r"(?=\S*\d)[\w/-]+", value) and not reading.parse_date(value)):
                return label, value
    return None


def _item(row: str) -> tuple[str, float] | None:
    """(what, amount) when a row of a bill ends in an amount of money. Quantity, part number and unit price columns are left out."""
    cells = re.split(r"\s{2,}", row.strip())
    if t := re.match(r"^(.*?)\s+(-?(?:£|GBP ?)?-?[\d,]+\.\d{2})$", cells[-1], re.I):
        if len(cells) == 1 or not re.search(r"[A-Za-z]", t.group(1)):  # one gap, or a quantity set close to the price
            cells[-1:] = [t.group(1), t.group(2)]
    if len(cells) < 2 or not _AMOUNT.match(cells[-1]):
        return None
    words = [c for c in cells[:-1] if re.search(r"[A-Za-z]", c)]
    return (" ".join(words), reading.money(cells[-1])) if words else None


def _unlabelled(kind: str, pages: list[list[str]], have: set[str]) -> list[dict]:
    """Details that stand on their own: the only date on a bill, the only vehicle, the day a sentence says the crash happened."""
    out, fields = [], FIELDS.get(kind, {})
    if "vehicle_registration" in fields and not have & {"vehicle_registration", "vehicles_mentioned"}:
        seen = {p.group(0).replace(" ", ""): (p.group(0), n, row) for n, rows in enumerate(pages, 1) for row in rows for p in _PLATE.finditer(row.upper())}
        if len(seen) == 1:
            value, n, row = next(iter(seen.values()))
            out.append(_fact("vehicle_registration", value, n, row, unconfirmed=True))
        elif seen:
            _, n, row = next(iter(seen.values()))
            out.append(_fact("vehicles_mentioned", sorted(seen), n, row, unconfirmed=True))
    if kind in BILLS and f"{kind}_date" not in have:
        days = {d: (n, row) for n, rows in enumerate(pages, 1) for row in rows if not _item(row) for d in reading.dates_in(row)}  # not the day of one job
        if len(days) == 1:
            day, (n, row) = next(iter(days.items()))
            out.append(_fact(f"{kind}_date", day, n, row, unconfirmed=True))
    prefix = {"police_report": "police", "fire_report": "fire"}.get(kind)
    if prefix and f"{prefix}_incident_date" not in have:
        days, times = {}, {}
        for n, rows in enumerate(pages, 1):
            wide = max(map(len, rows), default=0)
            # A short row ends a heading or a paragraph, and a row with columns is part of a table: neither runs on into the next.
            text = "".join(f"\n{row}\n" if "   " in row.strip() else row + (" " if len(row) > 0.7 * wide else "\n") for row in rows)
            text = re.sub(r"\b(https?|www)\S+", " ", text)  # the words in a web address say nothing about the crash
            for said in re.split(r"(?<=[.?!])\s+(?=[A-Z])|\n", text):
                found = reading.dates_in(said)
                if found and re.search(rf"\b({'|'.join(_EVENTS)})\b", said, re.I):  # every candidate counts, so two are never one
                    days.update({d: (n, said) for d in found})
                    times.update({t: (n, said) for t in times_in(said)})
        if len(days) == 1:
            day, (n, said) = next(iter(days.items()))
            out.append(_fact(f"{prefix}_incident_date", day, n, said, unconfirmed=True))
            if f"{prefix}_incident_time" in fields and f"{prefix}_incident_time" not in have and len(times) == 1:
                at, (n, said) = next(iter(times.items()))
                out.append(_fact(f"{prefix}_incident_time", at, n, said, unconfirmed=True))
    return out


def bill_facts(kind: str, items: list[tuple[str, float]], vat: float, total: float | None, sure: bool) -> list[dict]:
    """What the lines of a bill add up to, and the parts they name. A reading that does not add up may be ours, so it is unconfirmed."""
    if not items:
        return []
    lines = round(sum(a for _, a in items), 2)
    added = lines if total is not None and abs(lines - total) <= 0.01 else round(lines + vat, 2)
    doubt = {} if sure or (total is not None and abs(added - total) <= 0.01) else {"unconfirmed": True}
    where = {"locator": {"lines": len(items), "vat": vat} if vat else {"lines": len(items)}}
    out = [{"field": f"{kind}_line_sum", "value": added, **where, **doubt}]
    if kind != "item_list":
        out.append({"field": f"{kind}_parts", "value": sorted({p for d, _ in items if (p := d if sure else part_name(d))}), **where, **doubt})
    return out


def read(kind: str, pages: list[list[str]]) -> tuple[list[dict], dict[str, str]]:
    """(facts, {field: problem}) from the rows of each page."""
    pages = [[_VALUE_THEN_LABEL.sub(r"\1\2   ", unicodedata.normalize("NFKC", row)) for row in lines]  # some PDFs join "fi" into one letter
             for lines in pages]
    fields = FIELDS.get(kind, {})
    rank = {label: (field, n) for field, labels in reversed(fields.items()) for n, label in enumerate(labels)}
    found: dict[str, list[tuple]] = {}
    facts, problems, items, legacy, vat = [], {}, [], [], 0.0
    plates = {p.group(0).replace(" ", "") for lines in pages for row in lines for p in _PLATE.finditer(row.upper())}
    for page, lines in enumerate(pages, 1):
        for n, row in enumerate(lines):
            pairs = _pairs(row)
            cells = re.split(r"\s{2,}", row.strip())
            pairs += [(*p, cell) for cell in cells if ":" not in cell and (p := _inline(cell, rank))]
            under = re.split(r"\s{2,}", lines[n + 1].strip()) if n + 1 < len(lines) else []
            items_below = kind in BILLS and (_item("   ".join(under)) or any(rank.get(canon(c), ("",))[0] in reading.MONEY or canon(c) in _ITEM_HEADINGS for c in cells))
            if len(cells) == len(under) and not items_below and not re.search(r"\d", row) and sum(canon(c) in rank for c in cells) > 1:  # a row of headings
                pairs = [(canon(c), v, f"{c} {v}") for c, v in zip(cells, under)
                         if canon(c) in rank and rank[canon(c)][0] not in reading.MONEY]  # a price below "Total" is one item's
            for label, value, quote in pairs:
                if kind == "policy" and label in _PERIOD:
                    ends = reading.dates_in(value)
                    if len(ends) == 2:
                        found.setdefault("policy_start", []).append((-1, ends[0], page, quote))
                        found.setdefault("policy_end", []).append((-1, ends[1], page, quote))
                    continue
                if label not in rank and (asked := re.fullmatch(r"(?:(?:is|was|are|were) )?(?:the |all |this )?(?!not )(?:\w+ )?(consistent with .+)", label)):
                    label = asked.group(1).replace("with the ", "with ")  # "inconsistent with" and "not consistent with" ask the opposite
                if label in rank:
                    field, place = rank[label]
                    if canon(value) in rank and not re.search(r"\d", value):
                        continue  # the next label, not a value
                    if field in reading.MONEY and reading.money(value) is None and not re.search(r"\d", value):
                        continue  # a column heading, not an amount
                    if (field in reading.DATES or field.endswith("_number")) and not re.search(r"\d", value):
                        continue
                    found.setdefault(field, []).append((place, value, page, quote))
                    clock = field.replace("_date", "_time")
                    if clock != field and clock in fields and "time" in label and (at := time_in(value)):
                        found.setdefault(clock, []).append((0, at, page, quote))
            if kind in BILLS:
                m = re.match(r"^\s*line\s*:\s*(.+?)\s*\|\s*(.+?)\s*$", row, re.I)
                if m and reading.money(m.group(2)) is not None:
                    legacy.append((m.group(1), reading.money(m.group(2))))
                if not m and (item := _item(row)):
                    name, amount = canon(item[0]), item[1]
                    if re.match(r"^(vat|v a t|tax)\b", name):
                        vat += amount
                    elif not _NOT_ITEMS.search(name) and name not in rank and ":" not in item[0]:
                        items.append(item)
    for field in fields:
        got = found.get(field)
        if not got:
            continue
        best = [g for g in got if g[0] == min(x[0] for x in got)]
        values = {str(_same(field, g[1])): g for g in best}
        named = {_typed(field, g[1]).replace(" ", "") for g in got} | plates if field == "vehicle_registration" else ()
        if len(named) > 1:
            # Other people's vehicles are named too. Which one is insured is not said, so none is compared.
            facts.append(_fact("vehicles_mentioned", sorted(named), got[0][2], got[0][3]))
        elif len(values) > 1:
            problems[field] = (f"It gives more than one {field.split('_', 1)[1].replace('_', ' ') if '_' in field else field}: "
                               + " and ".join(str(g[1]) for g in values.values()))
        else:
            _, value, page, quote = best[0]
            extra = {}
            if field == "expert_consistent_with_loss":
                answer = _yes_or_no(value)
            elif field == "expert_pre_existing_parts":
                old = _old_damage(value)
                answer, extra = (old[0], {} if old[1] else {"unconfirmed": True}) if old else (None, {})
            else:
                answer = _typed(field, value)
            if answer is None:
                problems[field] = f'The answer on {"earlier damage" if field.endswith("parts") else "whether the damage fits the loss"} is not clear: "{value[:60]}"'
            else:
                facts.append(_fact(field, answer, page, quote, **extra))
    facts += _unlabelled(kind, pages, {f["field"] for f in facts} | set(problems))
    if kind in BILLS:
        total = next((reading.money(f["value"]) for f in facts if f["field"] == f"{kind}_total"), None)
        if legacy:
            legacy = [(d if d not in ("labour", "labor") else "", a) for d, a in legacy]
        facts += bill_facts(kind, legacy or items, 0.0 if legacy else vat, total, bool(legacy))
    return facts, problems
