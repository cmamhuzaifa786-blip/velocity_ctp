"""Purchase gate entries: Gate Inward (type Purchase) -> Purchase Receipt (GRN) -> Purchase Invoice.

- A Purchase-type Gate Inward is made against one submitted Purchase Order. The supplier comes from the PO and
  every row is a PO row (Gate Inward Item.purchase_order_item), capped at what is still pending at the gate.
- Pending at the gate for a PO row = ordered qty - qty on other submitted Purchase Gate Inwards - qty received
  on Purchase Receipts that are not linked to a Gate Inward.
- The Purchase Receipt is made from the Gate Inward (ERPNext's standard PO -> PR mapping, limited to the gate
  rows) and keeps the link in Purchase Receipt.gate_inward. A receipt linked to a Gate Inward cannot take more
  of a row than came in at the gate. The Purchase Invoice is then made from the receipt as usual.
- Gate Inward Item.received_qty and Gate Inward.per_received follow the submitted Purchase Receipts.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt

PURCHASE = "Purchase"
EPS = 1e-9


def qty_text(value) -> str:
	return f"{flt(value, 3):g}"


def _sum_by_po_row(query: str, values: dict) -> dict[str, float]:
	return {r[0]: flt(r[1]) for r in frappe.db.sql(query, values)}


def gated_qty(po_rows: list[str], exclude_inward: str | None = None) -> dict[str, float]:
	"""Qty per PO row on submitted Purchase Gate Inwards."""
	if not po_rows:
		return {}
	return _sum_by_po_row(
		"""select gii.purchase_order_item, sum(gii.qty)
		from `tabGate Inward Item` gii join `tabGate Inward` gi on gi.name = gii.parent
		where gi.docstatus = 1 and gi.gate_pass_type = 'Purchase' and gi.name != %(exclude)s
			and gii.purchase_order_item in %(rows)s
		group by gii.purchase_order_item""",
		{"rows": po_rows, "exclude": exclude_inward or ""},
	)


def received_without_gate(po_rows: list[str]) -> dict[str, float]:
	"""Qty per PO row received on submitted Purchase Receipts that are not linked to a Gate Inward."""
	if not po_rows:
		return {}
	return _sum_by_po_row(
		"""select pri.purchase_order_item, sum(pri.received_qty)
		from `tabPurchase Receipt Item` pri join `tabPurchase Receipt` pr on pr.name = pri.parent
		where pr.docstatus = 1 and pr.is_return = 0 and ifnull(pr.gate_inward, '') = ''
			and pri.purchase_order_item in %(rows)s
		group by pri.purchase_order_item""",
		{"rows": po_rows},
	)


def received_on_receipts(gate_inward: str, exclude_receipt: str | None = None) -> dict[str, float]:
	"""Qty per PO row on submitted Purchase Receipts linked to the Gate Inward."""
	return _sum_by_po_row(
		"""select pri.purchase_order_item, sum(pri.received_qty)
		from `tabPurchase Receipt Item` pri join `tabPurchase Receipt` pr on pr.name = pri.parent
		where pr.docstatus = 1 and pr.is_return = 0 and pr.gate_inward = %(gi)s and pr.name != %(exclude)s
		group by pri.purchase_order_item""",
		{"gi": gate_inward, "exclude": exclude_receipt or ""},
	)


def pending_rows(purchase_order: str, exclude_inward: str | None = None) -> list[frappe._dict]:
	rows = frappe.get_all(
		"Purchase Order Item",
		filters={"parent": purchase_order, "parenttype": "Purchase Order"},
		fields=["name", "item_code", "item_name", "uom", "qty"],
		order_by="idx",
	)
	names = [r.name for r in rows]
	gated = gated_qty(names, exclude_inward)
	direct = received_without_gate(names)
	for r in rows:
		r.pending = flt(r.qty) - gated.get(r.name, 0) - direct.get(r.name, 0)
	return rows


def check_purchase_order(purchase_order: str, company: str | None = None) -> frappe._dict:
	po = frappe.db.get_value(
		"Purchase Order", purchase_order, ["docstatus", "status", "supplier", "company"], as_dict=True
	)
	if not po or po.docstatus != 1:
		frappe.throw(_("Purchase Order {0} is not submitted.").format(frappe.bold(purchase_order)))
	if po.status in ("Closed", "On Hold"):
		frappe.throw(_("Purchase Order {0} is {1}.").format(frappe.bold(purchase_order), _(po.status)))
	if company and po.company != company:
		frappe.throw(_("Purchase Order {0} belongs to {1}.").format(frappe.bold(purchase_order), po.company))
	return po


def validate_purchase_inward(doc) -> None:
	"""Gate Inward.validate: Purchase type rows are rows of the Purchase Order, at most what is pending."""
	if doc.gate_pass_type != PURCHASE:
		doc.purchase_order = None
		for row in doc.items:
			row.purchase_order_item = None
		return
	if not doc.purchase_order:
		frappe.throw(_("Select the Purchase Order the goods are delivered against."))
	po = check_purchase_order(doc.purchase_order, doc.company)
	doc.party_type, doc.party = "Supplier", po.supplier
	doc.reference_doctype, doc.reference_name = "Purchase Order", doc.purchase_order
	doc.against_gate_outward = None

	pending = {r.name: r for r in pending_rows(doc.purchase_order, exclude_inward=doc.name)}
	entered: dict[str, float] = defaultdict(float)
	for row in doc.items:
		if row.return_against:
			frappe.throw(
				_("Row {0}: a Purchase gate entry cannot bring back returnable items.").format(row.idx)
			)
		if not row.purchase_order_item and row.item_code:
			# a row typed by hand: the first PO row of that item with something still pending
			match = next(
				(
					r
					for r in pending.values()
					if r.item_code == row.item_code and r.pending - entered[r.name] > EPS
				),
				None,
			)
			row.purchase_order_item = match.name if match else None
		src = pending.get(row.purchase_order_item)
		if not src:
			frappe.throw(
				_("Row {0}: {1} is not pending on Purchase Order {2}.").format(
					row.idx, frappe.bold(row.item_code or row.description), doc.purchase_order
				)
			)
		row.item_code, row.uom = src.item_code, src.uom
		row.description = row.description or src.item_name
		entered[src.name] += flt(row.qty)

	for name, qty in entered.items():
		src = pending[name]
		if qty > src.pending + EPS:
			frappe.throw(
				_("{0}: {1} is pending on {2}; {3} is entered.").format(
					frappe.bold(src.item_code),
					qty_text(max(src.pending, 0)),
					doc.purchase_order,
					qty_text(qty),
				),
				title=_("More Than Pending"),
			)


@frappe.whitelist()
def get_purchase_order_items(purchase_order: str, gate_inward: str | None = None) -> dict:
	"""Supplier and pending rows of a Purchase Order, to fill a Purchase Gate Inward."""
	frappe.has_permission("Gate Inward", "read", throw=True)
	po = check_purchase_order(purchase_order)
	items = [
		{
			"item_code": r.item_code,
			"description": r.item_name,
			"uom": r.uom,
			"qty": flt(r.pending, 3),
			"purchase_order_item": r.name,
		}
		for r in pending_rows(purchase_order, exclude_inward=gate_inward)
		if r.pending > EPS
	]
	return {"supplier": po.supplier, "items": items}


def refresh_gate_received(gate_inward: str | None) -> None:
	"""Received on GRN per Gate Inward row and % received on the Gate Inward."""
	if not gate_inward:
		return
	rows = frappe.get_all(
		"Gate Inward Item",
		filters={"parent": gate_inward, "parenttype": "Gate Inward"},
		fields=["name", "qty", "purchase_order_item"],
		order_by="idx",
	)
	left = received_on_receipts(gate_inward)
	total = done = 0.0
	for row in rows:
		take = min(flt(row.qty), max(left.get(row.purchase_order_item, 0), 0))
		left[row.purchase_order_item] = left.get(row.purchase_order_item, 0) - take
		frappe.db.set_value("Gate Inward Item", row.name, "received_qty", take, update_modified=False)
		total += flt(row.qty)
		done += take
	frappe.db.set_value(
		"Gate Inward",
		gate_inward,
		"per_received",
		flt(done / total * 100, 2) if total else 0,
		update_modified=False,
	)


@frappe.whitelist()
def make_purchase_receipt(source_name: str, target_doc=None):
	"""Purchase Receipt for what came in on a Purchase Gate Inward and is not on a receipt yet."""
	from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt as from_order

	gi = frappe.get_doc("Gate Inward", source_name)
	gi.check_permission("read")
	if gi.docstatus != 1 or gi.gate_pass_type != PURCHASE or not gi.purchase_order:
		frappe.throw(_("A Purchase Receipt can be made only from a submitted Purchase gate entry."))

	left: dict[str, float] = defaultdict(float)
	for row in gi.items:
		left[row.purchase_order_item] += flt(row.qty)
	for po_row, qty in received_on_receipts(gi.name).items():
		left[po_row] -= qty
	left = {k: v for k, v in left.items() if v > EPS}
	if not left:
		frappe.throw(_("Everything on {0} is already on Purchase Receipts.").format(gi.name))

	pr = from_order(gi.purchase_order)
	rows = []
	for row in pr.items:
		qty = left.get(row.purchase_order_item)
		if not qty:
			continue
		qty = min(qty, flt(row.qty)) if flt(row.qty) > 0 else qty
		row.qty = row.received_qty = qty
		row.rejected_qty = 0
		row.stock_qty = row.received_stock_qty = qty * flt(row.conversion_factor or 1)
		rows.append(row)
	if not rows:
		frappe.throw(
			_("Purchase Order {0} has nothing left to receive for {1}.").format(gi.purchase_order, gi.name)
		)
	pr.set("items", rows)
	for idx, row in enumerate(pr.items, 1):
		row.idx = idx
	pr.gate_inward = gi.name
	if gi.delivery_challan_no:
		pr.supplier_challan_no = gi.delivery_challan_no
	pr.run_method("calculate_taxes_and_totals")
	return pr


# ------------------------------------------------------------------ Purchase Receipt hooks


def validate_receipt(doc) -> None:
	"""Purchase Receipt.validate: a receipt linked to a Gate Inward takes only what came in at the gate."""
	if not doc.get("gate_inward") or doc.is_return:
		return
	gi = frappe.db.get_value(
		"Gate Inward",
		doc.gate_inward,
		["docstatus", "gate_pass_type", "party", "purchase_order"],
		as_dict=True,
	)
	if not gi or gi.docstatus != 1 or gi.gate_pass_type != PURCHASE:
		frappe.throw(_("Gate Inward {0} is not a submitted Purchase gate entry.").format(doc.gate_inward))
	if gi.party != doc.supplier:
		frappe.throw(
			_("Gate Inward {0} is for {1}, not {2}.").format(doc.gate_inward, gi.party, doc.supplier)
		)

	at_gate: dict[str, float] = defaultdict(float)
	for row in frappe.get_all(
		"Gate Inward Item",
		filters={"parent": doc.gate_inward, "parenttype": "Gate Inward"},
		fields=["purchase_order_item", "qty"],
	):
		at_gate[row.purchase_order_item] += flt(row.qty)
	others = received_on_receipts(doc.gate_inward, exclude_receipt=doc.name)

	entered: dict[str, float] = defaultdict(float)
	item_of: dict[str, str] = {}
	for row in doc.items:
		if row.get("purchase_order_item") not in at_gate:
			frappe.throw(
				_("Row {0}: {1} did not come in on Gate Inward {2}.").format(
					row.idx, frappe.bold(row.item_code), doc.gate_inward
				)
			)
		entered[row.purchase_order_item] += flt(row.received_qty) or (flt(row.qty) + flt(row.rejected_qty))
		item_of[row.purchase_order_item] = row.item_code
	for po_row, qty in entered.items():
		left = at_gate[po_row] - others.get(po_row, 0)
		if qty > left + EPS:
			frappe.throw(
				_("{0}: {1} is left on Gate Inward {2}; {3} is entered.").format(
					frappe.bold(item_of[po_row]), qty_text(max(left, 0)), doc.gate_inward, qty_text(qty)
				),
				title=_("More Than Came In"),
			)


def update_gate_on_receipt(doc) -> None:
	"""Purchase Receipt on_submit / on_cancel."""
	if doc.get("gate_inward") and not doc.is_return:
		refresh_gate_received(doc.gate_inward)


# ------------------------------------------------------------------ dashboards


def purchase_order_dashboard(data):
	"""Purchase Order connections: the Gate Inwards made against it."""
	data.setdefault("non_standard_fieldnames", {})["Gate Inward"] = "purchase_order"
	data.setdefault("transactions", []).append({"label": _("Gate"), "items": ["Gate Inward"]})
	return data
