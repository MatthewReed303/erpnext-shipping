import base64
import io
from unittest.mock import patch

import frappe
import pdfplumber
from frappe.tests import IntegrationTestCase
from PIL import Image, ImageDraw
from weasyprint import HTML

from erpnext_shipping.erpnext_shipping import nzpost_label, printer_label

MM = 72 / 25.4


def png(image: Image.Image) -> str:
	buf = io.BytesIO()
	image.save(buf, format="PNG")
	return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def bars_image() -> Image.Image:
	bars = Image.new("1", (880, 150), 1)
	draw = ImageDraw.Draw(bars)
	for x in range(50, 830, 15):
		draw.rectangle((x, 0, x + 5, 149), fill=0)
	return bars


def colour(width: int, height: int) -> Image.Image:
	image = Image.new("RGB", (width, height), "white")
	ImageDraw.Draw(image).rectangle((4, 4, width - 4, height - 4), fill=(220, 40, 30))
	return image


def placed(image: Image.Image, left: float, top: float, width: float, height: float) -> str:
	return (
		f'<img src="{png(image)}" style="position:absolute; left:{left}pt; top:{top}pt; '
		f'width:{width}pt; height:{height}pt">'
	)


def text(value: str, left: float, top: float, size: float = 7) -> str:
	return f'<div style="position:absolute; left:{left}pt; top:{top}pt; font-size:{size}pt">{value}</div>'


def pdf(body: str, size: str) -> bytes:
	return HTML(
		string=f"<html><head><style>@page {{ size: {size}; margin: 0 }} body {{ margin: 0; font-family: Arial }}</style>"
		f"</head><body>{body}</body></html>"
	).write_pdf()


def nzpost_note(layout_text: str = "Consignment Note") -> bytes:
	"""An A4 page like NZ Post's International Courier consignment note (CN23)."""
	tick = Image.new("RGBA", (58, 46), (0, 0, 0, 255))
	cats = [
		"E-commerce goods",
		"Returned Goods",
		"Gift (non-commercial)",
		"Documents",
		"Other: Sale of goods",
	]
	body = (
		text(layout_text, 17, 14, 18)
		+ text("PDDP", 201, 24, 5)
		+ placed(colour(438, 78), 230, 16.4, 162.4, 28.9)
		+ placed(bars_image(), 344.9, 58.8, 207.4, 42.6)
		+ text("Account: 56444869", 23, 266)
		+ text("3. CUSTOMS DECLARATION (CN23)", 17, 279, 6)
		+ "".join(text(c, x, 293, 5) for x, c in zip((28, 87, 140, 205, 328), cats, strict=True))
		+ placed(tick, 317.9, 294.1, 7.1, 5.7)
	)
	return pdf(body, "A4")


def express_label() -> bytes:
	"""A 174 x 100 mm page like NZ Post's International Express label (CN22) with a permit block."""
	mm = 72 / 25.4
	tick = Image.new("RGBA", (58, 46), (0, 0, 0, 255))
	body = (
		text("Customs Declaration (CN22)", 3 * mm, 1.3 * mm, 18)
		+ text("New Zealand", 93 * mm, 8.8 * mm, 8)
		+ text("Permit No. 200003", 93 * mm, 11.6 * mm, 8)
		+ placed(colour(253, 107), 125.6 * mm, 5.9 * mm, 19 * mm, 8 * mm)
		+ placed(colour(391, 590), 155 * mm, 1.8 * mm, 16 * mm, 24.1 * mm)
		+ text("PDDP", 99.6 * mm, 20.5 * mm, 6)
		+ placed(bars_image(), 94.2 * mm, 31.8 * mm, 74.9 * mm, 14 * mm)
		+ placed(colour(92, 59), 93.9 * mm, 51.3 * mm, 7.8 * mm, 5 * mm)
		+ text("DELIVERY CONFIRMATION", 109.8 * mm, 52.2 * mm, 9)
		+ placed(colour(94, 56), 161.7 * mm, 51.8 * mm, 8.4 * mm, 5 * mm)
		+ placed(tick, 94 * mm, 60.6 * mm, 2.8 * mm, 2.2 * mm)
		+ text("E-commerce goods", 96.8 * mm, 60.6 * mm, 8)
		+ text("A/C: 56444869", 4.3 * mm, 75 * mm, 9)
	)
	return pdf(body, "174mm 100mm")


def order(lines: int = 1) -> dict:
	return {
		"order_number": "SHIPMENT-TEST",
		"order_date": "2026-12-16T02:34:34",
		"currency": "NZD",
		"destination": {
			"name": "Pat Receiver",
			"street": "1 Main St",
			"city": "Springfield",
			"state": "LA",
			"post_code": "70001",
			"country": "United States",
			"email": "pat@example.com",
		},
		"sender_details": {
			"name": "Sam Sender",
			"company": "Test Store",
			"street": "2 Road",
			"city": "Tuakau",
			"post_code": "2695",
			"country": "New Zealand",
		},
		"items": [
			{
				"description": f"Board {n}",
				"quantity": 2,
				"weight": 0.07,
				"value": 116,
				"tariff_code": "8504409580",
				"country_of_origin": "NZ",
			}
			for n in range(lines)
		],
		"packages": [
			{"tracking_number": "EP123456785NZ", "weight": 0.4, "label_created_date": "2026-12-16T20:13:47"}
		],
	}


