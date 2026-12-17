"""Labels for a label printer, made from the courier's own label for a Shipment (which is kept, and can
always be opened) by a layout for that courier and the label size in Shipping Label Settings.

A layout is a class with:
- provider: the Shipment's service provider it is for, e.g. "Starshipit";
- sizes: the Label Size options it can make, e.g. ("174 x 100 mm",);
- applies(shipment) -> bool: whether it is for this Shipment, e.g. only parcels sent abroad;
- make(shipment, original: bytes, size: str, logo: str | None) -> bytes | None: the label as a PDF, from
  the courier's label PDF; None when the courier's label isn't one it knows.
Apps add layouts with a `shipping_label_layouts` hook: a list of dotted paths to such classes."""

import base64
import io
import mimetypes
import re

import frappe
from frappe import _

LAYOUTS = ("erpnext_shipping.erpnext_shipping.nzpost_label.NZPostInternational",)
FILE_PREFIX = "printer-label"


def layouts() -> list:
	return [frappe.get_attr(path)() for path in (*LAYOUTS, *hooked_layouts())]


def hooked_layouts() -> list[str]:
	return frappe.get_hooks("shipping_label_layouts")


def layout_for(shipment):
	"""The layout that makes the Shipment's label printer label, when labels for a label printer are on."""
	settings = frappe.get_cached_doc("Shipping Label Settings")
	if not settings.printer_labels or not shipment.get("service_provider"):
		return None
	return next(
		(
			layout
			for layout in layouts()
			if layout.provider == shipment.service_provider
			and settings.label_size in layout.sizes
			and layout.applies(shipment)
		),
		None,
	)


def label_size(name: str) -> tuple[float, float]:
	"""(width, height) in mm of a Label Size option such as "174 x 100 mm"."""
	width, height = (float(n) for n in re.findall(r"[\d.]+", name)[:2])
	return width, height


def fits(pdf: bytes, size: str, tolerance: float = 3) -> bool:
	"""Whether every page of the PDF is the label size (either way round)."""
	from pypdf import PdfReader

	width, height = label_size(size)
	for page in PdfReader(io.BytesIO(pdf)).pages:
		w, h = (float(v) * 25.4 / 72 for v in (page.mediabox.width, page.mediabox.height))
		if not any(
			abs(w - a) <= tolerance and abs(h - b) <= tolerance for a, b in ((width, height), (height, width))
		):
			return False
	return True


def original(shipment) -> bytes | None:
	"""The courier's first label PDF for the Shipment."""
	from erpnext_shipping.erpnext_shipping.shop_integration import label_files

	files = label_files(shipment.name)
	return frappe.get_doc("File", {"file_url": files[0]}).get_content(encodings=[]) if files else None


def available(shipment) -> bool:
	"""Whether a label printer label can be had for the Shipment: its courier label is printed, and it
	already fits or a layout makes one."""
	settings = frappe.get_cached_doc("Shipping Label Settings")
	if not settings.printer_labels:
		return False
	content = original(shipment)
	if not content:
		return False
	return bool(
		(settings.courier_label_that_fits and fits(content, settings.label_size)) or layout_for(shipment)
	)


def make(shipment) -> str:
	"""Make the Shipment's label printer label again from its courier label, attach it and return its URL."""
	return attach(shipment.name, build(shipment))


def build(shipment) -> bytes:
	"""The Shipment's label printer label: the courier's label when it already fits, else made by the layout
	from the courier's label and the order as the courier has it now."""
	settings = frappe.get_cached_doc("Shipping Label Settings")
	content = original(shipment)
	if not content:
		frappe.throw(_("Print the courier's label first."))
	if settings.printer_labels and settings.courier_label_that_fits and fits(content, settings.label_size):
		return content
	layout = layout_for(shipment)
	if not layout:
		frappe.throw(
			_("There is no label printer layout for this Shipment. Open the courier's label instead.")
		)
	pdf = layout.make(shipment, content, settings.label_size, logo(settings.label_logo))
	if not pdf:
		frappe.throw(
			_(
				"The courier's label for this Shipment isn't one the label printer layout knows. Open the courier's label instead."
			)
		)
	return pdf


def attach(shipment: str, pdf: bytes) -> str:
	"""Attach the label to the Shipment in place of the one made before."""
	file_name = f"{FILE_PREFIX}_{shipment}.pdf"
	for old in frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Shipment", "attached_to_name": shipment, "file_name": file_name},
		pluck="name",
	):
		frappe.delete_doc("File", old, ignore_permissions=True)
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"content": pdf,
			"attached_to_doctype": "Shipment",
			"attached_to_name": shipment,
			"is_private": 1,
		}
	).insert(ignore_permissions=True)
	return file.file_url


def logo(file_url: str | None) -> str | None:
	"""The logo as SVG markup, or a data URL for an image."""
	if not file_url:
		return None
	name = frappe.db.get_value("File", {"file_url": file_url}, "name")
	if not name:
		return None
	content = frappe.get_doc("File", name).get_content(encodings=[])
	if file_url.lower().endswith(".svg"):
		text = content.decode() if isinstance(content, bytes) else content
		return text[text.index("<svg") :] if "<svg" in text else None
	kind = mimetypes.guess_type(file_url)[0] or "image/png"
	data = content if isinstance(content, bytes) else content.encode()
	return f"data:{kind};base64,{base64.b64encode(data).decode()}"


@frappe.whitelist(methods=["POST"])
def printer_label(shipment: str) -> str:
	"""Make the Shipment's label printer label from its courier label; its file URL."""
	doc = frappe.get_doc("Shipment", shipment)
	doc.check_permission("write")
	return make(doc)
