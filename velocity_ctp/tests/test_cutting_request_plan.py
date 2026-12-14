"""Cutting Request: planned fabric next to requested, and the approver's reason above the plan. Rolled back.

Pattern of MAT-MR-2026-00005 (CO-26-00001): 55 m requested against 36.96 m planned (Material Plan
MP-26-00003, 5% wastage), Fabric Wastage Alert 5%.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_cutting_request_plan.run
"""

from __future__ import annotations

import frappe
from frappe.model.workflow import apply_workflow
from frappe.utils import flt

from velocity_ctp.cutting import requests
from velocity_ctp.velocity_ctp.doctype.cutting_order.cutting_order import make_cutting_request

SAVEPOINT = "velocity_cr_plan_test"
SOURCE = "MAT-MR-2026-00005"
CUTTER = "flow.cutter@example.com"
APPROVER = "excess.cutting@example.com"


def _refused(fn, text: str) -> tuple[bool, str]:
	try:
		fn()
		return False, "allowed"
	except (frappe.ValidationError, frappe.PermissionError) as e:
		frappe.clear_messages()
		return text in str(e), str(e)[:200]


def _comments(name: str, like: str) -> list[str]:
	return frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": "Material Request",
			"reference_name": name,
			"content": ("like", f"%{like}%"),
		},
		pluck="content",
	)


def _new_request(cutting_order: str, qty: float):
	frappe.set_user(CUTTER)
	mr = frappe.get_doc("Material Request", make_cutting_request(cutting_order))
	mr.items[0].qty = qty
	mr.save()
	return mr


def _checks() -> list[tuple[str, bool, str]]:
	results = []
	src = frappe.get_doc("Material Request", SOURCE)
	row = src.items[0]
	results.append(
		(
			f"{SOURCE}: planned {flt(row.planned_qty, 2)} vs requested {flt(row.qty, 2)}",
			abs(flt(row.planned_qty) - 36.96) < 0.01 and flt(row.qty) == 55,
			f"{row.planned_qty} / {row.qty}",
		)
	)
	lines = requests.over_plan(src)
	results.append((f"{SOURCE}: over the plan warning", bool(lines) and "48.8% over" in lines[0], str(lines)))

	# the same pattern on a new request: free the Cutting Order for one more request
	co = src.cutting_order
	frappe.db.set_value("Cutting Order", co, "status", "Open", update_modified=False)
	frappe.db.set_value("Material Request", SOURCE, "status", "Stopped", update_modified=False)

	mr = _new_request(co, 55)
	results.append(
		(
			"New request: planned 36.96",
			abs(flt(mr.items[0].planned_qty) - 36.96) < 0.01,
			str(mr.items[0].planned_qty),
		)
	)
	mr = apply_workflow(mr, "Submit for Approval")
	frappe.set_user(APPROVER)
	ok, msg = _refused(
		lambda: apply_workflow(frappe.get_doc("Material Request", mr.name), "Approve"),
		"reason for approving more fabric than planned",
	)
	results.append(("Approve without a reason refused", ok, msg))
	requests.set_over_request_reason(mr.name, "Shrinkage on the new lot, approved by the cutting head")
	mr = apply_workflow(frappe.get_doc("Material Request", mr.name), "Approve")
	results.append(
		("Approve with a reason", mr.docstatus == 1 and mr.workflow_state == "Approved", mr.workflow_state)
	)
	comments = _comments(mr.name, "Approved above the plan")
	results.append(
		(
			"Timeline comment with the reason",
			bool(comments) and "Shrinkage" in comments[0],
			str(comments)[:200],
		)
	)

	# a request within plan + alert needs no reason; the reason is cleared on a new round
	frappe.set_user("Administrator")
	frappe.db.set_value("Material Request", mr.name, "status", "Stopped", update_modified=False)
	small = _new_request(co, 38.5)  # 4.2% over 36.96, alert 5%
	small.db_set("over_request_reason", "old reason")
	small = apply_workflow(small, "Submit for Approval")
	results.append(
		("Reason cleared when sent for approval", not small.over_request_reason, small.over_request_reason)
	)
	results.append(
		("Within the alert: no warning", not requests.over_plan(small), str(requests.over_plan(small)))
	)
	frappe.set_user(APPROVER)
	small = apply_workflow(frappe.get_doc("Material Request", small.name), "Approve")
	results.append(
		("Within the alert: approved without a reason", small.docstatus == 1, small.workflow_state)
	)
	frappe.set_user("Administrator")
	results.append(
		(
			"get_over_plan returns the alert %",
			requests.get_over_plan(SOURCE)["alert"] > 0 and requests.get_over_plan(SOURCE)["lines"] == lines,
			str(requests.get_over_plan(SOURCE)),
		)
	)
	return results


def run() -> dict:
	frappe.db.savepoint(SAVEPOINT)
	try:
		results = _checks()
	finally:
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point=SAVEPOINT)
	for label, ok, detail in results:
		print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
	passed = sum(1 for _l, ok, _d in results if ok)
	print(f"{passed}/{len(results)} passed")
	return {"passed": passed, "total": len(results)}
