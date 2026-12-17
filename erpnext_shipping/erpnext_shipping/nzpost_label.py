"""NZ Post's international labels from Starshipit, for a label printer: one 174 x 100 mm label per parcel in
the layout of NZ Post's CN22 label, for every international service (Economy, Courier, Express).

The details come from the Starshipit order: addresses, contents, values, weights, HS codes, references and
the tracking number, from which the barcode is drawn (UPU S10 numbers in Code 128, as NZ Post draws them).
From NZ Post's own label for the order, in whatever layout NZ Post used, come only what the order doesn't
have: the marks NZ Post prints for the service (e.g. EMS, Post Express), the permit block, the PDDP mark,
the delivery confirmation, the customs form (CN22 or CN23), the category NZ Post ticked and the account."""

import base64
import hashlib
import html
import io
import re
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
S10 = re.compile(r"^[A-Z]{2}\d{9}[A-Z]{2}$")
# NZ Post's own product lock-ups on its labels: the label has the NZ Post logo instead
NZPOST_LOCKUPS = {"0be13077358c62e7"}
# NZ Post logo artwork inside its supplied file, and the width of its "N" (the clear space)
LOGO_VIEWBOX = "83 83 573 174"
LOGO_N_RATIO = 61 / 573
# NZ Post's barcodes: 0.4157 mm per module (5 dots at 305 dpi), 15 mm tall, quiet zones of 10 modules
MODULE_MM = 0.4157
BAR_HEIGHT_MM = 15.0

# Code 128 bar and space widths for values 0-105, and the stop pattern
PATTERNS = [
	"212222",
	"222122",
	"222221",
	"121223",
	"121322",
	"131222",
	"122213",
	"122312",
	"132212",
	"221213",
	"221312",
	"231212",
	"112232",
	"122132",
	"122231",
	"113222",
	"123122",
	"123221",
	"223211",
	"221132",
	"221231",
	"213212",
	"223112",
	"312131",
	"311222",
	"321122",
	"321221",
	"312212",
	"322112",
	"322211",
	"212123",
	"212321",
	"232121",
	"111323",
	"131123",
	"131321",
	"112313",
	"132113",
	"132311",
	"211313",
	"231113",
	"231311",
	"112133",
	"112331",
	"132131",
	"113123",
	"113321",
	"133121",
	"313121",
	"211331",
	"231131",
	"213113",
	"213311",
	"213131",
	"311123",
	"311321",
	"331121",
	"312113",
	"312311",
	"332111",
	"314111",
	"221411",
	"431111",
	"111224",
	"111422",
	"121124",
	"121421",
	"141122",
	"141221",
	"112214",
	"112412",
	"122114",
	"122411",
	"142112",
	"142211",
	"241211",
	"221114",
	"413111",
	"241112",
	"134111",
	"111242",
	"121142",
	"121241",
	"114212",
	"124112",
	"124211",
	"411212",
	"421112",
	"421211",
	"212141",
	"214121",
	"412121",
	"111143",
	"111341",
	"131141",
	"114113",
	"114311",
	"411113",
	"411311",
	"113141",
	"114131",
	"311141",
	"411131",
	"211412",
	"211214",
	"211232",
]
STOP = "2331112"
START_B, START_C, CODE_B, CODE_C = 104, 105, 100, 99


def code128_values(data: str) -> list[int]:
	"""Code set B, with runs of four or more digits in set C (an odd run starts in B), and the check value."""
	values, i, current = [], 0, None
	while i < len(data):
		run = len(data[i:]) - len(data[i:].lstrip("0123456789"))
		if run >= 4:
			if run % 2:
				if current != "B":
					values.append(START_B if current is None else CODE_B)
					current = "B"
				values.append(ord(data[i]) - 32)
				i += 1
				run -= 1
			values.append(START_C if current is None else CODE_C)
			current = "C"
			values.extend(int(data[j : j + 2]) for j in range(i, i + run, 2))
			i += run
		else:
			if current != "B":
				values.append(START_B if current is None else CODE_B)
				current = "B"
			values.append(ord(data[i]) - 32)
			i += 1
	return [*values, (values[0] + sum(pos * value for pos, value in enumerate(values[1:], 1))) % 103]


