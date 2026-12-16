"""NZ Post's international labels from Starshipit, for a label printer: one 174 x 100 mm label in the layout
of NZ Post's CN22 label, with the order's details from Starshipit and, from NZ Post's own label for the
order (an A4 consignment note), its barcode image at its original size, the service marks it prints (e.g.
EMS), the PDDP mark, the customs form and category and the account number."""

import base64
import hashlib
import html
import io
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import frappe
import pdfplumber
from frappe.utils import get_system_timezone
from PIL import Image
from pypdf import PdfReader
from weasyprint import HTML

MAX_LINES = 4  # rows in the customs table, as on NZ Post's own label
PT_MM = 25.4 / 72
FIRST_COPY = 415  # NZ Post prints two copies on A4; the first ends above this (points from the top)
# NZ Post's own product lock-ups on its labels (replaced by the NZ Post logo); other header images are
# service marks (EMS, Express) and are kept
NZPOST_LOCKUPS = {"0be13077358c62e7"}
# NZ Post logo artwork inside its supplied file, and the width of its "N" (the clear space)
LOGO_VIEWBOX = "83 83 573 174"
LOGO_N_RATIO = 61 / 573


def png_uri(image: Image.Image) -> str:
	buf = io.BytesIO()
	image.save(buf, format="PNG")
	return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def black(image: Image.Image) -> Image.Image:
	"""A colour mark in one colour for a thermal printer: ink black, the rest clear."""
	grey = image.convert("L")
	alpha = grey.point(lambda v: 255 if v < 235 else 0)
	solid = Image.new("RGBA", image.size, (0, 0, 0, 255))
	solid.putalpha(alpha)
	return solid.crop(alpha.getbbox() or (0, 0, *image.size))


def from_nzpost_label(content: bytes) -> dict | None:
	"""The barcode, service marks, PDDP mark, customs form and category and account number on NZ Post's
	A4 consignment note; None for a label in another layout."""
	images = {i.name.rsplit(".", 1)[0]: i for i in PdfReader(io.BytesIO(content)).pages[0].images}
	with pdfplumber.open(io.BytesIO(content)) as pdf:
		page = pdf.pages[0]
		placed = [i for i in page.images if i["top"] < FIRST_COPY]
		words = [w for w in page.extract_words(keep_blank_chars=True) if w["top"] < FIRST_COPY]
	text = " ".join(w["text"] for w in words)
	# the barcode sits in the box at the top right of the note
	bars = [i for i in placed if 50 < i["top"] < 115 and i["x0"] > 300]
	if "Consignment Note" not in text or "CUSTOMS DECLARATION" not in text or not bars:
		return None
	barcode = max(bars, key=lambda i: i["x1"] - i["x0"])
	marks, tick = [], None
	for i in placed:
		image = images[i["name"]].image
		key = hashlib.sha1(image.tobytes()).hexdigest()[:16]
		if i is barcode:
			continue
		if i["top"] < 55 and key not in NZPOST_LOCKUPS:
			mark = black(image)
			marks.append((i["x0"], mark, mark.size[1], mark.size[0]))
		elif 280 < i["top"] < 305:
			tick = i
	labels = sorted((w for w in words if 285 < w["top"] < 300 and w["text"].strip()), key=lambda w: w["x0"])
	categories = [
		(
			w["text"].strip(),
			bool(tick)
			and w is min((x for x in labels if x["x0"] > tick["x0"]), key=lambda x: x["x0"], default=None),
		)
		for w in labels
	]
	bar = images[barcode["name"]].image
	return {
		"barcode": (
			png_uri(bar),
			(barcode["x1"] - barcode["x0"]) * PT_MM,
			(barcode["bottom"] - barcode["top"]) * PT_MM,
		),
		"marks": [(png_uri(img), w, h) for _, img, h, w in sorted(marks, key=lambda m: m[0])],
		"pddp": any(w["text"].strip() == "PDDP" for w in words),
		"categories": categories,
		"form": "CN23" if any("CN23" in w["text"] for w in words) else "CN22",
		"account": next(
			(w["text"].split(":", 1)[1].strip() for w in words if w["text"].startswith("Account:")), ""
		),
	}


