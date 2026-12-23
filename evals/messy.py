"""Documents in the layouts real senders use, with the right answers written down, and the ways they get damaged on the way.

Everything is invented. PRACTICE documents may be used to improve the reader. HELD_OUT ones may only be scored: once a fix
is made because of a held-out document, it is no longer a fair test and must move to PRACTICE.
"""
import io

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageFilter

CSS = """body{font-family:sans-serif;font-size:10px} table{width:100%;border-collapse:collapse} td,th{padding:3px 5px;text-align:left}
.b td,.b th{border:1px solid #444} .r{text-align:right} h1{font-size:19px;margin:2px} h2{font-size:13px;margin:6px 0 2px}
.s{font-size:7px;color:#555} .serif{font-family:serif} .mono{font-family:monospace}"""


def rows(*lines, cls="") -> str:
    """Table rows. The last cell of each is on the right, as amounts are."""
    return "".join("<tr>" + "".join(f'<td class="{"r" if n and n == len(line) - 1 else ""}">{c}</td>' for n, c in enumerate(line)) + "</tr>" for line in lines)


# name -> (kind, pages of HTML, right answers). None means the document does not say, so no value may be given.
PRACTICE = {
    "sole trader invoice": ("invoice", ["""<h1 style="text-align:center">Dave's Body &amp; Paint</h1><p style="text-align:center">Unit 4 Station Yard, Leeds LS9 8AA. Tel 0113 496 0182</p>
        <table><tr><td>Bill to: Mrs P Shah<br>14 Elm Grove, Leeds</td><td class="r">Invoice #: 10482<br>Date: 12 March 2026</td></tr></table>
        <p>Vehicle: Ford Focus 1.0 Zetec, reg AB12 CDE, 48,210 miles</p><table class="b"><tr><th>Qty</th><th>Description</th><th>Unit</th><th>Total</th></tr>"""
        + rows(("1", "Rear bumper, supply and fit", "412.50", "412.50"), ("2", "Bumper brackets", "18.00", "36.00"), ("1", "Tailgate repair and refinish", "365.00", "365.00"),
               ("6", "Labour hours", "45.00", "270.00")) + "</table><table>" + rows(("", "Net", "£1,083.50"), ("", "VAT 20%", "£216.70"), ("", "TOTAL DUE", "£1,300.20"))
        + """</table><p>Payment within 14 days. Sort code 00-00-00 Account 00000000</p><p class="s">Goods remain our property until paid for in full. E&amp;OE.</p>"""],
        {"invoice_total": 1300.20, "invoice_line_sum": 1300.20, "invoice_date": "2026-03-12", "invoice_number": "10482", "invoice_parts": ["rear_bumper", "tailgate"], "vehicle_registration": "AB12CDE"}),
    "body shop invoice in sections": ("invoice", ["""<h1>NORTHGATE ACCIDENT REPAIR CENTRE</h1><table class="b"><tr><td>Invoice Number<br><b>NG/26/0931</b></td><td>Invoice Date<br><b>16/03/2026</b></td><td>Registration<br><b>AB12 CDE</b></td><td>Make/Model<br><b>FORD FOCUS</b></td></tr></table>
        <h2>PARTS</h2><table>""" + rows(("RR BUMPER COVER", "1", "286.40"), ("N/S TAIL LAMP", "1", "142.10"), ("TAILGATE BADGE", "1", "21.50"), ("Parts sub-total", "", "450.00")) + "</table><h2>LABOUR</h2><table>"
        + rows(("Panel 5.5 hrs @ £48.00", "", "264.00"), ("Labour sub-total", "", "264.00")) + "</table><h2>PAINT &amp; MATERIALS</h2><table>" + rows(("Paint materials", "", "186.00"), ("Paint sub-total", "", "186.00"))
        + "</table><h2>SUMMARY</h2><table>" + rows(("Total excluding VAT", "", "900.00"), ("VAT @ 20.00%", "", "180.00"), ("Total including VAT", "", "1,080.00")) + "</table>"],
        {"invoice_total": 1080, "invoice_line_sum": 1080, "invoice_date": "2026-03-16", "invoice_number": "NG/26/0931", "invoice_parts": ["rear_bumper", "rear_light_left", "tailgate"], "vehicle_registration": "AB12CDE"}),
    "estimate from repair software": ("estimate", ["""<p class="s">Printed 06/03/2026 09:14 Page 1 of 1</p><h1>REPAIR ESTIMATE</h1><table><tr><td>Estimate ref: E-55210</td><td>Estimate date: 05-Mar-2026</td></tr><tr><td>VRM: AB12CDE</td><td>VIN: WF0XXXGCDX0000000</td></tr></table>
        <table class="b"><tr><th>Op</th><th>Description</th><th>Part no.</th><th>Hrs</th><th>Amount</th></tr>""" + rows(("RPL", "Rear bumper", "1762345", "1.2", "388.20"), ("RPL", "Bonnet", "1801122", "2.0", "455.00"),
        ("REF", "Refinish", "", "3.5", "210.00"), ("LAB", "Labour", "", "6.7", "301.50")) + "</table><table>" + rows(("Total excl. VAT", "1,354.70"), ("VAT (20%)", "270.94"), ("Total incl. VAT", "1,625.64")) + "</table>"],
        {"estimate_total": 1625.64, "estimate_line_sum": 1625.64, "estimate_date": "2026-03-05", "estimate_number": "E-55210", "estimate_parts": ["bonnet", "rear_bumper"], "vehicle_registration": "AB12CDE"}),
    "till receipt that does not add up": ("invoice", ["""<div class="mono" style="width:260px"><p>QUICKFIT TYRES &amp; GLASS<br>22 HIGH ST<br>RECEIPT/INVOICE NO 77120<br>07/03/26 14:22</p><table>"""
        + rows(("REAR SCREEN", "184.99"), ("SEAL KIT", "15.00"), ("FITTING", "40.00")) + "</table><table>" + rows(("TOTAL", "£259.99"), ("CARD", "£259.99")) + "</table><p>VAT INCLUDED<br>THANK YOU</p></div>"],
        {"invoice_total": 259.99, "invoice_line_sum": 239.99, "invoice_date": "2026-03-07", "invoice_number": "77120", "invoice_parts": ["rear_window"]}),
    "police letter": ("police_report", ["""<div class="serif"><h1>Westshire Police</h1><p>Our ref: WP/4412/26<br>Date: 19 March 2026</p><p>Dear Sir or Madam</p><p><b>Road traffic collision, 3 March 2026, Mill Road</b></p>
        <p>Thank you for your letter of 11 March 2026. I can confirm that officers attended a collision at the junction of Mill Road and Station Street at approximately 6.40pm on Tuesday 3 March 2026.</p>
        <p>The vehicles involved were a blue Ford Focus, AB12 CDE, and a white Transit van, KL66 XYZ. No injuries were reported.</p><p>Yours faithfully</p><p>J Marsh, Records Officer</p></div>"""],
        {"police_incident_date": "2026-03-03", "police_incident_time": "18:40", "police_report_number": "WP/4412/26", "vehicles_mentioned": ["AB12CDE", "KL66XYZ"]}),
    "police form with boxes": ("police_report", ["""<h1>COLLISION REPORT FORM</h1><table class="b"><tr><td>Collision reference</td><td>26-118820</td><td>Reporting officer</td><td>PC 2214 Khan</td></tr>
        <tr><td>Date and time of collision</td><td>03/03/2026 1840 hrs</td><td>Date reported</td><td>04/03/2026</td></tr><tr><td>Location</td><td>Mill Rd j/w Station St</td><td>Weather</td><td>Raining</td></tr></table>
        <h2>Vehicle 1</h2><table class="b"><tr><td>Registration</td><td>AB12 CDE</td><td>Make</td><td>Ford</td></tr></table>"""],
        {"police_incident_date": "2026-03-03", "police_incident_time": "18:40", "police_report_number": "26-118820", "vehicle_registration": "AB12CDE"}),
    "policy schedule": ("policy", ["""<h1>Your Motor Insurance Schedule</h1><p>This schedule replaces any earlier version. Issued on 28 May 2025.</p><table class="b">""" + rows(("Policy Number", "POL-778812"), ("Policyholder", "Mrs P Shah"),
        ("Period of Insurance", "From 00:01 on 01/06/2025 to 23:59 on 31/05/2026"), ("Vehicle registration", "AB12 CDE"), ("Level of cover", "Comprehensive"), ("Total excess", "£350")) + "</table>"],
        {"policy_policy_number": "POL-778812", "policy_start": "2025-06-01", "policy_end": "2026-05-31", "policy_vehicle_registration": "AB12CDE", "policy_excess": "350"}),
    "engineer report": ("expert_report", ["""<h1>Engineer's Inspection Report</h1><table class="b"><tr><td>Instruction received</td><td>06/03/2026</td><td>Date of inspection</td><td>10/03/2026</td></tr><tr><td>Reg. No.</td><td>AB12 CDE</td><td>Inspected at</td><td>Northgate ARC</td></tr></table>
        <p><b>Pre-accident damage:</b> Front bumper scuffed, N/S front wing dented</p><p><b>Is the damage consistent with the reported accident?</b> Yes</p><p><b>Recommendation:</b> Repair rear damage only</p>"""],
        {"expert_inspection_date": "2026-03-10", "vehicle_registration": "AB12CDE", "expert_pre_existing_parts": ["front_bumper", "wing"], "expert_consistent_with_loss": True}),
}
HELD_OUT = {
    "invoice with a discount and part payment": ("invoice", ["""<table><tr><td><h1>Apex Coachworks Ltd</h1>VAT Reg 000 0000 00</td><td class="r"><h2>TAX INVOICE</h2>No. AC-3317<br>Tax point 18 Mar 2026</td></tr></table><p>Customer vehicle AB12 CDE</p>
        <table class="b"><tr><th>Work carried out</th><th>£</th></tr>""" + rows(("Remove and replace rear bumper", "540.00"), ("Repair boot lid and paint", "620.00"), ("Four wheel alignment check", "65.00"), ("Goodwill discount", "-125.00"))
        + "</table><table>" + rows(("Subtotal", "1,100.00"), ("VAT at 20%", "220.00"), ("Invoice total", "1,320.00"), ("Less deposit paid", "-200.00"), ("Balance due", "1,120.00")) + "</table>"],
        {"invoice_total": 1320, "invoice_line_sum": 1320, "invoice_date": "2026-03-18", "invoice_number": "AC-3317", "vehicle_registration": "AB12CDE"}),
    "small estimate in whole pounds": ("estimate", ["""<div class="serif"><h1>T. Rees Mobile Dent Repair</h1><p>Quotation for Mr A Bell, 6th March 2026</p><p>Quote no 218. Car: AB12 CDE</p><table>""" + rows(("Repair dent in tailgate", "£180"), ("Respray rear bumper", "£240"), ("Travel", "£30"))
        + "</table><p><b>Total £450</b></p><p>Not VAT registered. Quote valid for 30 days.</p></div>"],
        {"estimate_total": 450, "estimate_line_sum": 450, "estimate_date": "2026-03-06", "estimate_number": "218", "estimate_parts": ["rear_bumper", "tailgate"], "vehicle_registration": "AB12CDE"}),
    "two page invoice carried forward": ("invoice", ["""<h1>City Vehicle Repairs</h1><p>Invoice: CVR-20877 &nbsp;&nbsp;&nbsp; Issued: 20.03.2026 &nbsp;&nbsp;&nbsp; Reg: AB12 CDE</p><table class="b"><tr><th>Description</th><th>Net</th></tr>"""
        + rows(("Rear bumper assembly", "610.00"), ("Rear crash bar", "240.00"), ("O/S rear lamp", "155.00"), ("Carried forward", "1,005.00")) + "</table><p>Page 1 of 2</p>",
        """<p>Invoice: CVR-20877, page 2 of 2</p><table class="b"><tr><th>Description</th><th>Net</th></tr>""" + rows(("Brought forward", "1,005.00"), ("Labour 9 hrs", "405.00"), ("Paint and sundries", "190.00")) + "</table><table>"
        + rows(("Net total", "1,600.00"), ("VAT", "320.00"), ("Gross total", "1,920.00")) + "</table>"],
        {"invoice_total": 1920, "invoice_line_sum": 1920, "invoice_date": "2026-03-20", "invoice_number": "CVR-20877", "invoice_parts": ["rear_bumper", "rear_light_right"], "vehicle_registration": "AB12CDE"}),
    "invoice with a wrong sum": ("invoice", ["""<h1>Harbour Garage</h1><table><tr><td>INVOICE NO: 5541</td><td class="r">DATE: 11/03/2026</td></tr><tr><td>REG NO: AB12 CDE</td><td class="r">MILEAGE: 48,211</td></tr></table><table class="b">"""
        + rows(("Tailgate", "480.00"), ("Rear bumper", "395.00"), ("Labour", "320.00"), ("Sub total", "1,195.00"), ("VAT", "239.00"), ("Total to pay", "1,534.00")) + "</table>"],
        {"invoice_total": 1534, "invoice_line_sum": 1434, "invoice_date": "2026-03-11", "invoice_number": "5541", "invoice_parts": ["rear_bumper", "tailgate"], "vehicle_registration": "AB12CDE"}),
    "police web printout": ("police_report", ["""<h1>Incident summary</h1><p class="s">https://reports.example.police/incident/88120 printed 22/03/2026</p><table>""" + rows(("Incident number", "WS-2026-88120"), ("Type", "Road traffic collision, damage only"),
        ("When", "Tue 3 Mar 2026, 6:40 pm"), ("Where", "Mill Rd, Station St"), ("Reported on", "3 Mar 2026, 7:05 pm")) + "</table><p>Vehicle A: Ford Focus AB12 CDE. Vehicle B: white van, registration not taken.</p>"],
        {"police_incident_date": "2026-03-03", "police_incident_time": "18:40", "police_report_number": "WS-2026-88120", "vehicle_registration": "AB12CDE"}),
    "certificate of motor insurance": ("policy", ["""<div class="serif"><h1>Certificate of Motor Insurance</h1><table>""" + rows(("1. Certificate number", "POL-778812"), ("2. Registration mark of vehicle", "AB12 CDE"), ("3. Name of policyholder", "Mrs P Shah"),
        ("4. Effective date of the commencement of insurance", "1 June 2025 00:01"), ("5. Date of expiry of insurance", "31 May 2026 23:59")) + "</table><p>Persons entitled to drive: the policyholder.</p></div>"],
        {"policy_policy_number": "POL-778812", "policy_start": "2025-06-01", "policy_end": "2026-05-31", "policy_vehicle_registration": "AB12CDE"}),
    "assessor letter": ("expert_report", ["""<div class="serif"><h1>K. Lund, Motor Engineer</h1><p>14 March 2026</p><p>Your ref CLM-1. Vehicle AB12 CDE</p><p>I inspected the above vehicle on 12 March 2026 at the repairer's premises.</p>
        <p>The damage to the rear is consistent with the accident described. The scuffs to the front bumper are old and were present before the accident.</p><p>I recommend that rear repairs only are authorised.</p></div>"""],
        {"expert_inspection_date": "2026-03-12", "vehicle_registration": "AB12CDE", "expert_pre_existing_parts": ["front_bumper"], "expert_consistent_with_loss": True}),
    "fire service report": ("fire_report", ["""<h1>Fire &amp; Rescue Service</h1><h2>Incident report for insurers</h2><table class="b"><tr><td>Incident No.</td><td>FRS-009912</td><td>Time of call</td><td>02:14</td></tr><tr><td>Date of call</td><td>14 February 2026</td><td>Date of report</td><td>02 March 2026</td></tr>
        <tr><td>Address</td><td>8 Quay Street, Hull</td><td>Rooms affected</td><td>Kitchen, hallway</td></tr></table><p>Supposed cause: Electrical fault in tumble dryer</p>"""],
        {"fire_incident_date": "2026-02-14", "fire_report_number": "FRS-009912", "fire_cause": "Electrical fault in tumble dryer"}),
}