def barcode_svg(data: str, quiet: int = 10) -> tuple[str, float]:
	"""The Code 128 barcode as SVG, and its width in mm (quiet zones included)."""
	widths = "".join(PATTERNS[v] for v in code128_values(data)) + STOP
	x, rects = quiet, []
	for k, w in enumerate(map(int, widths)):
		if k % 2 == 0:
			rects.append(f'<rect x="{x}" y="0" width="{w}" height="1"/>')
		x += w
	width = (x + quiet) * MODULE_MM
	svg = (
		f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.3f}mm" height="{BAR_HEIGHT_MM}mm" '
		f'viewBox="0 0 {x + quiet} 1" preserveAspectRatio="none" shape-rendering="crispEdges">{"".join(rects)}</svg>'
	)
	return svg, width


def png_uri(image: Image.Image) -> str:
	buf = io.BytesIO()
	image.save(buf, format="PNG")
	return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def black(image: Image.Image) -> Image.Image:
	"""A mark in one colour for a thermal printer: ink black, the rest clear, trimmed to the ink."""
	rgba = image.convert("RGBA")
	grey = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("L")
	alpha = grey.point(lambda v: 255 if v < 235 else 0)
	solid = Image.new("RGBA", image.size, (0, 0, 0, 255))
	solid.putalpha(alpha)
	return solid.crop(alpha.getbbox() or (0, 0, *image.size))


def is_barcode(image: Image.Image) -> bool:
	"""A linear barcode: only black and white, and much wider than tall."""
	colours = image.convert("L").getcolors(3)
	black_and_white = colours is not None and all(value in (0, 255) for _, value in colours)
	return image.size[0] > 3 * image.size[1] and black_and_white


def overlaps(a: dict, top: float, bottom: float) -> bool:
	return a["top"] < bottom and a["bottom"] > top


def nzpost_details(content: bytes) -> dict | None:
	"""What NZ Post's label for the order shows that the order doesn't, from any of NZ Post's layouts;
	None for a PDF that isn't an NZ Post international label."""
	reader = PdfReader(io.BytesIO(content))
	images = {i.name.rsplit(".", 1)[0]: i.image for i in reader.pages[0].images}
	with pdfplumber.open(io.BytesIO(content)) as pdf:
		page = pdf.pages[0]
		placed = page.images
		words = page.extract_words(keep_blank_chars=True)
	text = " ".join(w["text"] for w in words)
	barcodes = [i for i in placed if is_barcode(images[i["name"]])]
	if not barcodes or not re.search(r"CN2[23]", text):
		return None
	barcode = min(barcodes, key=lambda i: i["top"])

	def word(pattern):
		return next((w for w in words if re.search(pattern, w["text"])), None)

	permit, delivery = word(r"Permit No"), word(r"DELIVERY CONFIRMATION")
	# the permit's own image: the nearest one to the right of "Permit No." on its lines
	beside = [
		i
		for i in placed
		if permit
		and not is_barcode(images[i["name"]])
		and i["x0"] > permit["x0"]
		and overlaps(i, permit["top"] - 14, permit["bottom"] + 8)
	]
	permit_at = min(beside, key=lambda i: i["x0"], default=None)
	seen, marks, icons, tick, permit_image = set(), [], [], None, None
	for i in sorted(placed, key=lambda i: (i["top"], i["x0"])):
		image = images[i["name"]]
		key = hashlib.sha1(image.tobytes()).hexdigest()[:16]
		if is_barcode(image) or key in seen:
			continue
		seen.add(key)
		width, height = (i["x1"] - i["x0"]) * PT_MM, (i["bottom"] - i["top"]) * PT_MM
		if width < 4 and height < 4:
			tick = tick or i
		elif delivery and overlaps(i, delivery["top"] - 6, delivery["bottom"] + 6):
			icons.append(png_uri(black(image)))
		elif i is permit_at:
			permit_image = png_uri(black(image))
		elif i["bottom"] <= barcode["top"] + 1 and key not in NZPOST_LOCKUPS:
			mark = black(image)
			marks.append((png_uri(mark), mark.size[0] / mark.size[1]))
	category = None
	if tick:
		right = [
			w for w in words if overlaps(w, tick["top"] - 2, tick["bottom"] + 2) and w["x0"] >= tick["x1"] - 1
		]
		if right:
			category = min(right, key=lambda w: w["x0"])["text"].strip(" \xa0")
	account = re.search(r"(?:A/C|Account):\s*(\S+)", text)
	permit_no = re.search(r"Permit No\.?\s*(\d+)", text)
	return {
		"form": "CN23" if "CN23" in text else "CN22",
		"pddp": "PDDP" in text,
		"marks": marks,
		"permit": permit_no.group(1) if permit_no else None,
		"permit_image": permit_image,
		"delivery_icons": icons if delivery else None,
		"category": category,
		"account": account.group(1) if account else "",
	}


