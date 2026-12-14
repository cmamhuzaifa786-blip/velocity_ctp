"""Self-approval rules, rolled back afterwards.

Administrator creates and approves a Cost Sheet, a Purchase Order above the 2nd-approval limit (both
levels), a Material Request and a Cutting Request; each self-approval leaves "Self-approved by
Administrator" in the timeline. Another approver (with System Manager and every approver role) gets no
approval actions on Administrator's documents and is refused, still cannot approve their own documents,
and can approve someone else's.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_approvals.run
      bench --site velocity-demo.local execute velocity_ctp.tests.test_approvals.run
"""

from __future__ import annotations

import frappe
from frappe.model.workflow import apply_workflow
from frappe.utils import add_days, flt, nowdate

from velocity_ctp.approvals import ADMIN, SELF_APPROVED
from velocity_ctp.approvals import get_transitions as velocity_transitions
from velocity_ctp.cutting import stock
from velocity_ctp.velocity_ctp.doctype.cost_sheet import cost_sheet as cs_api
from velocity_ctp.velocity_ctp.doctype.cutting_order.cutting_order import get_lines

SAVEPOINT = "velocity_approvals_test"
APPROVER = "approvals.approver@example.com"
MAKER = "approvals.maker@example.com"
APPROVER_ROLES = [
	"System Manager",
	"Velocity Costing",
	"Velocity Costing Approver",
	"Velocity Requisition Approver",
	"Velocity Cutting Approver",
	"Velocity PO Approver L1",
	"Velocity PO Approver L2",
	"Purchase User",
	"Purchase Manager",
	"Stock User",
	"Stock Manager",
]


def _user(email: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		)
		user.flags.ignore_permissions = True
		user.insert()
		user.add_roles(*roles)
	return email


def _self_notes(doctype: str, name: str) -> list[str]:
	return frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": doctype,
			"reference_name": name,
			"comment_type": "Info",
			"content": ("like", SELF_APPROVED + "%"),
		},
		pluck="content",
	)


def _refused(fn) -> tuple[bool, str]:
	try:
		fn()
		return False, "allowed"
	except (frappe.ValidationError, frappe.PermissionError) as e:
		frappe.clear_messages()
		return True, str(e)[:120]


# ----------------------------------------------------------------------------------------------
# Documents
# ----------------------------------------------------------------------------------------------