def esc(value) -> str:
	return html.escape(str(value or "").strip())


def block(*parts) -> str:
	return "".join(f"<div>{esc(p)}</div>" for p in parts if p and str(p).strip())


def make_label(order: dict, label_pdf: bytes, logo: str | None = None) -> bytes | None:
	"""The 174 x 100 mm label for a Starshipit order from NZ Post's label for it, with the store's logo
	(SVG markup or an image URL); None when NZ Post's label is in a layout this doesn't know."""
	nz = from_nzpost_label(label_pdf)
	items = order.get("items") or []
	if not nz or not items or len(items) > MAX_LINES:
		return None
	to, sender = order["destination"], order["sender_details"]
	packages = order.get("packages") or [{}]
	tracking = packages[0].get("tracking_number") or ""
	currency = order.get("currency") or "NZD"
	stamp = datetime.fromisoformat((packages[0].get("label_created_date") or order["order_date"])[:19])
	date = stamp.replace(tzinfo=UTC).astimezone(ZoneInfo(get_system_timezone())).strftime("%d %b %Y")
	qty = sum(int(i["quantity"]) for i in items)
	net = sum(float(i.get("weight") or 0) * float(i["quantity"]) for i in items)
	value = sum(float(i.get("value") or 0) * float(i["quantity"]) for i in items)
	title = f"Customs Declaration ({nz['form']})"
	sender_lines = [
		sender.get("name"),
		sender.get("company"),
		sender.get("street"),
		" ".join(p for p in (sender.get("suburb"), sender.get("city"), sender.get("post_code")) if p),
		(sender.get("country") or "").upper(),
		sender.get("phone"),
		sender.get("email"),
	]
	to_lines = [
		to.get("name"),
		to.get("company"),
		to.get("building"),
		to.get("street"),
		to.get("suburb"),
		" ".join(p for p in (to.get("city"), to.get("post_code")) if p),
		to.get("state"),
	]
	ticked = next((c for c, t in nz["categories"] if t), "")
	empty = max(0, 4 - len(items))
	rows = (
		"".join(
			f'<tr><td>{esc(i["description"])}</td><td class="c">{int(i["quantity"])}</td>'
			f'<td class="c">{float(i.get("weight") or 0):.2f}</td>'
			f'<td class="c">{float(i.get("value") or 0):.2f}</td>'
			f'<td class="c">{esc(i.get("tariff_code"))}</td><td class="c">{esc(i.get("country_of_origin"))}</td></tr>'
			for i in items
		)
		+ '<tr class="blank"><td></td><td></td><td></td><td></td><td></td><td></td></tr>' * empty
	)
	nzpost = nzpost_logo()
	if logo and "<svg" in logo:
		brand = logo[logo.index("<svg") :]
	else:
		brand = f'<img src="{esc(logo)}">' if logo else ""
	marks = "".join(
		f'<img src="{uri}" style="width:{min(30, 9 * w / h):.2f}mm">' for uri, w, h in nz["marks"]
	)
	bar_uri, bar_w, bar_h = nz["barcode"]
	doc = f"""<!doctype html><html><head><style>
@page {{ size: 174mm 100mm; margin: 0 }}
* {{ box-sizing: border-box; margin: 0; padding: 0 }}
body {{ font-family: Arial, sans-serif; color: #000; background: #fff }}
.label {{ position: relative; width: 174mm; height: 100mm; overflow: hidden }}
.abs {{ position: absolute }}
.title {{ left: 2.9mm; top: 1mm; font-size: 18pt; line-height: 1.1; white-space: nowrap }}
.panel {{ left: 2.9mm; top: 9.8mm; width: 87.6mm; height: 88mm; border: 0.45mm solid #000 }}
.from {{ position: relative; height: 20.7mm; border-bottom: 0.45mm solid #000; display: flex }}
.side {{ border-right: 0.45mm solid #000; display: flex; align-items: center; justify-content: center; font-weight: bold }}
.from .side {{ width: 6.4mm }}
.from .side span {{ transform: rotate(-90deg); font-size: 13pt; white-space: nowrap }}
.from .lines {{ padding: 0.5mm 1.2mm; font-size: 7.5pt; line-height: 1.03; flex: 1 }}
.date {{ position: absolute; right: 1.5mm; top: 1.2mm; font-size: 7.5pt }}
.to {{ height: 41.5mm; border-bottom: 0.45mm solid #000; display: flex }}
.to .side {{ width: 10.3mm; font-size: 16pt }}
.to .lines {{ padding: 0.6mm 1.4mm; font-size: 11.5pt; line-height: 1.15; flex: 1; display: flex; flex-direction: column }}
.country {{ font-size: 17pt; line-height: 1.1; margin-top: 0.3mm }}
.contact {{ margin-top: auto; font-size: 8pt; line-height: 1.2; padding-bottom: 0.8mm }}
.acref {{ height: 5mm; border-bottom: 0.45mm solid #000; display: flex; align-items: center; font-size: 10pt; padding: 0 1.2mm }}
.acref span:first-child {{ width: 44.6mm }}
.cert {{ display: flex; height: 19.6mm; overflow: hidden }}
.cert div {{ padding: 0.6mm 1.2mm; font-size: 7.5pt; line-height: 1.12 }}
.cert div:first-child {{ width: 45.7mm; border-right: 0.45mm solid #000 }}
.cert div:last-child {{ font-size: 8.5pt; flex: 1 }}
.marks {{ left: 93.6mm; top: 2.5mm; width: 79mm; height: 26mm }}
.row {{ position: absolute; left: 3mm; right: 0; display: flex; align-items: center; justify-content: space-between }}
.row1 {{ top: 0.5mm; height: 8.5mm }}
.row2 {{ top: 14.5mm; height: 9mm }}
.row svg, .row img {{ display: block }}
.pddp {{ flex-shrink: 0; width: 8mm; height: 8mm; border-radius: 50%; background: #000; color: #fff;
  font-weight: bold; font-size: 6.5pt; display: flex; align-items: center; justify-content: center }}
.brand svg, .brand img {{ width: 30mm; height: auto; max-height: 9mm; object-fit: contain }}
.barbox {{ left: 93.8mm; top: 30.47mm; width: 78.8mm; height: 22.4mm; border: 0.45mm solid #000; text-align: center; padding-top: 0.6mm }}
.barbox img {{ width: {bar_w:.2f}mm; height: {bar_h:.2f}mm; display: block; margin: 0 auto }}
.track {{ font-weight: bold; font-size: 14pt; line-height: 1; margin-top: 0.6mm }}
.note {{ left: 93.8mm; top: 52.87mm; width: 78.8mm; height: 5mm; border: 0.45mm solid #000; border-top: none;
  display: flex; align-items: center; justify-content: center; font-size: 7.5pt; text-align: center; padding: 0 1mm }}
.cat {{ left: 93.8mm; top: 59.47mm; width: 78.8mm; height: 6.4mm; border: 0.45mm solid #000; padding: 0.8mm 1mm; font-size: 9pt }}
.tick {{ display: inline-block; width: 3mm; height: 3mm; border: 0.3mm solid #000; vertical-align: -0.6mm; margin-right: 1.2mm;
  font-weight: bold; font-size: 8pt; line-height: 2.6mm; text-align: center }}
table {{ position: absolute; left: 93.8mm; top: 67.47mm; width: 78.8mm; height: 29.5mm; border-collapse: collapse; table-layout: fixed; border: 0.45mm solid #000 }}
td, th {{ border: 0.3mm solid #000; font-size: 6pt; line-height: 1.1; padding: 0.2mm 0.5mm; vertical-align: top; font-weight: normal }}
th {{ text-align: center; height: 7.4mm }}
th:first-child {{ text-align: left }}
td.c {{ text-align: center }}
tr td {{ height: 4.5mm; vertical-align: middle }}
tr.blank td {{ height: 4.5mm }}
tr.tot td {{ height: 4.1mm }}
</style></head><body><div class="label">
<div class="abs title">{esc(title)}</div>
<div class="abs panel">
  <div class="from"><div class="side"><span>FROM</span></div><div class="lines">{block(*sender_lines)}</div><div class="date">Date: {esc(date)}</div></div>
  <div class="to"><div class="side">TO</div><div class="lines">{block(*to_lines)}<div class="country">{esc((to.get("country") or "").upper())}</div><div class="contact">{block(to.get("phone"), to.get("email"))}</div></div></div>
  <div class="acref"><span>A/C: {esc(nz["account"])}</span><span>Ref: {esc(order.get("order_number"))}</span></div>
  <div class="cert"><div>I certify that the contents DO NOT contain any DANGEROUS GOODS or PROHIBITED ITEMS and may be opened officially. I agree to NZ Post's terms and conditions of carriage.</div><div>Signature of Sender:</div></div>
</div>
<div class="abs marks">
  <div class="row row1"><div class="nzpost">{nzpost}</div><div class="service">{marks}</div></div>
  <div class="row row2">{'<div class="pddp">PDDP</div>' if nz["pddp"] else "<div></div>"}<div class="brand">{brand}</div></div>
</div>
<div class="abs barbox"><img src="{bar_uri}"><div class="track">{esc(tracking)}</div></div>
<div class="abs note">In case of non-delivery return goods at sender's expense</div>
<div class="abs cat"><span class="tick">{"X" if ticked else ""}</span>{esc(ticked)}</div>
<table>
  <colgroup><col style="width:22mm"><col style="width:6mm"><col style="width:11mm"><col style="width:13.5mm"><col style="width:15.5mm"><col style="width:10.8mm"></colgroup>
  <tr><th>1.<br>Detailed description<br>of contents</th><th>2.<br>Qty</th><th>3.<br>Net Wgt<br>(kg)</th><th>4.<br>Value and<br>Currency</th><th>5.<br>HS Tariff<br>Number</th><th>6.<br>Country<br>of Origin</th></tr>
  {rows}
  <tr class="tot"><td>Totals</td><td class="c">{qty}</td><td class="c">{net:.2f}</td><td class="c">{esc(currency)} {value:.2f}</td><td></td><td></td></tr>
</table>
</div></body></html>"""
	return HTML(string=doc).write_pdf()


