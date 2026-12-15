from .utils import identity as _


def get_custom_fields():
	return {
		"Item": [
			{
				"fieldname": "shipping_parcel_template",
				"label": _("Parcel Template"),
				"fieldtype": "Link",
				"options": "Shipment Parcel Template",
				"description": _("Box this item ships in"),
				"depends_on": "eval:doc.is_stock_item",
				"insert_after": "weight_uom",
			},
			{
				"fieldname": "ships_in_own_box",
				"label": _("Ships in Own Box"),
				"fieldtype": "Check",
				"description": _("Never packed with other items"),
				"depends_on": "eval:doc.is_stock_item",
				"insert_after": "shipping_parcel_template",
			},
			{
				"fieldname": "shipping_length",
				"label": _("Packed Length (cm)"),
				"fieldtype": "Float",
				"description": _(
					"The size of one unit as it goes in the box, in its own bag or sleeve. With the width and height, it picks the box for an order"
				),
				"depends_on": "eval:doc.is_stock_item",
				"insert_after": "ships_in_own_box",
			},
			{
				"fieldname": "shipping_width",
				"label": _("Packed Width (cm)"),
				"fieldtype": "Float",
				"depends_on": "eval:doc.is_stock_item",
				"insert_after": "shipping_length",
			},
			{
				"fieldname": "shipping_height",
				"label": _("Packed Height (cm)"),
				"fieldtype": "Float",
				"depends_on": "eval:doc.is_stock_item",
				"insert_after": "shipping_width",
			},
			{
				"fieldname": "shipping_boxes",
				"label": _("Boxes by Quantity"),
				"fieldtype": "Table",
				"options": "Item Shipping Box",
				"description": _(
					"How many of this item a box holds, where you know better than its packed size. An order is sent in one box: the smallest that holds all of it, from these and the boxes marked Use for Store Orders. The weight is the box's plus the items'. Change the parcels on the Shipment before booking if the real ones differ. Used instead of Ships in Own Box"
				),
				"depends_on": "eval:doc.is_stock_item",
				"insert_after": "shipping_height",
			},
		],
		"Shipment Parcel Template": [
			{
				"fieldname": "max_weight",
				"label": _("Maximum Weight (kg)"),
				"fieldtype": "Float",
				"description": _(
					"The most a box of this kind may weigh, the box included. Items that share boxes fill as many as they need. 0 for no limit"
				),
				"insert_after": "weight",
			},
			{
				"fieldname": "use_for_store_orders",
				"label": _("Use for Store Orders"),
				"fieldtype": "Check",
				"description": _(
					"A standard box an order can be packed in. Each order goes in the smallest one that holds it, by the items' packed sizes"
				),
				"insert_after": "max_weight",
			},
			{
				"fieldname": "fill_percent",
				"label": _("Fill %"),
				"fieldtype": "Percent",
				"default": "80",
				"description": _("How much of the box items can fill, leaving room for packing"),
				"depends_on": "use_for_store_orders",
				"insert_after": "use_for_store_orders",
			},
		],
		"Warehouse": [
			{
				"fieldname": "shipping_pickup_contact",
				"label": _("Pickup Contact"),
				"fieldtype": "Link",
				"options": "User",
				"description": _(
					"Hands parcels from this warehouse to the courier, on Shipments created from store orders"
				),
				"insert_after": "mobile_no",
			},
		],
		"Shipment": [
			{
				"fieldname": "preferred_service",
				"label": _("Customer's Choice"),
				"fieldtype": "Small Text",
				"read_only": 1,
				"hidden": 1,
				"no_copy": 1,
				"description": _("Shipping service the customer chose at checkout"),
				"insert_after": "shipment_type",
			},
			{
				"fieldname": "pickup_booked_for",
				"label": _("Pickup Booked For"),
				"fieldtype": "Date",
				"read_only": 1,
				"no_copy": 1,
				"allow_on_submit": 1,
				"depends_on": "eval:doc.pickup_booked_for",
				"insert_after": "pickup_to",
			},
			{
				"fieldname": "pickup_job_number",
				"label": _("Pickup Job Number"),
				"fieldtype": "Data",
				"read_only": 1,
				"no_copy": 1,
				"allow_on_submit": 1,
				"depends_on": "eval:doc.pickup_booked_for",
				"description": _("The courier's job number, or pending while a booking got no answer"),
				"insert_after": "pickup_booked_for",
			},
		],
		"Delivery Note": [
			{
				"fieldname": "shipping_sec_break",
				"label": _("Shipping Details"),
				"fieldtype": "Section Break",
				"collapsible": 1,
				"insert_after": "sales_team",
			},
			{
				"fieldname": "delivery_type",
				"label": _("Delivery Type"),
				"fieldtype": "Data",
				"read_only": 1,
				"translatable": 0,
				"insert_after": "shipping_sec_break",
			},
			{
				"fieldname": "parcel_service",
				"label": _("Parcel Service"),
				"fieldtype": "Data",  # needs to be "Data" for backward compat
				"options": "Parcel Service",
				"read_only": 1,
				"insert_after": "delivery_type",
			},
			{
				"fieldname": "parcel_service_type",
				"label": _("Parcel Service Type"),
				"fieldtype": "Data",  # needs to be "Data" for backward compat
				"options": "Parcel Service Type",
				"read_only": 1,
				"insert_after": "parcel_service",
			},
			{
				"fieldname": "shipping_col_break",
				"fieldtype": "Column Break",
				"insert_after": "parcel_service_type",
			},
			{
				"fieldname": "tracking_number",
				"label": _("Tracking Number"),
				"fieldtype": "Data",
				"read_only": 1,
				"translatable": 0,
				"insert_after": "shipping_col_break",
			},
			{
				"fieldname": "tracking_url",
				"label": _("Tracking URL"),
				"fieldtype": "Small Text",
				"read_only": 1,
				"translatable": 0,
				"insert_after": "tracking_number",
			},
			{
				"fieldname": "tracking_status",
				"label": _("Tracking Status"),
				"fieldtype": "Data",
				"read_only": 1,
				"translatable": 0,
				"insert_after": "tracking_url",
			},
			{
				"fieldname": "tracking_status_info",
				"label": _("Tracking Status Information"),
				"fieldtype": "Data",
				"read_only": 1,
				"translatable": 0,
				"insert_after": "tracking_status",
			},
		],
	}


def get_fields_for_patch(doctype: str, fieldnames: list[str]) -> dict[str, list[dict]]:
	"""Return specific fields that are needed for a patch."""
	return {doctype: [field for field in get_custom_fields()[doctype] if field["fieldname"] in fieldnames]}
