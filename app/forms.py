"""Find the details the checks need in a document, whatever words and layout its sender used. No model is called.

Works on rows of text whose columns are at least two spaces apart (see ocr.rows). When a detail appears twice with
different values it is reported and left out: which one is right is for a person to say.
"""
import re

from . import reading

# field -> labels, best first. Labels are compared after `canon`, so "Reg. No" and "Registration number" are the same.
_REG = ["vehicle reg", "vehicle reg no", "reg", "reg no", "reg mark", "vrm", "vehicle reg mark", "no plate"]
_ADDRESS = ["property address", "insured address", "address of property", "address of insured property", "risk address",
            "site address", "address of loss", "address of incident"]
_TOTAL = ["grand total", "total inc vat", "total including vat", "invoice total", "estimate total", "total payable", "total to pay",
          "total due", "total amount", "total cost", "total", "amount due", "total claimed", "total value"]


def _incident(prefix: str) -> dict:
    events = ["incident", "offence", "accident", "collision", "occurrence", "loss", "fire", "event", "call"]
    return {f"{prefix}_incident_date": [x for e in events for x in (f"{e} date", f"date of {e}", f"date and time of {e}",
                                                                     f"date time of {e}", f"{e} date and time", f"{e} date time")]
            + ["occurred on", "date occurred", "occurred"]}


