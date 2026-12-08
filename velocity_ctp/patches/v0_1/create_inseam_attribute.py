"""Item Attribute "Inseam" for styles with inseam (colour x size x inseam variants).

Existing styles, orders and variants have no inseam and keep working unchanged.
"""

import frappe

from velocity_ctp.item_attributes import INSEAM_ATTRIBUTE


def execute() -> None:
	if not frappe.db.exists("Item Attribute", INSEAM_ATTRIBUTE):
		frappe.get_doc(
			{"doctype": "Item Attribute", "attribute_name": INSEAM_ATTRIBUTE, "numeric_values": 0}
		).insert(ignore_permissions=True)