def nzpost_logo() -> str:
	"""NZ Post's black horizontal logo (from its logo page) as SVG, cropped to the artwork, 28 mm wide."""
	path = frappe.get_app_path("erpnext_shipping", "public", "images", "nz-post-logo-horizontal-black.svg")
	with open(path) as f:
		svg = f.read().split("?>", 1)[-1]
	svg = svg.replace('viewBox="0 0 739.47 340.279"', f'viewBox="{LOGO_VIEWBOX}"', 1)
	return svg.replace('width="739.47pt" height="340.279pt"', 'width="28mm" height="8.5mm"', 1)


class NZPostInternational:
	"""A label printer layout (see printer_label) for NZ Post's international labels from Starshipit."""

	provider = "Starshipit"
	sizes = ("174 x 100 mm",)

	def applies(self, shipment) -> bool:
		home, abroad = (
			frappe.db.get_value("Address", name, "country") if name else None
			for name in (shipment.pickup_address_name, shipment.delivery_address_name)
		)
		return bool(home and abroad and home != abroad)

	def make(self, shipment, original: bytes, size: str, logo: str | None) -> bytes | None:
		from erpnext_shipping.erpnext_shipping.doctype.starshipit.starshipit import StarshipitUtils

		return make_label(StarshipitUtils().get_order(shipment.shipment_id), original, logo)