FIELDS: dict[str, dict[str, list[str]]] = {
    "police_report": {**_incident("police"),
                      "police_incident_time": ["incident time", "time of incident", "time of offence", "time of accident",
                                               "time of collision", "time occurred"],
                      "police_report_number": ["report no", "report ref", "crime ref", "crime ref no", "crime no", "incident no",
                                               "incident ref", "police ref", "police ref no", "urn", "cad no", "ref no", "ref"],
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
    "expert_report": {"expert_pre_existing_parts": ["pre existing damage", "previous damage", "prior damage", "old damage"],
                      "expert_consistent_with_loss": ["consistent with reported loss", "consistent with loss",
                                                      "consistent with incident", "consistent with reported incident"],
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
_MONEY = r"-?\s*(?:£|GBP)?\s*-?\d[\d,]*(?:\.\d{1,2})?"
_AMOUNT = re.compile(rf"^(?:-?\s*(?:£|GBP)\s*-?\d[\d,]*(?:\.\d{{1,2}})?|-?\d[\d,]*\.\d{{2}})$", re.I)  # clearly money: a sign or pence
_NOT_ITEMS = re.compile(r"^(sub ?total|net|total|grand|balance|amount|paid|payment|deposit|less|excess|due|carried|brought)\b")

# The names used for damage in photos, so a bill can be compared with a picture. Nearside is a car's left in the UK.
_SIDE = {"left": "left", "nearside": "left", "n s": "left", "ns": "left", "lh": "left", "passenger side": "left",
         "right": "right", "offside": "right", "o s": "right", "os": "right", "rh": "right", "driver side": "right", "drivers side": "right"}
_PARTS = [(r"front bumper", "front_bumper"), (r"rear bumper|back bumper", "rear_bumper"), (r"bonnet|hood", "bonnet"),
          (r"tailgate|boot ?lid|boot door", "tailgate"), (r"windscreen|windshield", "windscreen"),
          (r"rear (window|screen)|back window", "rear_window"), (r"wings?|fenders?", "wing"), (r"wheels?|alloys?", "wheel"),
          (r"doors?", "door"), (r"roof", "roof"), (r"ceilings?", "ceiling"), (r"walls?|plaster(ing|work)?", "wall"),
          (r"floor(ing|s|boards?)?|carpets?", "floor"), (r"windows?", "window"), (r"stairs?|staircase", "stairs"),
          (r"chimney", "chimney"), (r"kitchen (units?|cabinets?|cupboards?)", "kitchen_units"),
          (r"electrics|electrical|rewir(e|ing)|wiring", "electrics"), (r"furniture|sofas?", "furniture")]


def canon(label: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", label.lower()).split()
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


def _pairs(row: str) -> list[tuple[str, str, str]]:
    """(label, value, words it was read from) for each label in a row, with or without a colon."""
    out, cells = [], re.split(r"\s{2,}", row.strip())
    for i, cell in enumerate(cells):
        after = cells[i + 1] if i + 1 < len(cells) else ""
        m = re.match(r"^([A-Za-z][A-Za-z0-9 /.()'&\-]{0,45}?)\s*[:#]\s*(.*)$", cell)
        if m and m.group(2):
            out.append((canon(m.group(1)), m.group(2).strip(), cell))
        elif m and after:
            out.append((canon(m.group(1)), after, f"{cell} {after}"))
        elif not m and after and ":" not in after:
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


def _typed(field: str, value: str):
    if field == "expert_consistent_with_loss":
        return value.lower().startswith("y")
    if field == "expert_pre_existing_parts":
        names = [p.strip() for p in re.split(r",|;| and ", value) if p.strip()]
        return sorted({(p if re.fullmatch(r"[a-z]+(_[a-z]+)+|[a-z]+", p) else part_name(p) or p) for p in names
                       if canon(p) not in ("none", "no", "nil", "n a", "none seen", "none found")})
    if field.endswith("vehicle_registration"):
        return value.upper()
    return value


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
    fields = FIELDS.get(kind, {})
    rank = {label: (field, n) for field, labels in reversed(fields.items()) for n, label in enumerate(labels)}
    found: dict[str, list[tuple]] = {}
    facts, problems, items, legacy, vat = [], {}, [], [], 0.0
    plates = {p.group(0).replace(" ", "") for lines in pages for row in lines for p in _PLATE.finditer(row.upper())}
    for page, lines in enumerate(pages, 1):
        for row in lines:
            pairs = _pairs(row)
            for label, value, quote in pairs:
                if kind == "policy" and label in _PERIOD:
                    ends = reading.dates_in(value)
                    if len(ends) == 2:
                        found.setdefault("policy_start", []).append((-1, ends[0], page, quote))
                        found.setdefault("policy_end", []).append((-1, ends[1], page, quote))
                elif label in rank:
                    field, n = rank[label]
                    if field in reading.MONEY and reading.money(value) is None and not re.search(r"\d", value):
                        continue  # a column heading, not an amount
                    if field in reading.DATES and not re.search(r"\d", value):
                        continue
                    found.setdefault(field, []).append((n, value, page, quote))
            if kind in BILLS:
                m = re.match(r"^\s*line\s*:\s*(.+?)\s*\|\s*(.+?)\s*$", row, re.I)
                cells = re.split(r"\s{2,}", row.strip())
                if m and reading.money(m.group(2)) is not None:
                    legacy.append((m.group(1), reading.money(m.group(2))))
                elif len(cells) == 1 and (t := re.match(r"^(.*[A-Za-z)].*?)\s+(-?(?:£|GBP ?)?-?[\d,]+\.\d{2})$", cells[0], re.I)):
                    cells = [t.group(1), t.group(2)]
                if not m and len(cells) > 1 and _AMOUNT.match(cells[-1]) and re.search(r"[A-Za-z]", cells[0]):
                    name, amount = canon(cells[0]), reading.money(cells[-1])
                    if re.match(r"^(vat|v a t|tax)\b", name):
                        vat += amount
                    elif not _NOT_ITEMS.match(name) and name not in rank and ":" not in cells[0]:
                        items.append((cells[0], amount))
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
            facts.append(_fact(field, _typed(field, value), page, quote))
    if kind in BILLS:
        total = next((reading.money(f["value"]) for f in facts if f["field"] == f"{kind}_total"), None)
        if legacy:
            legacy = [(d if d not in ("labour", "labor") else "", a) for d, a in legacy]
        facts += bill_facts(kind, legacy or items, 0.0 if legacy else vat, total, bool(legacy))
    return facts, problems
