"""Cutting Order and Cutting Request on an existing Ready to Cut Job Map, rolled back afterwards.

Checks Get Lines (cutting quantity not yet cut), the cap against the order, a Cutting Request made as a
Material Request (Material Transfer) that goes to "Pending Cutting Approval" and cannot be approved by the
person who made it, and that a Fabric Issue without a request is refused while Velocity Settings say so.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_cutting_order.run
"""

from __future__ import annotations

import frappe
from frappe.model.workflow import apply_workflow, has_approval_access
from frappe.utils import nowdate

from velocity_ctp.cutting import stock
from velocity_ctp.velocity_ctp.doctype.cutting_order.cutting_order import get_lines

SAVEPOINT = "velocity_cutting_order_test"


def _checks() -> list[tuple[str, bool, str]]:
	results = []

	def check(label, ok, detail=""):
		results.append((label, bool(ok), str(detail)))

	job_maps = frappe.get_all("Job Map", filters={"status": "Ready to Cut", "job_closed": 0}, pluck="name")
	job_map, lines = None, []
	for name in job_maps:
		lines = get_lines(name)
		if lines:
			job_map = name
			break
	if not job_map:
		check("A Ready to Cut Job Map with pieces still to cut", False, job_maps)
		return results
	check("Get Lines returns the pieces still to cut", lines and all(r["qty"] > 0 for r in lines), lines[:2])

	def new_co(qty_of=lambda r: r["qty"]):
		return frappe.get_doc(
			{
				"doctype": "Cutting Order",
				"job_map": job_map,
				"planned_date": nowdate(),
				"cutting_type": "In-house",
				"items": [{**r, "qty": qty_of(r)} for r in lines],
			}
		)

	try:
		new_co(lambda r: r["cutting_qty"] * 2 + 10).insert()
		check("More than the order's cutting quantity is refused", False, "saved")
	except frappe.ValidationError as e:
		check("More than the order's cutting quantity is refused", True, str(e)[:90])
	frappe.message_log = []

	co = new_co().insert()
	co.submit()
	check("Cutting Order named CO-YY-#####", co.name.startswith("CO-"), co.name)
	check("Submitted Cutting Order is Open", co.status == "Open", co.status)
	check("Nothing left for another Cutting Order", not get_lines(job_map), get_lines(job_map)[:1])

	fabric = frappe.get_all(
		"Item", filters={"item_group": "Fabric", "has_batch_no": 1}, limit=1, pluck="name"
	)[0]
	store, wip = stock.get_fabric_store(co.company), stock.get_cutting_wip(co.company)
	mr = frappe.get_doc(
		{
			"doctype": "Material Request",
			"material_request_type": "Material Transfer",
			"company": co.company,
			"schedule_date": nowdate(),
			"set_from_warehouse": store,
			"set_warehouse": wip,
			"cutting_order": co.name,
			"items": [
				{
					"item_code": fabric,
					"qty": 10,
					"schedule_date": nowdate(),
					"warehouse": wip,
					"from_warehouse": store,
				}
			],
		}
	).insert()
	check("Cutting Request takes the Job Map from the Cutting Order", mr.job_map == job_map, mr.job_map)
	mr = apply_workflow(mr, "Submit for Approval")
	check(
		"Cutting Request goes to Pending Cutting Approval",
		mr.workflow_state == "Pending Cutting Approval",
		mr.workflow_state,
	)
	approve = next(
		t
		for t in frappe.get_doc("Workflow", "Velocity Material Request Approval").transitions
		if t.state == "Pending Cutting Approval" and t.action == "Approve"
	)
	check(
		"Approved by a Velocity Cutting Approver, not by the maker",
		approve.allowed == "Velocity Cutting Approver"
		and not has_approval_access("maker@example.com", frappe._dict(owner="maker@example.com"), approve)
		and has_approval_access("other@example.com", frappe._dict(owner="maker@example.com"), approve),
	)

	fi = frappe.get_doc(
		{
			"doctype": "Fabric Issue",
			"issue_type": "Issue",
			"job_map": job_map,
			"posting_date": nowdate(),
			"items": [{"fabric_item": fabric, "qty": 1}],
		}
	)
	try:
		fi.validate_request()
		check("Fabric Issue without a Cutting Request is refused", False, "allowed")
	except frappe.ValidationError as e:
		check("Fabric Issue without a Cutting Request is refused", True, str(e)[:90])
	frappe.message_log = []
	return results


def run() -> dict:
	frappe.db.savepoint(SAVEPOINT)
	try:
		results = _checks()
	finally:
		frappe.db.rollback(save_point=SAVEPOINT)
	for label, ok, detail in results:
		print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
	passed = sum(1 for _l, ok, _d in results if ok)
	print(f"{passed}/{len(results)} passed")
	return {"passed": passed, "total": len(results)}
