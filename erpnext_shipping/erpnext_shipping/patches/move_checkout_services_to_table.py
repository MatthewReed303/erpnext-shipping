import frappe


def execute():
	"""The service codes typed in Services at Checkout become ticked rows of its table."""
	for doctype in ("Starshipit", "SendCloud", "LetMeShip"):
		if not frappe.db.exists("DocType", doctype):
			continue
		codes = frappe.db.get_value(
			"Singles", {"doctype": doctype, "field": "checkout_services"}, "value", order_by=None
		)
		lines = [line.strip() for line in (codes or "").splitlines() if line.strip()]
		if lines:
			doc = frappe.get_single(doctype)
			have = {row.service_code for row in doc.checkout_service_list}
			for code in lines:
				if code not in have:
					doc.append("checkout_service_list", {"offer": 1, "service_code": code})
			doc.flags.ignore_validate = True
			doc.flags.ignore_mandatory = True
			doc.save(ignore_permissions=True)
		frappe.db.delete("Singles", {"doctype": doctype, "field": "checkout_services"})
