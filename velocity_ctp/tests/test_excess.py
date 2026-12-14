"""Excess control against the Cost Sheet, rolled back afterwards.

- Garment Order with Excess 20% against a Cost Sheet at 10%: submit refused, the creator cannot approve it,
  a Velocity Costing Approver approves it with a reason (timeline), then it submits.
- Material Plan with fabric wastage above the Cost Sheet excess: submit refused.
- Cut Receive above the cutting quantity + 2% tolerance: refused (existing over-cut check).
- Cut Receive using fabric 20% above the Cost Sheet allowance: refused, approved by a Velocity Cutting
  Approver, then accepted; 3% over (alert level 5%) is only a warning in the timeline.
- Garment Order Budget panel: allowed, planned and actual excess, fabric allowed vs used.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_excess.run
Keep the Cost Sheet, Garment Order and draft Material Plan to look at (the Cut Receive cases are always
rolled back):  bench --site velocity.local execute velocity_ctp.tests.test_excess.run --kwargs "{'keep': 1}"
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, cint, flt, nowdate

from velocity_ctp.costing import excess
from velocity_ctp.cutting import ledger

SAVEPOINT = "velocity_excess_test"
CUT_SAVEPOINT = "velocity_excess_cut_test"
MAKER = "excess.maker@example.com"
APPROVER = "excess.approver@example.com"
CUTTING = "excess.cutting@example.com"
SOURCE_ORDER = "STJ-0001/26"  # Cost Sheet CS-26-00003, cut on CR-00002
SOURCE_CUT = "CR-00004"
documents: list[tuple[str, str, str]] = []  # STJ-0006/26, Cost Sheet CS-26-00003, one marker of FAB-DNM-12OZ


def _user(email: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		)
		user.flags.ignore_permissions = True
		user.insert()
		user.add_roles(*roles)
	return email


def _refused(fn, text: str | None = None) -> tuple[bool, str]:
	try:
		fn()
		return False, "allowed"
	except (frappe.ValidationError, frappe.PermissionError) as e:
		frappe.clear_messages()
		return (text in str(e) if text else True), str(e)[:160]


def _comments(doctype: str, name: str, like: str) -> list[str]:
	return frappe.get_all(
		"Comment",
		filters={"reference_doctype": doctype, "reference_name": name, "content": ("like", f"%{like}%")},
		pluck="content",
	)


def _cost_sheet(source: str, excess_percent: float) -> str:
	"""A new approved Cost Sheet like the source, at this Excess % (made by MAKER, approved by APPROVER)."""
	from velocity_ctp.velocity_ctp.doctype.cost_sheet import cost_sheet as cs_api

	frappe.set_user(MAKER)
	doc = frappe.copy_doc(frappe.get_doc("Cost Sheet", source))
	doc.update(
		{
			"status": "Draft",
			"base_cost_sheet": None,
			"revision_no": 0,
			"revision_reason": None,
			"excess_percent": excess_percent,
			"costs": [],
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	frappe.set_user("Administrator")
	cs_api.submit_for_approval(doc.name)
	frappe.set_user(APPROVER)
	cs_api.approve(doc.name)
	return doc.name


def _checks(keep: bool = False) -> list[tuple[str, bool, str]]:
	results = []

	def check(label, ok, detail=""):
		results.append((label, bool(ok), str(detail)))

	_user(MAKER, ["Velocity Merchandiser", "Velocity Costing", "Stock User"])
	_user(APPROVER, ["Velocity Costing Approver"])
	_user(CUTTING, ["Velocity Cutting Approver"])
	settings = frappe.get_cached_doc("Velocity Settings")
	check(
		"Settings: over-cut tolerance 2%, fabric wastage alert 5%",
		flt(settings.cut_over_tolerance_percent) == 2 and flt(settings.fabric_wastage_alert_percent) == 5,
		(settings.cut_over_tolerance_percent, settings.fabric_wastage_alert_percent),
	)

	source = frappe.get_doc("Garment Order", SOURCE_ORDER)
	cost_sheet = _cost_sheet(source.cost_sheet, 10)
	documents.append(("Cost Sheet", cost_sheet, "Excess 10%, approved"))

	# --- Garment Order ----------------------------------------------------------------------
	frappe.set_user(MAKER)
	go = frappe.copy_doc(source)
	go.update(
		{
			"cost_sheet": cost_sheet,
			"excess_percent": 20,
			"buyer_po_no": "EXCESS-TEST-1",
			"order_date": nowdate(),
			"ship_date": add_days(nowdate(), 60),
			"sales_order": None,
		}
	)
	go.flags.ignore_permissions = True
	go.insert()
	status = excess.order_status(go)
	check("Order excess 20% against Cost Sheet 10% is above the allowance", status["exceeded"], status)
	go.flags.ignore_permissions = True
	refused, msg = _refused(go.submit, "must approve this with a reason")
	check("Garment Order submit refused without approval", refused, msg)
	refused, msg = _refused(lambda: excess.approve_excess("Garment Order", go.name, "test"))
	check("The creator cannot approve the excess", refused, msg)

	frappe.set_user(APPROVER)
	refused, msg = _refused(lambda: excess.approve_excess("Garment Order", go.name, " "))
	check("Approval needs a reason", refused, msg)
	excess.approve_excess("Garment Order", go.name, "Buyer asked for 20% extra for shade bands")
	go.reload()
	check(
		"Costing approver approves with a reason",
		go.over_excess_approved_by == APPROVER
		and flt(go.over_excess_approved_percent) == 20
		and go.over_excess_reason.startswith("Buyer asked"),
		(go.over_excess_approved_by, go.over_excess_approved_percent),
	)
	check(
		"Approval recorded in the timeline",
		_comments("Garment Order", go.name, "Excess approved by"),
		go.name,
	)
	frappe.set_user(MAKER)
	go.flags.ignore_permissions = True
	go.submit()
	check("Garment Order submits after approval", go.docstatus == 1, go.docstatus)
	documents.append(
		("Garment Order", go.name, "Excess 20% vs 10%: refused, approved with a reason, submitted")
	)

	sample = frappe.copy_doc(source)
	sample.update(
		{"cost_sheet": None, "order_type": "Sample", "excess_percent": 30, "buyer_po_no": "EXCESS-TEST-2"}
	)
	check("An order without a Cost Sheet is not checked", excess.order_status(sample) is None)

	# --- Material Plan ----------------------------------------------------------------------
	colour = go.items[0].colour
	fabric = frappe.get_all("Cost Sheet Fabric", filters={"parent": cost_sheet}, pluck="fabric_item")[0]
	plan = frappe.get_doc(
		{
			"doctype": "Material Plan",
			"garment_order": go.name,
			"planning_date": nowdate(),
			"fabrics": [
				{"fabric_item": fabric, "colour": colour, "consumption_per_pc": 0.8, "wastage_percent": 15}
			],
		}
	)
	plan.flags.ignore_permissions = True
	plan.insert()
	plan.flags.ignore_permissions = True
	refused, msg = _refused(plan.submit, "must approve this with a reason")
	check("Material Plan wastage 15% above the Cost Sheet 10%: submit refused", refused, msg)
	if keep:
		documents.append(("Material Plan", plan.name, "Draft, fabric wastage 15% vs 10%: submit is refused"))
	else:
		plan.reload()
		plan.fabrics[0].wastage_percent = 10
		plan.flags.ignore_permissions = True
		plan.save()
		plan.submit()
		check("Material Plan within the allowance submits", plan.docstatus == 1)

	# The Cut Receive cases use in-memory or forced drafts: always rolled back.
	frappe.db.savepoint(CUT_SAVEPOINT)
	try:
		cut_checks(check)
	finally:
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point=CUT_SAVEPOINT)

	# --- Budget panel ----------------------------------------------------------------------
	frappe.set_user("Administrator")
	budget = excess.get_budget(go.name)
	check(
		"Budget: allowed 10%, planned 20% (approved)",
		budget["allowed"] == 10
		and any(r["value"] == 20 and r.get("over") and r.get("approved") for r in budget["excess"]),
		budget["excess"],
	)
	cut_budget = excess.get_budget(SOURCE_ORDER)
	check(
		"Budget: fabric allowed vs used for a cut order",
		cut_budget["fabric"] and all(r["allowed"] > 0 and r["used"] > 0 for r in cut_budget["fabric"]),
		cut_budget["fabric"],
	)
	check(
		"Budget: actual cut excess shown",
		any("Actual cut" in r["label"] and r["value"] is not None for r in cut_budget["excess"]),
		cut_budget["excess"],
	)
	return results


def cut_checks(check) -> None:
	# --- Cut Receive: over-cut ---------------------------------------------------------------
	frappe.set_user("Administrator")
	cut = frappe.get_doc("Cut Receive", SOURCE_CUT)
	row = cut.pieces[0]
	target = cint(
		frappe.db.get_value(
			"Garment Order Item",
			{"parent": row.garment_order, "colour": row.colour, "size": row.size, "inseam": row.inseam},
			"cutting_qty",
		)
	)
	key = ledger.piece_key(row.garment_order, row.colour, row.size, row.inseam)
	others = ledger.cut_quantities([row.garment_order], exclude_cut_receive=cut.name)
	already = others[key]["cut"] if key in others else 0
	limit = int(target * 1.02 + 1e-9)
	over = frappe.copy_doc(cut)
	over.name = cut.name  # validate as this Cut Receive again, with more pieces
	over.pieces = [p for p in over.pieces if p.colour == row.colour and p.size == row.size][:1]
	over.pieces[0].cut_qty, over.pieces[0].rejected_qty = limit - already + 1, 0
	refused, msg = _refused(over.validate_pieces, "allowed with")
	check(f"Cut above cutting quantity {target} + 2% (limit {limit}) is refused", refused, msg)
	over.pieces[0].cut_qty = limit - already
	refused, msg = _refused(over.validate_pieces)
	check("Cut up to the 2% tolerance is accepted", not refused, msg)

	# --- Cut Receive: fabric against the Cost Sheet allowance ----------------------------------
	frappe.set_user(MAKER)
	draft = frappe.copy_doc(cut)
	draft.flags.ignore_validate = draft.flags.ignore_links = draft.flags.ignore_permissions = True
	draft.insert()
	usage = excess.fabric_usage(draft.pieces, draft.fabric)
	allowed = sum(v["allowed"] for v in usage.values())
	pieces = sum(cint(p.cut_qty) for p in draft.pieces)
	sheet = frappe.db.get_value("Garment Order", draft.pieces[0].garment_order, "cost_sheet")
	usage_pc = flt(frappe.db.get_value("Cost Sheet Fabric", {"parent": sheet}, "usage_per_pc"))
	factor = 1 + flt(frappe.db.get_value("Cost Sheet", sheet, "excess_percent")) / 100
	expected = pieces * usage_pc * factor
	check(
		f"Allowance = consumption x (1 + excess) x pieces cut ({pieces} x {usage_pc} x {factor:g})",
		abs(allowed - expected) < 0.01,
		(allowed, expected),
	)

	def set_used(factor: float) -> None:
		total = sum(flt(f.used_qty) for f in draft.fabric)
		for f in draft.fabric:
			f.used_qty = flt(f.used_qty) / total * allowed * factor
			frappe.db.set_value("Cut Receive Fabric", f.name, "used_qty", f.used_qty)

	set_used(1.20)
	status = excess.cut_status(draft)
	check("Fabric 20% over the allowance (alert 5%) is above the limit", status["exceeded"], status)
	refused, msg = _refused(lambda: draft.run_method("before_submit"), "must approve this with a reason")
	check("Cut Receive submit refused without approval", refused, msg)
	frappe.set_user(APPROVER)
	refused, msg = _refused(lambda: excess.approve_excess("Cut Receive", draft.name, "test"))
	check("A costing approver cannot approve cutting fabric", refused, msg)
	frappe.set_user(CUTTING)
	excess.approve_excess("Cut Receive", draft.name, "Shading in the lot, re-laid two markers")
	draft.reload()
	check(
		"Cutting approver approves the fabric excess",
		draft.over_excess_approved_by == CUTTING and abs(flt(draft.over_excess_approved_percent) - 20) < 0.1,
		(draft.over_excess_approved_by, draft.over_excess_approved_percent),
	)
	refused, msg = _refused(lambda: excess.enforce(draft))
	check("Approved fabric excess passes the submit check", not refused, msg)

	set_used(1.30)
	draft.reload()
	refused, msg = _refused(lambda: excess.enforce(draft), "must approve this with a reason")
	check("More fabric than was approved needs a new approval", refused, msg)

	set_used(1.03)
	draft.reload()
	frappe.set_user(MAKER)
	refused, msg = _refused(lambda: excess.enforce(draft))
	check(
		"3% over (within the 5% alert) is a warning, recorded in the timeline",
		not refused and _comments("Cut Receive", draft.name, "Excess warning"),
		msg,
	)


def run(keep: int = 0) -> dict:
	documents.clear()
	frappe.db.savepoint(SAVEPOINT)
	try:
		results = _checks(bool(keep))
	except Exception:
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point=SAVEPOINT)
		raise
	frappe.set_user("Administrator")
	if keep and all(ok for _l, ok, _d in results):
		frappe.db.commit()
		print("Kept:")
		for doctype, name, what in documents:
			print(f"  {doctype} {name}: {what}")
	else:
		frappe.db.rollback(save_point=SAVEPOINT)
	for label, ok, detail in results:
		print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
	passed = sum(1 for _l, ok, _d in results if ok)
	print(f"{passed}/{len(results)} passed")
	return {"passed": passed, "total": len(results)}
