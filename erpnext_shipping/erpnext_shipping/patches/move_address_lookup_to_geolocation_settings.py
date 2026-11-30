import frappe
from frappe.utils.password import get_decrypted_password


def execute():
	"""Address Lookup Settings is replaced by Frappe's Geolocation Settings: carry its provider over,
	then remove it."""
	if not frappe.db.exists("DocType", "Address Lookup Settings"):
		return

	values = frappe.db.get_singles_dict("Address Lookup Settings")
	service = values.get("service")
	geolocation = frappe.get_single("Geolocation Settings")
	providers = (geolocation.meta.get_field("provider").options or "").split("\n")
	if service in providers and not geolocation.enable_address_autocompletion:
		geolocation.enable_address_autocompletion = 1
		geolocation.provider = service
		if service == "Photon":
			geolocation.base_url = values.get("photon_server") or ""
		else:
			geolocation.api_key = get_decrypted_password(
				"Address Lookup Settings", "Address Lookup Settings", "google_api_key", raise_exception=False
			)
			geolocation.daily_limit = values.get("daily_limit") or 0
		try:
			geolocation.save()
		except frappe.ValidationError:
			# e.g. Google without its key or daily limit: left for staff to set up, never a failed migrate
			frappe.clear_messages()
			frappe.log_error(title="Address lookup not moved to Geolocation Settings")

	from frappe.utils.password import delete_all_passwords_for

	delete_all_passwords_for("Address Lookup Settings", "Address Lookup Settings")
	frappe.delete_doc("DocType", "Address Lookup Settings", ignore_missing=True, force=True)
