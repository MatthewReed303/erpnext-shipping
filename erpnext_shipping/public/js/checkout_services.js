// "Get Services" on a shipping provider's settings: lists every service it quotes to an address in
// the Services at Checkout table, to tick and name.
if (!window.erpnext_shipping_checkout_services) {
	window.erpnext_shipping_checkout_services = true;

	const get_services = (frm) => {
		const dialog = new frappe.ui.Dialog({
			title: __("Get Services"),
			fields: [
				{
					fieldtype: "HTML",
					options: `<p class="text-muted small">${__(
						"Couriers quote different services for home and overseas addresses. Enter an address to see the services sent there; do it again for another country."
					)}</p>`,
				},
				{
					fieldname: "country",
					fieldtype: "Link",
					options: "Country",
					label: __("Country"),
					reqd: 1,
					default: frappe.defaults.get_default("country"),
				},
				{ fieldname: "address_line1", fieldtype: "Data", label: __("Street"), reqd: 1 },
				{ fieldname: "address_line2", fieldtype: "Data", label: __("Suburb") },
				{ fieldname: "city", fieldtype: "Data", label: __("City"), reqd: 1 },
				{ fieldname: "state", fieldtype: "Data", label: __("State") },
				{ fieldname: "pincode", fieldtype: "Data", label: __("Postcode") },
			],
			primary_action_label: __("Get Services"),
			primary_action(address) {
				frappe.call({
					method: "erpnext_shipping.erpnext_shipping.shop_integration.get_checkout_services",
					args: { provider: frm.doctype, address },
					freeze: true,
					callback: ({ message }) => {
						const have = new Set((frm.doc.checkout_service_list || []).map((row) => row.service_code));
						let added = 0;
						for (const service of message || []) {
							if (!service.service_code || have.has(service.service_code)) continue;
							frm.add_child("checkout_service_list", { ...service, offer: 0 });
							have.add(service.service_code);
							added++;
						}
						frm.refresh_field("checkout_service_list");
						dialog.hide();
						frappe.show_alert({
							message: added
								? __("{0} services added. Tick the ones to offer, name them and save.", [added])
								: __("No new services for that address."),
							indicator: added ? "green" : "orange",
						});
					},
				});
			},
		});
		dialog.show();
	};

	for (const doctype of ["Starshipit", "SendCloud", "LetMeShip"]) {
		frappe.ui.form.on(doctype, {
			refresh(frm) {
				if (frm.doc.shop_checkout_rates) {
					frm.add_custom_button(__("Get Services"), () => get_services(frm));
				}
			},
		});
	}
}
