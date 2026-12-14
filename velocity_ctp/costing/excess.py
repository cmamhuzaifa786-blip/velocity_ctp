"""Excess control against the Cost Sheet.

The Cost Sheet's Excess % is the allowance the order was costed with. Going above it needs an approver:

- Garment Order: Excess % above the Cost Sheet's (Velocity Costing Approver).
- Material Plan: a fabric Wastage % or an accessory Excess % above the Cost Sheet's (Velocity Costing Approver).
- Cut Receive: fabric used above the Cost Sheet allowance (consumption x (1 + excess) x pieces cut) by more
  than Velocity Settings "Fabric Wastage Alert %" (Velocity Cutting Approver). Up to the alert level it is a
  warning in the timeline. The over-cut check against the cutting quantity stays in the Cut Receive.

Orders without a Cost Sheet (samples) are not checked. An approval is given on the draft with a reason
(over_excess_reason), stored with the approver and the level approved, and written to the timeline; it covers
the document up to that level. The creator cannot approve their own document (Administrator excepted, see
velocity_ctp.approvals). Submitting above the allowance without a covering approval is refused.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, get_fullname, now_datetime

from velocity_ctp.approvals import check_approver, may_approve, note_self_approval

COSTING_APPROVER = "Velocity Costing Approver"
CUTTING_APPROVER = "Velocity Cutting Approver"
APPROVER = {
	"Garment Order": COSTING_APPROVER,
	"Material Plan": COSTING_APPROVER,
	"Cut Receive": CUTTING_APPROVER,
}
EPSILON = 1e-6


def pct(value) -> str:
	return f"{flt(value, 2):g}%"


def cost_sheet_of(garment_order: str | None) -> str | None:
	return frappe.db.get_value("Garment Order", garment_order, "cost_sheet") if garment_order else None


def cost_sheet_excess(cost_sheet: str | None) -> float | None:
	if not cost_sheet:
		return None
	return flt(frappe.db.get_value("Cost Sheet", cost_sheet, "excess_percent"))


# ----------------------------------------------------------------------------------------------
# Status per document
# ----------------------------------------------------------------------------------------------


def _status(allowed, actual, limit, lines, approved, note=None) -> dict:
	exceeded = actual > limit + EPSILON
	return {
		"allowed": flt(allowed, 3),
		"actual": flt(actual, 3),
		"limit": flt(limit, 3),
		"exceeded": exceeded,
		"warning": not exceeded and actual > allowed + EPSILON,
		"lines": lines,
		"approved": exceeded and approved + EPSILON >= actual,
		"approved_percent": flt(approved, 3),
		"note": note,
	}


def order_status(doc) -> dict | None:
	allowed = cost_sheet_excess(doc.get("cost_sheet"))
	if allowed is None:
		return None
	actual = flt(doc.excess_percent)
	lines = []
	if actual > allowed + EPSILON:
		lines.append(
			_("Order Excess {0} is above Cost Sheet {1} Excess {2}.").format(
				pct(actual), frappe.bold(doc.cost_sheet), pct(allowed)
			)
		)
	return _status(allowed, actual, allowed, lines, flt(doc.get("over_excess_approved_percent")))


def plan_status(doc) -> dict | None:
	cost_sheet = cost_sheet_of(doc.garment_order)
	allowed = cost_sheet_excess(cost_sheet)
	if allowed is None:
		return None
	actual, lines = 0.0, []
	for label, table, field in (
		(_("Fabric"), doc.fabrics, "wastage_percent"),
		(_("Accessory"), doc.accessories, "excess_percent"),
	):
		for row in table or []:
			value = flt(row.get(field))
			actual = max(actual, value)
			if value > allowed + EPSILON:
				item = row.get("fabric_item") or row.get("accessory_item")
				lines.append(
					_("{0} row {1} ({2}): {3} {4} is above the Cost Sheet Excess {5}.").format(
						label,
						row.idx,
						item,
						_("Wastage") if field == "wastage_percent" else _("Excess"),
						pct(value),
						pct(allowed),
					)
				)
	return _status(allowed, actual, allowed, lines, flt(doc.get("over_excess_approved_percent")))


def fabric_alert() -> float:
	from velocity_ctp.cutting.settings import get_settings

	return flt(get_settings().fabric_wastage_alert_percent)


class Consumption:
	"""Fabric consumption per piece for (order, fabric, colour): the Cost Sheet's usage, else the Material
	Plan's. Cached per call."""

	def __init__(self):
		self.orders: dict[str, frappe._dict] = {}

	def order(self, garment_order: str) -> frappe._dict:
		if garment_order not in self.orders:
			cost_sheet = cost_sheet_of(garment_order)
			sheet: dict[str, float] = defaultdict(float)
			if cost_sheet:
				for item, usage in frappe.get_all(
					"Cost Sheet Fabric",
					filters={"parent": cost_sheet, "parenttype": "Cost Sheet"},
					fields=["fabric_item", "usage_per_pc"],
					as_list=True,
				):
					sheet[item] += flt(usage)
			plan: dict[tuple, float] = {}
			for item, colour, usage in frappe.db.sql(
				"""select f.fabric_item, f.colour, f.consumption_per_pc from `tabMaterial Plan Fabric` f
				join `tabMaterial Plan` p on p.name = f.parent
				where p.garment_order = %s and p.docstatus = 1""",
				garment_order,
			):
				plan[(item, colour)] = plan.get((item, colour), 0) + flt(usage)
				plan.setdefault((item, None), flt(usage))
			self.orders[garment_order] = frappe._dict(
				cost_sheet=cost_sheet, excess=cost_sheet_excess(cost_sheet), sheet=sheet, plan=plan
			)
		return self.orders[garment_order]

	def allowance_per_pc(self, garment_order: str, item: str, colour: str | None) -> float | None:
		info = self.order(garment_order)
		if not info.cost_sheet:
			return None
		usage = info.sheet.get(item) or info.plan.get((item, colour)) or info.plan.get((item, None))
		if not usage:
			return None
		return usage * (1 + flt(info.excess) / 100)