def _cost_sheet() -> str:
	source = frappe.get_all("Cost Sheet", order_by="creation desc", limit=1, pluck="name")[0]
	doc = frappe.copy_doc(frappe.get_doc("Cost Sheet", source))
	doc.update(
		{
			"status": "Draft",
			"base_cost_sheet": None,
			"revision_no": 0,
			"revision_reason": None,
			"approved_by": None,
			"approved_on": None,
			"rejection_reason": None,
			"amended_from": None,
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	cs_api.submit_for_approval(doc.name)
	return doc.name


def _purchase_request():
	source = frappe.get_all(
		"Material Request",
		filters={"material_request_type": "Purchase", "docstatus": ("<", 2)},
		order_by="creation desc",
		limit=1,
		pluck="name",
	)[0]
	doc = frappe.copy_doc(frappe.get_doc("Material Request", source))
	doc.workflow_state = None
	doc.transaction_date = doc.schedule_date = nowdate()
	for row in doc.items:
		row.schedule_date = add_days(nowdate(), 7)
	doc.flags.ignore_permissions = True
	doc.insert()
	return apply_workflow(doc, "Submit for Approval")


def _purchase_order(limit: float):
	source = frappe.get_all(
		"Purchase Order", filters={"docstatus": 1}, order_by="creation desc", limit=1, pluck="name"
	)[0]
	doc = frappe.copy_doc(frappe.get_doc("Purchase Order", source))
	doc.workflow_state = None
	doc.transaction_date = nowdate()
	doc.schedule_date = add_days(nowdate(), 14)
	doc.items = doc.items[:1]
	row = doc.items[0]
	row.material_request = row.material_request_item = None
	row.schedule_date = doc.schedule_date
	row.qty = 1
	row.rate = row.price_list_rate = flt(limit) * 1.2 / flt(doc.conversion_rate or 1)
	doc.flags.ignore_permissions = True
	doc.insert()
	return apply_workflow(doc, "Submit for Approval")


def _cutting_order() -> str | None:
	open_co = frappe.get_all(
		"Cutting Order", filters={"docstatus": 1, "status": ("in", ("Open", "Partly Cut"))}, pluck="name"
	)
	if open_co:
		return open_co[0]
	for job_map in frappe.get_all(
		"Job Map", filters={"status": "Ready to Cut", "job_closed": 0}, pluck="name"
	):
		lines = get_lines(job_map)
		if lines:
			co = frappe.get_doc(
				{
					"doctype": "Cutting Order",
					"job_map": job_map,
					"planned_date": nowdate(),
					"cutting_type": "In-house",
					"items": lines,
				}
			).insert(ignore_permissions=True)
			co.submit()
			return co.name
	return None


def _cutting_request(cutting_order: str):
	company = frappe.db.get_value("Cutting Order", cutting_order, "company")
	fabric = frappe.get_all(
		"Item", filters={"item_group": "Fabric", "has_batch_no": 1}, limit=1, pluck="name"
	)[0]
	store, wip = stock.get_fabric_store(company), stock.get_cutting_wip(company)
	doc = frappe.get_doc(
		{
			"doctype": "Material Request",
			"material_request_type": "Material Transfer",
			"company": company,
			"schedule_date": nowdate(),
			"set_from_warehouse": store,
			"set_warehouse": wip,
			"cutting_order": cutting_order,
			"items": [
				{
					"item_code": fabric,
					"qty": 5,
					"schedule_date": nowdate(),
					"warehouse": wip,
					"from_warehouse": store,
				}
			],
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	return apply_workflow(doc, "Submit for Approval")


# ----------------------------------------------------------------------------------------------
# Checks
# ----------------------------------------------------------------------------------------------


def _checks() -> list[tuple[str, bool, str]]:
	results = []

	def check(label, ok, detail=""):
		results.append((label, bool(ok), str(detail)))

	_user(APPROVER, APPROVER_ROLES)
	_user(MAKER, ["Velocity Costing", "Purchase User", "Stock User"])
	limit = flt(frappe.db.get_single_value("Velocity Settings", "po_second_approval_limit")) or 500000

	# --- Administrator creates and approves ---------------------------------------------------
	frappe.set_user(ADMIN)
	cs = _cost_sheet()
	cs_api.approve(cs)
	doc = frappe.get_doc("Cost Sheet", cs)
	check(
		"Administrator approves their own Cost Sheet",
		doc.status == "Approved" and doc.approved_by == ADMIN,
		(doc.status, doc.approved_by),
	)
	check("Cost Sheet timeline: Self-approved by Administrator", _self_notes("Cost Sheet", cs), cs)

	po = _purchase_order(limit)
	check(
		"PO above the 2nd-approval limit waits for 1st approval",
		po.workflow_state == "Pending 1st Approval",
		po.workflow_state,
	)
	po = apply_workflow(po, "Approve")
	check(
		"Administrator gives the 1st approval", po.workflow_state == "Pending 2nd Approval", po.workflow_state
	)
	po = apply_workflow(po, "Approve")
	check(
		"Administrator gives the 2nd approval (PO submitted)",
		po.workflow_state == "Approved"
		and po.docstatus == 1
		and po.l1_approved_by == ADMIN
		and po.l2_approved_by == ADMIN,
		(po.workflow_state, po.docstatus, po.l1_approved_by, po.l2_approved_by),
	)
	check(
		"PO timeline: two self-approval comments",
		len(_self_notes("Purchase Order", po.name)) == 2,
		_self_notes("Purchase Order", po.name),
	)

	mr = _purchase_request()
	check("Material Request waits for approval", mr.workflow_state == "Pending Approval", mr.workflow_state)
	mr = apply_workflow(mr, "Approve")
	check(
		"Administrator approves their own Material Request",
		mr.workflow_state == "Approved",
		mr.workflow_state,
	)
	check(
		"Material Request timeline: Self-approved by Administrator", _self_notes("Material Request", mr.name)
	)

	co = _cutting_order()
	if co:
		cr = _cutting_request(co)
		check(
			"Cutting Request waits for cutting approval",
			cr.workflow_state == "Pending Cutting Approval",
			cr.workflow_state,
		)
		cr = apply_workflow(cr, "Approve")
		check(
			"Administrator approves their own Cutting Request",
			cr.workflow_state == "Approved",
			cr.workflow_state,
		)
		check(
			"Cutting Request timeline: Self-approved by Administrator",
			_self_notes("Material Request", cr.name),
		)
	else:
		check("An open Cutting Order for the Cutting Request", False, "none on this site")

	# Administrator's documents waiting for approval, for the other approver.
	admin_mr = _purchase_request()
	admin_cs = _cost_sheet()
	actions = frappe.get_all(
		"Workflow Action",
		filters={"reference_doctype": "Material Request", "reference_name": admin_mr.name, "status": "Open"},
		pluck="name",
	)
	roles = {
		r
		for a in actions
		for r in frappe.get_all("Workflow Action Permitted Role", {"parent": a}, pluck="role")
	}
	check("Workflow Action on Administrator's request is for Administrator only", roles == {ADMIN}, roles)

	# --- Another approver (System Manager and every approver role) ------------------------------
	frappe.set_user(APPROVER)
	shown = [t["action"] for t in velocity_transitions(admin_mr.as_json())]
	check(
		"Other approver gets no Approve/Reject on Administrator's request",
		not {"Approve", "Reject"} & set(shown),
		shown,
	)
	refused, msg = _refused(
		lambda: apply_workflow(frappe.get_doc("Material Request", admin_mr.name), "Approve")
	)
	check("Other approver cannot approve Administrator's request", refused, msg)
	refused, msg = _refused(
		lambda: apply_workflow(frappe.get_doc("Material Request", admin_mr.name), "Reject")
	)
	check("Other approver cannot reject Administrator's request", refused, msg)
	listed = frappe.get_list("Workflow Action", filters={"reference_name": admin_mr.name}, pluck="name")
	check("Other approver does not see its Workflow Action", not listed, listed)

	doc = frappe.get_doc("Cost Sheet", admin_cs)
	doc.run_method("onload")
	onload = doc.get_onload()
	check(
		"Other approver gets no Approve/Reject on Administrator's Cost Sheet",
		not onload.get("can_approve") and not onload.get("can_reject"),
		onload,
	)
	refused, msg = _refused(lambda: cs_api.approve(admin_cs))
	check("Other approver cannot approve Administrator's Cost Sheet", refused, msg)
	refused, msg = _refused(lambda: cs_api.reject(admin_cs, "test"))
	check("Other approver cannot reject Administrator's Cost Sheet", refused, msg)

	own_mr = _purchase_request()
	refused, msg = _refused(
		lambda: apply_workflow(frappe.get_doc("Material Request", own_mr.name), "Approve")
	)
	check("A System Manager approver cannot approve their own Material Request", refused, msg)
	own_cs = _cost_sheet()
	refused, msg = _refused(lambda: cs_api.approve(own_cs))
	check("A System Manager approver cannot approve their own Cost Sheet", refused, msg)
	own_po = _purchase_order(limit)
	refused, msg = _refused(lambda: apply_workflow(frappe.get_doc("Purchase Order", own_po.name), "Approve"))
	check("A System Manager approver cannot approve their own PO", refused, msg)

	# --- Someone else's documents still go through as before ------------------------------------
	frappe.set_user(MAKER)
	maker_cs = _cost_sheet()
	frappe.set_user(APPROVER)
	cs_api.approve(maker_cs)
	check(
		"Approver approves another user's Cost Sheet",
		frappe.db.get_value("Cost Sheet", maker_cs, "status") == "Approved",
	)
	check("No self-approval comment on it", not _self_notes("Cost Sheet", maker_cs))
	frappe.set_user(ADMIN)
	mr2 = apply_workflow(frappe.get_doc("Material Request", own_mr.name), "Approve")
	check(
		"Administrator approves another user's request, no self-approval comment",
		mr2.workflow_state == "Approved" and not _self_notes("Material Request", own_mr.name),
		mr2.workflow_state,
	)
	return results


def run() -> dict:
	frappe.db.savepoint(SAVEPOINT)
	try:
		results = _checks()
	finally:
		frappe.set_user(ADMIN)
		frappe.db.rollback(save_point=SAVEPOINT)
	for label, ok, detail in results:
		print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
	passed = sum(1 for _l, ok, _d in results if ok)
	print(f"{passed}/{len(results)} passed")
	return {"passed": passed, "total": len(results)}
