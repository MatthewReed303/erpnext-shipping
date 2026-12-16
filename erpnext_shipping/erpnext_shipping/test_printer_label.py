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


def nzpost_note(layout_text: str = "Consignment Note") -> bytes:
	"""An A4 page laid out like the top copy of NZ Post's international consignment note."""
	bars = Image.new("1", (880, 150), 1)
	draw = ImageDraw.Draw(bars)
	for x in range(50, 830, 15):
		draw.rectangle((x, 0, x + 5, 149), fill=0)
	mark = Image.new("RGB", (438, 78), "white")
	ImageDraw.Draw(mark).rectangle((10, 10, 300, 70), fill=(240, 120, 30))
	tick = Image.new("RGBA", (58, 46), (0, 0, 0, 255))
	at = 'style="position:absolute; left:{}pt; top:{}pt; font-size:{}pt"'
	cats = [
		"E-commerce goods",
		"Returned Goods",
		"Gift (non-commercial)",
		"Documents",
		"Other: Sale of goods",
	]
	html = f"""<html><head><style>@page {{ size: A4; margin: 0 }} body {{ margin: 0; font-family: Arial }}</style>
	</head><body>
	<div {at.format(17, 14, 18)}>{layout_text}</div>
	<div {at.format(201, 24, 5)}>PDDP</div>
	<img src="{png(mark)}" {at.format(230, 16.4, 1)[:-1]}; width:162.4pt; height:28.9pt">
	<img src="{png(bars)}" {at.format(344.9, 58.8, 1)[:-1]}; width:207.4pt; height:42.6pt">
	<div {at.format(23, 266, 7)}>Account: 56444869</div>
	<div {at.format(17, 279, 6)}>3. CUSTOMS DECLARATION (CN23)</div>
	{"".join(f"<div {at.format(x, 293, 5)}>{c}</div>" for x, c in zip((28, 87, 140, 205, 328), cats))}
	<img src="{png(tick)}" {at.format(317.9, 294.1, 1)[:-1]}; width:7.1pt; height:5.7pt">
	</body></html>"""
	return HTML(string=html).write_pdf()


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
	def test_nz_post_note_becomes_one_label_with_its_barcode_at_its_own_size(self):
		pdf = nzpost_label.make_label(
			order(), nzpost_note(), "<svg xmlns='http://www.w3.org/2000/svg' width='10' height='4'/>"
		)
		with pdfplumber.open(io.BytesIO(pdf)) as doc:
			self.assertEqual(len(doc.pages), 1)
			page = doc.pages[0]
			self.assertEqual((round(page.width / MM), round(page.height / MM)), (174, 100))
			text = page.extract_text()
			sizes = {round(c["size"], 1) for c in page.chars}
			barcode = max(page.images, key=lambda i: i["x1"] - i["x0"])
		for expected in (
			"Customs Declaration (CN23)",
			"A/C: 56444869",
			"Ref: SHIPMENT-TEST",
			"EP123456785NZ",
			"Other: Sale of goods",
			"Pat Receiver",
			"UNITED STATES",
			"Board 0",
			"8504409580",
			"NZD 232.00",
			"PDDP",
		):
			self.assertIn(expected, text)
		self.assertGreaterEqual(min(sizes), 6)
		# NZ Post's barcode at the size NZ Post printed it
		self.assertAlmostEqual((barcode["x1"] - barcode["x0"]) / MM, 207.4 / MM, places=1)
		self.assertAlmostEqual((barcode["bottom"] - barcode["top"]) / MM, 42.6 / MM, places=1)

	def test_a_label_in_another_layout_or_too_many_lines_isnt_made(self):
		self.assertIsNone(nzpost_label.make_label(order(), nzpost_note("Shipping Label")))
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