def fabric_usage(pieces, fabric, consumption: Consumption | None = None) -> dict[tuple, dict]:
	"""{(garment_order, fabric_item): {"allowed", "used", "pieces"}} for Cut Receive rows.

	A marker's fabric is shared between its orders by pieces cut; orders without a Cost Sheet are left out.
	"""
	consumption = consumption or Consumption()
	marker_fabric: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
	for f in fabric:
		marker_fabric[f.get("cutting_marker")][f.get("fabric_item")] += flt(f.get("used_qty"))
	marker_pieces: dict[str, int] = defaultdict(int)
	for p in pieces:
		marker_pieces[p.get("cutting_marker")] += cint(p.get("cut_qty"))
	result: dict[tuple, dict] = defaultdict(lambda: {"allowed": 0.0, "used": 0.0, "pieces": 0})
	for p in pieces:
		marker, cut = p.get("cutting_marker"), cint(p.get("cut_qty"))
		if not cut:
			continue
		for item, used in marker_fabric.get(marker, {}).items():
			per_pc = consumption.allowance_per_pc(p.get("garment_order"), item, p.get("colour"))
			if per_pc is None:
				continue
			row = result[(p.get("garment_order"), item)]
			row["allowed"] += cut * per_pc
			row["used"] += used * cut / marker_pieces[marker] if marker_pieces[marker] else 0
			row["pieces"] += cut
	return result


def cut_status(doc) -> dict | None:
	usage = fabric_usage(doc.pieces or [], doc.fabric or [])
	if not usage:
		return None
	per_item: dict[str, dict[str, float]] = defaultdict(lambda: {"allowed": 0.0, "used": 0.0})
	for (_order, item), values in usage.items():
		per_item[item]["allowed"] += values["allowed"]
		per_item[item]["used"] += values["used"]
	alert = fabric_alert()
	actual, lines = 0.0, []
	for item, v in per_item.items():
		if not v["allowed"]:
			continue
		over = (v["used"] - v["allowed"]) / v["allowed"] * 100
		actual = max(actual, over)
		if over > EPSILON:
			lines.append(
				_("{0}: used {1} m against the Cost Sheet allowance of {2} m ({3} over).").format(
					item, flt(v["used"], 2), flt(v["allowed"], 2), pct(over)
				)
			)
	return _status(
		0,
		actual,
		alert,
		lines,
		flt(doc.get("over_excess_approved_percent")),
		note=_("Fabric Wastage Alert {0}").format(pct(alert)),
	)


STATUS = {"Garment Order": order_status, "Material Plan": plan_status, "Cut Receive": cut_status}


def status_of(doc) -> dict | None:
	return STATUS[doc.doctype](doc)


# ----------------------------------------------------------------------------------------------
# Enforcement and approval
# ----------------------------------------------------------------------------------------------


def set_onload(doc) -> None:
	"""Form status for the excess banner and the Approve Excess button."""
	status = status_of(doc) if not doc.is_new() else None
	if status:
		status["can_approve"] = bool(
			doc.docstatus == 0
			and status["exceeded"]
			and not status["approved"]
			and APPROVER[doc.doctype] in frappe.get_roles()
			and may_approve(doc)
		)
		status["approver_role"] = APPROVER[doc.doctype]
	doc.set_onload("excess", status)


def enforce(doc) -> None:
	"""before_submit: refuse an excess that is not approved; record a warning when within the alert level."""
	status = status_of(doc)
	if not status:
		return
	if status["exceeded"] and not status["approved"]:
		frappe.throw(
			"<br>".join(status["lines"])
			+ "<br>"
			+ _("A {0} must approve this with a reason (Approve Excess) before it can be submitted.").format(
				APPROVER[doc.doctype]
			),
			title=_("Excess Needs Approval"),
		)
	if status["warning"] and status["lines"]:
		message = "<br>".join(status["lines"])
		doc.add_comment("Comment", _("Excess warning: {0}").format(message))
		frappe.msgprint(message, title=_("Above the Cost Sheet Allowance"), indicator="orange")