def draw(pages: list[str]) -> bytes:
    """The document as its sender's computer made it: a PDF with real text."""
    with pymupdf.open() as doc:
        for page in pages:
            left, _ = doc.new_page().insert_htmlbox(pymupdf.Rect(45, 45, 550, 800), page, css=CSS)
            assert left >= 0, "the page is too full"
        return doc.tobytes()


def _noise(px: np.ndarray, amount: float, seed: int) -> np.ndarray:
    return (px + np.random.default_rng(seed).normal(0, amount, (*px.shape[:2], 1))).clip(0, 255).astype("uint8")


def _jpeg(im: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    im.save(out, "JPEG", quality=quality)
    return out.getvalue()


def scan(im: Image.Image) -> bytes:
    """An office scanner: grey, slightly tilted, a little dirt."""
    im = im.convert("L").convert("RGB").rotate(0.8, expand=True, fillcolor="white", resample=Image.Resampling.BICUBIC)
    return _jpeg(Image.fromarray(_noise(np.asarray(im), 6, 1)), 70)


def photo(im: Image.Image) -> bytes:
    """A phone photo of the page on a desk: at an angle, a shadow across it, slightly out of focus."""
    page = np.asarray(im)
    h, w = page.shape[:2]
    W, H = int(w * 1.16), int(h * 1.12)
    to = np.float32([[W * .10, H * .06], [W * .91, H * .035], [W * .955, H * .95], [W * .045, H * .965]])
    warp = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), to)
    out = cv2.warpPerspective(page, warp, (W, H), borderMode=cv2.BORDER_CONSTANT, borderValue=(96, 74, 58)).astype(float)
    light = np.linspace(1.0, .62, W)[None, :, None] * np.linspace(1.0, .88, H)[:, None, None]
    out = Image.fromarray((out * light).clip(0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(.9))
    return _jpeg(Image.fromarray(_noise(np.asarray(out), 7, 2)), 60)


def fax(im: Image.Image) -> bytes:
    """A fax, or a photocopy of one: black and white only, coarse, with specks."""
    small = im.convert("L").rotate(-1.1, expand=True, fillcolor=255, resample=Image.Resampling.BICUBIC)
    small = small.resize((int(small.width * .55), int(small.height * .55)), Image.Resampling.LANCZOS)  # about 110 dots an inch
    px = np.where(np.asarray(small) > 165, 255, 0).astype("uint8")
    dirt = np.random.default_rng(3).random(px.shape)
    px[dirt < .0015], px[dirt > .9985] = 0, 255
    return _jpeg(Image.fromarray(px).convert("RGB"), 80)


def chat(im: Image.Image) -> bytes:
    """A picture sent through a chat app: shrunk and heavily compressed."""
    small = im.copy()
    small.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
    return _jpeg(small, 28)


DAMAGE = {"original PDF": None, "office scan": scan, "phone photo": photo, "fax": fax, "chat app picture": chat}


def make(pages: list[str], how: str) -> bytes:
    """The document as it arrives, always as a PDF so that two pages stay one file."""
    data = draw(pages)
    if not DAMAGE[how]:
        return data
    with pymupdf.open("pdf", data) as doc, pymupdf.open() as out:
        for page in doc:
            pic = DAMAGE[how](Image.open(io.BytesIO(page.get_pixmap(dpi=200).tobytes("png"))).convert("RGB"))
            size = Image.open(io.BytesIO(pic)).size
            sheet = out.new_page(width=595, height=595 * size[1] / size[0])
            sheet.insert_image(sheet.rect, stream=pic)
        return out.tobytes()