def esc(value) -> str:
	return html.escape(str(value or "").strip())


def block(*parts) -> str:
	return "".join(f"<div>{esc(p)}</div>" for p in parts if p and str(p).strip())


def make_label(order: dict, label_pdf: bytes, logo: str | None = None) -> bytes | None:
	"""The 174 x 100 mm labels (one per parcel) for a Starshipit order going abroad with NZ Post, from NZ
	Post's label for it, with the store's logo (SVG markup or an image URL); None when the order or NZ Post's
	label isn't an NZ Post international one this knows."""
	nz = nzpost_details(label_pdf)
	items = order.get("items") or []
	packages = [p for p in order.get("packages") or [] if S10.match(p.get("tracking_number") or "")]
	if not nz or not items or not packages or len(items) > MAX_LINES:
		return None
	pages = "".join(page(order, nz, package, logo) for package in packages)
	return HTML(
		string=f"<!doctype html><html><head><style>{STYLE}</style></head><body>{pages}</body></html>"
	).write_pdf()


def page(order: dict, nz: dict, package: dict, logo: str | None) -> str:
	to, sender = order["destination"], order["sender_details"]
	items = order["items"]
	currency = order.get("currency") or "NZD"
	stamp = datetime.fromisoformat((package.get("label_created_date") or order["order_date"])[:19])
	date = stamp.replace(tzinfo=UTC).astimezone(ZoneInfo(get_system_timezone())).strftime("%d %b %Y")
	qty = sum(int(i["quantity"]) for i in items)
	net = sum(float(i.get("weight") or 0) * float(i["quantity"]) for i in items)
	value = sum(float(i.get("value") or 0) * float(i["quantity"]) for i in items)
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
	rows = "".join(
		f'<tr><td>{esc(i["description"])}</td><td class="c">{int(i["quantity"])}</td>'
		f'<td class="c">{float(i.get("weight") or 0):.2f}</td><td class="c">{float(i.get("value") or 0):.2f}</td>'
		f'<td class="c">{esc(i.get("tariff_code"))}</td><td class="c">{esc(i.get("country_of_origin"))}</td></tr>'
		for i in items
	)
	rows += '<tr class="blank"><td></td><td></td><td></td><td></td><td></td><td></td></tr>' * (
		MAX_LINES - len(items)
	)
	if logo and "<svg" in logo:
		brand = logo[logo.index("<svg") :]
	else:
		brand = f'<img src="{esc(logo)}">' if logo else ""
	wide = [(uri, ratio) for uri, ratio in nz["marks"] if ratio >= 1]
	tall = [(uri, ratio) for uri, ratio in nz["marks"] if ratio < 1]
	tall_w = sum(min(16, 23 * ratio) + 2 for _, ratio in tall)
	service = "".join(f'<img src="{uri}" style="width:{min(30, 8.5 * ratio):.2f}mm">' for uri, ratio in wide)
	tall_marks = "".join(
		f'<img src="{uri}" style="height:{min(23, 16 / ratio):.2f}mm">' for uri, ratio in tall
	)
	permit = (
		f'<div class="permit"><div><b>New Zealand</b><br>Permit No. {esc(nz["permit"])}</div>'
		f"{f'<img src={chr(34)}{nz["permit_image"]}{chr(34)}>' if nz['permit_image'] else ''}</div>"
		if nz["permit"]
		else ""
	)
	if nz["delivery_icons"] is not None:
		icons = nz["delivery_icons"]
		note = (
			f'<div class="abs note delivery">{f"<img src={chr(34)}{icons[0]}{chr(34)}>" if icons else "<span></span>"}'
			f"<b>DELIVERY CONFIRMATION</b>"
			f"{f'<img src={chr(34)}{icons[-1]}{chr(34)}>' if len(icons) > 1 else '<span></span>'}</div>"
		)
	elif nz["form"] == "CN23":
		note = '<div class="abs note">In case of non-delivery return goods at sender\'s expense</div>'
	else:
		note = ""
	bars, bar_w = barcode_svg(package["tracking_number"])
	country = (to.get("country") or "").upper()
	# the country on one line, the receiver's lines smaller when there are many
	country_pt = min(17, 74 / (0.24 * max(len(country), 1)))
	to_pt = 11.5 if len([line for line in to_lines if line]) <= 5 else 10
	# the store's logo beside the NZ Post logo when nothing else is there, else beside the PDDP mark
	brand_up = not service and bool(nz["permit"])
	return f"""<section class="label">
<div class="abs title">Customs Declaration ({nz["form"]})</div>
<div class="abs panel">
  <div class="from"><div class="side"><span>FROM</span></div><div class="lines">{block(*sender_lines)}</div><div class="date">Date: {esc(date)}</div></div>
  <div class="to"><div class="side">TO</div><div class="lines" style="font-size:{to_pt}pt">{block(*to_lines)}<div class="country" style="font-size:{country_pt:.1f}pt">{esc(country)}</div><div class="contact">{block(to.get("phone"), to.get("email"))}</div></div></div>
  <div class="acref"><span>A/C: {esc(nz["account"])}</span><span>Ref: {esc(order.get("order_number"))}</span></div>
  <div class="cert"><div>I certify that the contents DO NOT contain any DANGEROUS GOODS or PROHIBITED ITEMS and may be opened officially. I agree to NZ Post's terms and conditions of carriage.</div><div>Signature of Sender:</div></div>
</div>
<div class="abs marks">
  <div class="row row1" style="right:{tall_w:.2f}mm"><div>{nzpost_logo()}</div><div class="service">{service}</div>{f'<div class="brand">{brand}</div>' if brand_up else ""}</div>
  <div class="row row2" style="right:{tall_w:.2f}mm"><div class="left">{'<div class="pddp">PDDP</div>' if nz["pddp"] else ""}{permit}</div>{"" if brand_up else f'<div class="brand">{brand}</div>'}</div>
  <div class="tall">{tall_marks}</div>
</div>
<div class="abs barbox"><div class="bars" style="width:{bar_w:.2f}mm">{bars}</div><div class="track">{esc(package["tracking_number"])}</div></div>
{note}
<div class="abs cat"><span class="tick">{"X" if nz["category"] else ""}</span>{esc(nz["category"])}</div>
<table>
  <colgroup><col style="width:22mm"><col style="width:6mm"><col style="width:11mm"><col style="width:13.5mm"><col style="width:15.5mm"><col style="width:10.8mm"></colgroup>
  <tr><th>1.<br>Detailed description<br>of contents</th><th>2.<br>Qty</th><th>3.<br>Net Wgt<br>(kg)</th><th>4.<br>Value and<br>Currency</th><th>5.<br>HS Tariff<br>Number</th><th>6.<br>Country<br>of Origin</th></tr>
  {rows}
  <tr class="tot"><td>Totals</td><td class="c">{qty}</td><td class="c">{net:.2f}</td><td class="c">{esc(currency)} {value:.2f}</td><td></td><td></td></tr>
</table>
</section>"""