class TestPrinterLabel(IntegrationTestCase):
	def label(self, order_data: dict, original: bytes):
		content = nzpost_label.make_label(
			order_data, original, "<svg xmlns='http://www.w3.org/2000/svg' width='10' height='4'/>"
		)
		self.assertTrue(content)
		with pdfplumber.open(io.BytesIO(content)) as doc:
			self.assertEqual(len(doc.pages), 1)
			page = doc.pages[0]
			bars = [r for r in page.rects if r["top"] > 30 * MM and r["bottom"] < 52 * MM]
			return {
				"size": (round(page.width / MM), round(page.height / MM)),
				"text": page.extract_text(),
				"font_sizes": {round(c["size"], 1) for c in page.chars},
				"bars_mm": (max(r["x1"] for r in bars) - min(r["x0"] for r in bars)) / MM,
				"images": len(page.images),
			}

	def test_the_barcode_is_code_128_as_nz_post_draws_s10_numbers(self):
		values = nzpost_label.code128_values("EP123456785NZ")
		# E P 1 in code set B, the next eight digits in pairs in set C, then N Z in set B
		self.assertEqual(values[:-1], [104, 37, 48, 17, 99, 23, 45, 67, 85, 100, 46, 58])
		self.assertEqual(values[-1], (104 + sum(pos * v for pos, v in enumerate(values[1:-1], 1))) % 103)

	def test_an_international_courier_note_becomes_one_label(self):
		label = self.label(order(), nzpost_note())
		self.assertEqual(label["size"], (174, 100))
		for expected in (
			"Customs Declaration (CN23)",
			"A/C: 56444869",
			"Ref: SHIPMENT-TEST",
			"EP123456785NZ",
			"In case of non-delivery return goods at sender's expense",
			"Other: Sale of goods",
			"Pat Receiver",
			"UNITED STATES",
			"Board 0",
			"8504409580",
			"NZD 232.00",
			"PDDP",
		):
			self.assertIn(expected, label["text"])
		self.assertGreaterEqual(min(label["font_sizes"]), 6)
		# 156 modules of 0.4157 mm, as on NZ Post's own labels
		self.assertAlmostEqual(label["bars_mm"], 156 * nzpost_label.MODULE_MM, places=1)
		self.assertGreaterEqual(label["images"], 1)  # the service mark

	def test_an_express_label_keeps_its_permit_and_delivery_confirmation(self):
		details = nzpost_label.nzpost_details(express_label())
		self.assertEqual(
			(details["form"], details["permit"], details["category"], details["account"], details["pddp"]),
			("CN22", "200003", "E-commerce goods", "56444869", True),
		)
		self.assertTrue(details["permit_image"])
		self.assertEqual(len(details["delivery_icons"]), 2)
		self.assertEqual(len(details["marks"]), 1)
		express = order()
		express["packages"][0]["tracking_number"] = "LX123456785NZ"
		label = self.label(express, express_label())
		for expected in (
			"Customs Declaration (CN22)",
			"Permit No. 200003",
			"DELIVERY CONFIRMATION",
			"E-commerce goods",
			"LX123456785NZ",
		):
			self.assertIn(expected, label["text"])

	def test_a_label_already_the_label_size_is_used_as_it_is(self):
		self.assertTrue(printer_label.fits(express_label(), "174 x 100 mm"))
		self.assertFalse(printer_label.fits(nzpost_note(), "174 x 100 mm"))

	def test_domestic_parcels_other_layouts_and_too_many_lines_get_no_label(self):
		domestic = order()
		domestic["packages"][0]["tracking_number"] = "00942123456789012345"
		self.assertIsNone(nzpost_label.make_label(domestic, nzpost_note()))
		self.assertIsNone(nzpost_label.make_label(order(), pdf(text("Shipping Label", 10, 10), "A4")))
		self.assertIsNone(nzpost_label.make_label(order(lines=5), nzpost_note()))

	def test_a_layout_is_chosen_by_provider_and_label_size(self):
		hook = "erpnext_shipping.erpnext_shipping.test_printer_label.FakeLayout"
		shipment = frappe._dict(service_provider="Fake Courier")
		self.addCleanup(
			frappe.db.set_single_value,
			"Shipping Label Settings",
			{"printer_labels": 1, "label_size": "174 x 100 mm"},
		)
		frappe.db.set_single_value(
			"Shipping Label Settings", {"printer_labels": 1, "label_size": "174 x 100 mm"}
		)
		frappe.clear_document_cache("Shipping Label Settings", "Shipping Label Settings")
		with patch.object(printer_label, "hooked_layouts", return_value=[hook]):
			self.assertIsInstance(printer_label.layout_for(shipment), FakeLayout)
			self.assertIsNone(
				printer_label.layout_for(
					frappe._dict(
						service_provider="Starshipit", pickup_address_name=None, delivery_address_name=None
					)
				)
			)
			frappe.db.set_single_value("Shipping Label Settings", "printer_labels", 0)
			frappe.clear_document_cache("Shipping Label Settings", "Shipping Label Settings")
			self.assertIsNone(printer_label.layout_for(shipment))

	def test_the_logo_is_svg_markup_or_an_image_data_url(self):
		svg = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "label-logo-test.svg",
				"content": '<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>',
				"is_private": 1,
			}
		).insert(ignore_permissions=True)
		self.assertTrue(printer_label.logo(svg.file_url).startswith("<svg"))
		image = io.BytesIO()
		Image.new("RGB", (4, 4), "black").save(image, format="PNG")
		png_file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "label-logo-test.png",
				"content": image.getvalue(),
				"is_private": 1,
			}
		).insert(ignore_permissions=True)
		self.assertTrue(printer_label.logo(png_file.file_url).startswith("data:image/png;base64,"))
		self.assertIsNone(printer_label.logo(None))


class FakeLayout:
	provider = "Fake Courier"
	sizes = ("174 x 100 mm",)

	def applies(self, shipment) -> bool:
		return True

	def make(self, shipment, original, size, logo):
		return b"%PDF-1.4"
