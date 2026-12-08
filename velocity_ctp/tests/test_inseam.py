"""Inseam: Size Set inseams, Style "Has Inseam", colour x size x inseam variants and the order lines.

Creates a size set, a style with inseam and a Garment Order inside a savepoint, checks the variant codes
(STYLE-KHA-32-30), the variant map and the order line validation, then rolls everything back (nothing is
left on the site). A style without inseam is checked to keep two-part keys with an empty inseam.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_inseam.run
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, nowdate

from velocity_ctp.item_attributes import INSEAM_ATTRIBUTE

SAVEPOINT = "velocity_inseam_test"
SIZE_SET = "ZZ Test Waist 30-32"
STYLE = "ZZTEST5P"


def _checks() -> list[tuple[str, bool, str]]:
	results = []

	def check(label, ok, detail=""):
		results.append((label, bool(ok), str(detail)))

	customer = frappe.get_all("Customer", limit=1, pluck="name")[0]
	frappe.get_doc(
		{
			"doctype": "Size Set",
			"size_set_name": SIZE_SET,
			"is_active": 1,
			"sizes": [{"size": "30"}, {"size": "32"}],
			"inseams": [{"inseam": "30"}, {"inseam": "32"}],
		}
	).insert(ignore_permissions=True)
	values = {
		r.attribute_value for r in frappe.get_doc("Item Attribute", INSEAM_ATTRIBUTE).item_attribute_values
	}
	check("Size Set adds its inseams to the Inseam attribute", {"30", "32"} <= values, sorted(values))

	style = frappe.get_doc(
		{
			"doctype": "Style",
			"style_no": STYLE,
			"style_name": "Test 5-pocket",
			"customer": customer,
			"size_set": SIZE_SET,
			"product_category": frappe.get_all("Product Category", limit=1, pluck="name")[0],
			"has_inseam": 1,
			"colours": [{"colour": "Khaki"}, {"colour": "Black"}],
		}
	).insert(ignore_permissions=True)
	result = style.create_item_variants()
	check("2 colours x 2 sizes x 2 inseams = 8 variants", len(result["created"]) == 8, result["created"])
	check(
		"Variant code is STYLE-COLOUR-SIZE-INSEAM",
		f"{STYLE}-KHA-32-30" in result["created"],
		result["created"],
	)
	style.reload()
	vmap = style.get_variant_map()
	check(
		"Variant map keyed by (colour, size, inseam)",
		vmap.get(("khaki", "32", "30")) == f"{STYLE}-KHA-32-30",
		vmap,
	)
	check("Variants complete", not style.get_missing_combinations())

	def order(items):
		return frappe.get_doc(
			{
				"doctype": "Garment Order",
				"customer": customer,
				"style": STYLE,
				"order_type": "Sample",
				"order_date": nowdate(),
				"ship_date": add_days(nowdate(), 60),
				"excess_percent": 5,
				"items": items,
			}
		)

	go = order(
		[
			{"colour": "Khaki", "size": "32", "inseam": "30", "order_qty": 100, "rate": 5},
			{"colour": "Khaki", "size": "32", "inseam": "32", "order_qty": 60, "rate": 5},
		]
	).insert(ignore_permissions=True)
	check(
		"Order lines get the inseam variants",
		[r.item_code for r in go.items] == [f"{STYLE}-KHA-32-30", f"{STYLE}-KHA-32-32"],
		[r.item_code for r in go.items],
	)
	check("Cutting qty with excess", go.total_cutting_qty == 168, go.total_cutting_qty)

	for label, items in (
		(
			"An inseam style needs an inseam on every line",
			[{"colour": "Khaki", "size": "32", "order_qty": 1}],
		),
		(
			"An inseam outside the size set is refused",
			[{"colour": "Khaki", "size": "32", "inseam": "34", "order_qty": 1}],
		),
		(
			"The same colour, size and inseam twice is refused",
			[{"colour": "Khaki", "size": "32", "inseam": "30", "order_qty": 1}] * 2,
		),
	):
		try:
			order(items).insert(ignore_permissions=True)
			check(label, False, "saved")
		except frappe.ValidationError as e:
			check(label, True, str(e)[:80])
		frappe.message_log = []

	from velocity_ctp.cutting.ledger import piece_key

	check("Piece key has the inseam", piece_key("GO", "Khaki", "32", "30") == ("GO", "khaki", "32", "30"))
	check("Piece key without inseam", piece_key("GO", "Khaki", "M") == ("GO", "khaki", "m", ""))

	plain = frappe.get_all(
		"Style", filters={"has_inseam": 0, "template_item": ("is", "set")}, limit=1, pluck="name"
	)
	if plain:
		keys = list(frappe.get_doc("Style", plain[0]).get_variant_map())
		check(
			"A style without inseam keeps an empty inseam", keys and all(k[2] == "" for k in keys), keys[:3]
		)
	return results


def run() -> dict:
	frappe.db.savepoint(SAVEPOINT)
	try:
		results = _checks()
	finally:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.clear_cache(doctype="Item Attribute")
	for label, ok, detail in results:
		print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
	passed = sum(1 for _l, ok, _d in results if ok)
	print(f"{passed}/{len(results)} passed")
	return {"passed": passed, "total": len(results)}
