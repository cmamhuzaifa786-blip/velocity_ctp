"""Cutting Request: a standard Material Request (Material Transfer, Fabric Store -> Cutting WIP) with the
custom fields cutting_order and job_map. It is made from a Cutting Order ("Create > Cutting Request") and
approved through the Material Request workflow by a Velocity Cutting Approver (not the person who made it).
The Fabric Issue is made against the approved request; ERPNext keeps its transferred quantity and %.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt


def validate_cutting_request(doc, method=None) -> None:
	"""Material Request validate hook."""
	if not doc.get("cutting_order"):
		return
	if doc.material_request_type != "Material Transfer":
		frappe.throw(_("A Cutting Request is a Material Transfer request."))
	co = frappe.db.get_value(
		"Cutting Order", doc.cutting_order, ["docstatus", "status", "job_map"], as_dict=True
	)
	if not co or co.docstatus != 1:
		frappe.throw(_("Cutting Order {0} must be submitted.").format(frappe.bold(doc.cutting_order)))
	if doc.docstatus == 0 and co.status not in ("Open", "Partly Cut"):
		frappe.throw(
			_("Cutting Order {0} is {1}; fabric can only be requested for an open one.").format(
				frappe.bold(doc.cutting_order), _(co.status)
			)
		)
	doc.job_map = co.job_map


# ----------------------------------------------------------------------------------------------
# Planned fabric and requests above it
# ----------------------------------------------------------------------------------------------

PENDING_CUTTING = "Pending Cutting Approval"
APPROVED = "Approved"
CUTTING_APPROVER = "Velocity Cutting Approver"


def plan_requirement(cutting_order) -> dict[str, float]:
	"""{fabric item: metres} for the pieces of a Cutting Order: the Material Plan (consumption x (1 + wastage)
	x pieces), or the Cost Sheet allowance (usage x (1 + excess) x pieces) for an order without a plan."""
	need: dict[str, float] = defaultdict(float)
	pieces: dict[tuple[str, str], int] = defaultdict(int)
	for row in cutting_order.items:
		pieces[(row.garment_order, (row.colour or "").lower())] += cint(row.qty)
	for order in sorted({o for o, _c in pieces}):
		order_pieces = {c: q for (o, c), q in pieces.items() if o == order}
		plan = frappe.db.get_value("Material Plan", {"garment_order": order, "docstatus": 1}, "name")
		if plan:
			for f in frappe.get_all(
				"Material Plan Fabric",
				filters={"parent": plan, "parenttype": "Material Plan"},
				fields=["fabric_item", "colour", "consumption_per_pc", "wastage_percent"],
			):
				qty = sum(q for c, q in order_pieces.items() if not f.colour or c == f.colour.lower())
				need[f.fabric_item] += qty * flt(f.consumption_per_pc) * (1 + flt(f.wastage_percent) / 100)
			continue
		cost_sheet = frappe.db.get_value("Garment Order", order, "cost_sheet")
		if not cost_sheet:
			continue
		excess = flt(frappe.db.get_value("Cost Sheet", cost_sheet, "excess_percent"))
		for item, usage in frappe.get_all(
			"Cost Sheet Fabric",
			filters={"parent": cost_sheet, "parenttype": "Cost Sheet"},
			fields=["fabric_item", "usage_per_pc"],
			as_list=True,
		):
			need[item] += sum(order_pieces.values()) * flt(usage) * (1 + excess / 100)
	return need


def planned_for_request(doc) -> dict[str, float]:
	"""What this request may ask for per fabric: the plan less what the other requests of the order asked."""
	from velocity_ctp.velocity_ctp.doctype.cutting_order.cutting_order import requested_fabric

	plan = plan_requirement(frappe.get_doc("Cutting Order", doc.cutting_order))
	others = requested_fabric(doc.cutting_order, exclude=doc.name if not doc.is_new() else None)
	return {item: max(flt(qty - others.get(item, 0), 3), 0) for item, qty in plan.items()}


def over_plan(doc) -> list[str]:
	"""Rows requested above the plan by more than Velocity Settings "Fabric Wastage Alert %"."""
	from velocity_ctp.costing.excess import fabric_alert

	alert = fabric_alert()
	lines = []
	for row in doc.items:
		planned = flt(row.get("planned_qty"))
		if flt(row.qty) > planned * (1 + alert / 100) + 1e-6:
			over = (flt(row.qty) - planned) / planned * 100 if planned else None
			lines.append(
				_("Row {0} {1}: requested {2} against {3} planned ({4}).").format(
					row.idx,
					row.item_code,
					flt(row.qty, 2),
					flt(planned, 2),
					_("{0}% over").format(flt(over, 1)) if over is not None else _("nothing left to request"),
				)
			)
	return lines


def set_planned(doc, method=None) -> None:
	"""Material Request validate: planned fabric per row of a Cutting Request, and the reason rule on approval."""
	if not doc.get("cutting_order"):
		return
	if doc.docstatus == 0 or doc.is_new():
		planned = planned_for_request(doc)
		for row in doc.items:
			row.planned_qty = planned.get(row.item_code, 0)
	before = doc.get_doc_before_save()
	old, new = (before.get("workflow_state") if before else None), doc.get("workflow_state")
	if old == new:
		return
	if new == PENDING_CUTTING:
		doc.over_request_reason = None  # a new round of approval needs its own reason
	elif old == PENDING_CUTTING and new == APPROVED:
		lines = over_plan(doc)
		if not lines:
			return
		reason = (doc.get("over_request_reason") or "").strip()
		if not reason:
			frappe.throw(
				"<br>".join(lines) + "<br>" + _("Enter the reason for approving more fabric than planned."),
				title=_("Reason Required"),
			)
		doc.add_comment(
			"Comment",
			_("Approved above the plan by {0}: {1} Reason: {2}").format(
				frappe.utils.get_fullname(frappe.session.user),
				" ".join(lines),
				frappe.utils.escape_html(reason),
			),
		)


@frappe.whitelist(methods=["POST"])
def set_over_request_reason(material_request: str, reason: str) -> None:
	"""Store the approver's reason before the Approve action (the action reloads the document)."""
	doc = frappe.get_doc("Material Request", material_request)
	doc.check_permission("read")
	if not doc.get("cutting_order") or doc.workflow_state != PENDING_CUTTING:
		frappe.throw(
			_("{0} is not a Cutting Request waiting for approval.").format(frappe.bold(material_request))
		)
	if CUTTING_APPROVER not in frappe.get_roles():
		frappe.throw(_("Only a {0} can approve it.").format(CUTTING_APPROVER), frappe.PermissionError)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Please enter the reason."), title=_("Reason Required"))
	doc.db_set("over_request_reason", reason, update_modified=False)