STYLE = """
@page { size: 174mm 100mm; margin: 0 }
* { box-sizing: border-box; margin: 0; padding: 0 }
body { font-family: Arial, sans-serif; color: #000; background: #fff }
.label { position: relative; width: 174mm; height: 100mm; overflow: hidden; page-break-after: always }
.abs { position: absolute }
.title { left: 2.9mm; top: 1mm; font-size: 18pt; line-height: 1.1; white-space: nowrap }
.panel { left: 2.9mm; top: 9.8mm; width: 87.6mm; height: 88mm; border: 0.45mm solid #000 }
.from { position: relative; height: 20.7mm; border-bottom: 0.45mm solid #000; display: flex }
.side { border-right: 0.45mm solid #000; display: flex; align-items: center; justify-content: center; font-weight: bold }
.from .side { width: 6.4mm }
.from .side span { transform: rotate(-90deg); font-size: 13pt; white-space: nowrap }
.from .lines { padding: 0.5mm 1.2mm; font-size: 7.5pt; line-height: 1.03; flex: 1 }
.date { position: absolute; right: 1.5mm; top: 1.2mm; font-size: 7.5pt }
.to { height: 41.5mm; border-bottom: 0.45mm solid #000; display: flex }
.to .side { width: 10.3mm; font-size: 16pt }
.to .lines { padding: 0.6mm 1.4mm; font-size: 11.5pt; line-height: 1.15; flex: 1; display: flex; flex-direction: column }
.country { font-size: 17pt; line-height: 1.1; margin-top: 0.3mm; white-space: nowrap }
.contact { margin-top: auto; font-size: 8pt; line-height: 1.2; padding-bottom: 0.8mm }
.acref { height: 5mm; border-bottom: 0.45mm solid #000; display: flex; align-items: center; font-size: 10pt; padding: 0 1.2mm }
.acref span:first-child { width: 44.6mm }
.cert { display: flex; height: 19.6mm; overflow: hidden }
.cert div { padding: 0.6mm 1.2mm; font-size: 7.5pt; line-height: 1.12 }
.cert div:first-child { width: 45.7mm; border-right: 0.45mm solid #000 }
.cert div:last-child { font-size: 8.5pt; flex: 1 }
.marks { left: 93.6mm; top: 2.5mm; width: 79mm; height: 26mm }
.row { position: absolute; left: 3mm; display: flex; align-items: center; justify-content: space-between; gap: 2mm }
.row1 { top: 0.5mm; height: 8.5mm }
.row2 { top: 14.5mm; height: 9mm }
.row svg, .row img { display: block }
.row .left { display: flex; align-items: center; gap: 2mm }
.service { display: flex; align-items: center; gap: 2mm }
.tall { position: absolute; right: 0; top: 0; display: flex; gap: 2mm }
.tall img { display: block }
.pddp { flex-shrink: 0; width: 8mm; height: 8mm; border-radius: 50%; background: #000; color: #fff;
  font-weight: bold; font-size: 6.5pt; display: flex; align-items: center; justify-content: center }
.permit { display: flex; align-items: center; gap: 1.5mm; font-size: 7pt; line-height: 1.15; white-space: nowrap }
.permit img { height: 6mm; width: auto }
.brand svg, .brand img { width: 26mm; height: auto; max-height: 9mm; object-fit: contain }
.barbox { left: 93.8mm; top: 30.47mm; width: 78.8mm; height: 22.4mm; border: 0.45mm solid #000; text-align: center; padding-top: 0.6mm }
.bars { margin: 0 auto }
.bars svg { display: block }
.track { font-weight: bold; font-size: 14pt; line-height: 1; margin-top: 0.6mm }
.note { left: 93.8mm; top: 52.87mm; width: 78.8mm; height: 5mm; border: 0.45mm solid #000; border-top: none;
  display: flex; align-items: center; justify-content: center; font-size: 7.5pt; text-align: center; padding: 0 1mm }
.note.delivery { justify-content: space-between; font-size: 9pt }
.note.delivery img { height: 4mm; width: auto; display: block }
.cat { left: 93.8mm; top: 59.47mm; width: 78.8mm; height: 6.4mm; border: 0.45mm solid #000; padding: 0.8mm 1mm; font-size: 9pt }
.tick { display: inline-block; width: 3mm; height: 3mm; border: 0.3mm solid #000; vertical-align: -0.6mm; margin-right: 1.2mm;
  font-weight: bold; font-size: 8pt; line-height: 2.6mm; text-align: center }
table { position: absolute; left: 93.8mm; top: 67.47mm; width: 78.8mm; height: 29.5mm; border-collapse: collapse; table-layout: fixed; border: 0.45mm solid #000 }
td, th { border: 0.3mm solid #000; font-size: 6pt; line-height: 1.1; padding: 0.2mm 0.5mm; vertical-align: top; font-weight: normal }
th { text-align: center; height: 7.4mm }
th:first-child { text-align: left }
td.c { text-align: center }
tr td { height: 4.5mm; vertical-align: middle }
tr.blank td { height: 4.5mm }
tr.tot td { height: 4.1mm }
"""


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
