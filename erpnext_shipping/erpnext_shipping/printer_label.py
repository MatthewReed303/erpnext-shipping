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
import mimetypes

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


def make(shipment) -> str:
	"""Make the Shipment's label printer label again from its courier label, attach it and return its URL."""
	return attach(shipment.name, build(shipment))


def build(shipment) -> bytes:
	"""The Shipment's label printer label, made from its courier label as the courier has the order now."""
	from erpnext_shipping.erpnext_shipping.shop_integration import label_files

	layout = layout_for(shipment)
	if not layout:
		frappe.throw(
			_("There is no label printer layout for this Shipment. Open the courier's label instead.")
		)
	originals = label_files(shipment.name)
	if not originals:
		frappe.throw(_("Print the courier's label first."))
	original = frappe.get_doc("File", {"file_url": originals[0]}).get_content(encodings=[])
	settings = frappe.get_cached_doc("Shipping Label Settings")
	pdf = layout.make(shipment, original, settings.label_size, logo(settings.label_logo))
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