@frappe.whitelist(methods=["POST"])
def approve_excess(doctype: str, name: str, reason: str) -> dict:
	if doctype not in APPROVER:
		frappe.throw(_("Excess approval is not used for {0}.").format(doctype))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	role = APPROVER[doctype]
	if role not in frappe.get_roles():
		frappe.throw(_("Only a {0} can approve this excess.").format(role), frappe.PermissionError)
	if doc.docstatus != 0:
		frappe.throw(_("Only a draft can be approved. Amend it first."))
	check_approver(doc)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Please enter the reason for the excess."))
	status = status_of(doc)
	if not status or not status["exceeded"]:
		frappe.throw(_("{0} {1} is within the Cost Sheet allowance.").format(_(doctype), frappe.bold(name)))
	user = frappe.session.user
	doc.db_set(
		{
			"over_excess_reason": reason,
			"over_excess_approved_by": user,
			"over_excess_approved_on": now_datetime(),
			"over_excess_approved_percent": status["actual"],
		}
	)
	doc.add_comment(
		"Info",
		_("Excess approved by {0} up to {1}: {2} Reason: {3}").format(
			get_fullname(user),
			pct(status["actual"]),
			" ".join(status["lines"]),
			frappe.utils.escape_html(reason),
		),
	)
	note_self_approval(doc)
	return {"approved_percent": status["actual"]}


# ----------------------------------------------------------------------------------------------
# Garment Order: Budget panel
# ----------------------------------------------------------------------------------------------


@frappe.whitelist()
def get_budget(garment_order: str) -> dict:
	"""Excess allowed (Cost Sheet) vs planned vs actual cut, and fabric allowed vs used."""
	from velocity_ctp.cutting import ledger

	go = frappe.get_doc("Garment Order", garment_order)
	go.check_permission("read")
	allowed = cost_sheet_excess(go.cost_sheet)
	plan_name = frappe.db.get_value(
		"Material Plan", {"garment_order": garment_order, "docstatus": ("<", 2)}, "name"
	)
	plan = frappe.get_doc("Material Plan", plan_name) if plan_name else None
	cut = sum(v["cut"] for v in ledger.cut_quantities([garment_order]).values())
	order_qty = cint(go.total_order_qty)
	excess = [
		{"label": _("Allowed (Cost Sheet {0})").format(go.cost_sheet or "-"), "value": allowed},
		{
			"label": _("Planned on the order"),
			"value": flt(go.excess_percent),
			"over": allowed is not None and flt(go.excess_percent) > allowed + EPSILON,
			"approved": go.over_excess_approved_by,
		},
	]
	if plan:
		for label, values in (
			(_("Planned fabric wastage (Material Plan, max)"), [r.wastage_percent for r in plan.fabrics]),
			(
				_("Planned accessory excess (Material Plan, max)"),
				[r.excess_percent for r in plan.accessories],
			),
		):
			if values:
				top = max(flt(v) for v in values)
				excess.append(
					{
						"label": label,
						"value": top,
						"over": allowed is not None and top > allowed + EPSILON,
						"approved": plan.get("over_excess_approved_by"),
					}
				)
	actual = flt((cut - order_qty) / order_qty * 100, 2) if order_qty and cut else None
	excess.append(
		{
			"label": _("Actual cut ({0} pcs cut for {1} ordered)").format(cut, order_qty),
			"value": actual,
			"over": allowed is not None and actual is not None and actual > allowed + EPSILON,
		}
	)

	fabric = []
	if go.cost_sheet:
		receipts = frappe.get_all(
			"Cut Receive Piece",
			filters={"garment_order": garment_order, "parenttype": "Cut Receive", "docstatus": 1},
			pluck="parent",
			distinct=True,
		)
		pieces = frappe.get_all(
			"Cut Receive Piece",
			filters={"parent": ("in", receipts or [""]), "parenttype": "Cut Receive"},
			fields=["cutting_marker", "garment_order", "colour", "cut_qty"],
		)
		rows = frappe.get_all(
			"Cut Receive Fabric",
			filters={"parent": ("in", receipts or [""]), "parenttype": "Cut Receive"},
			fields=["cutting_marker", "fabric_item", "used_qty"],
		)
		alert = fabric_alert()
		for (order, item), v in sorted(fabric_usage(pieces, rows).items()):
			if order != garment_order:
				continue
			over = (v["used"] - v["allowed"]) / v["allowed"] * 100 if v["allowed"] else 0
			fabric.append(
				{
					"fabric_item": item,
					"pieces": v["pieces"],
					"allowed": flt(v["allowed"], 2),
					"used": flt(v["used"], 2),
					"over_percent": flt(over, 2),
					"level": "red" if over > alert + EPSILON else "orange" if over > EPSILON else "green",
				}
			)
	return {"cost_sheet": go.cost_sheet, "allowed": allowed, "excess": excess, "fabric": fabric}