@frappe.whitelist()
def get_over_plan(material_request: str) -> dict:
	"""Rows above the plan (for the approver's warning)."""
	from velocity_ctp.costing.excess import fabric_alert

	doc = frappe.get_doc("Material Request", material_request)
	doc.check_permission("read")
	return {"lines": over_plan(doc) if doc.get("cutting_order") else [], "alert": fabric_alert()}


def backfill_planned() -> int:
	"""Planned fabric on Cutting Requests made before it was stored: the plan less what the earlier
	requests of the same order asked for."""
	names = frappe.get_all(
		"Material Request",
		filters={"cutting_order": ("is", "set"), "docstatus": ("<", 2)},
		fields=["name", "cutting_order", "status"],
		order_by="creation asc",
	)
	left: dict[str, dict[str, float]] = {}
	for row in names:
		if row.cutting_order not in left:
			left[row.cutting_order] = plan_requirement(frappe.get_doc("Cutting Order", row.cutting_order))
		remaining = left[row.cutting_order]
		doc = frappe.get_doc("Material Request", row.name)
		for item in doc.items:
			frappe.db.set_value(
				"Material Request Item",
				item.name,
				"planned_qty",
				max(flt(remaining.get(item.item_code, 0), 3), 0),
				update_modified=False,
			)
		if row.status != "Stopped":
			for item in doc.items:
				remaining[item.item_code] = remaining.get(item.item_code, 0) - flt(item.stock_qty)
	return len(names)
