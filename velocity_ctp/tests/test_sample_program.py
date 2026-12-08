"""Sample Program, rolled back afterwards.

A Fit sample for an order on a Job Map pending approvals: approving it ticks the Job Map's Fit approval,
undoing it unticks it. A PP sample on a Job Map that has started cutting cannot be un-approved. A rejection
with comments turns into Re-submit and Create > Re-submit makes the next sample. A Department Issue against
the sample records its cost.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_sample_program.run
"""

from __future__ import annotations

import frappe
from frappe.utils import add_days, flt, nowdate

from velocity_ctp.cutting.ledger import submitted_cutting_documents
from velocity_ctp.velocity_ctp.doctype.sample_program.sample_program import make_resubmit

SAVEPOINT = "velocity_sample_program_test"


def _job_orders(cutting: bool) -> frappe._dict | None:
	for jm in frappe.get_all("Job Map", filters={"job_closed": 0}, fields=["name", "status"]):
		if bool(submitted_cutting_documents(jm.name)) != cutting:
			continue
		go = frappe.get_all("Job Map Order", filters={"parent": jm.name}, pluck="garment_order", limit=1)
		if go:
			order = frappe.db.get_value("Garment Order", go[0], ["name", "style", "customer"], as_dict=True)
			return frappe._dict(job_map=jm.name, **order)
	return None


def _sample(o, sample_type: str):
	colour = frappe.get_all("Style Colour", filters={"parent": o.style}, pluck="colour", limit=1)[0]
	sp = frappe.get_doc(
		{
			"doctype": "Sample Program",
			"customer": o.customer,
			"style": o.style,
			"garment_order": o.name,
			"sample_type": sample_type,
			"required_date": add_days(nowdate(), 5),
			"items": [{"colour": colour, "qty": 2}],
		}
	).insert()
	sp.submit()
	return sp


def _status(sp, **values):
	sp.reload()
	sp.update(values)
	sp.save()
	return sp


def _checks() -> list[tuple[str, bool, str]]:
	results = []

	def check(label, ok, detail=""):
		results.append((label, bool(ok), str(detail)))

	pending = _job_orders(cutting=False)
	if pending:
		sp = _sample(pending, "Fit")
		check("Job Map taken from the Garment Order", sp.job_map == pending.job_map, sp.job_map)
		try:
			_status(sp, status="Approved")
			check("Approved needs the sent date", False, "saved")
		except frappe.ValidationError:
			check("Approved needs the sent date", True)
		frappe.message_log = []
		_status(sp, status="Sent", sent_date=nowdate(), courier="DHL", awb_no="1234567890")
		_status(sp, status="Approved")
		check(
			"Approving a Fit sample ticks Fit on the Job Map",
			frappe.db.get_value("Job Map", sp.job_map, "fit_sample_approved"),
		)
		_status(sp, status="Sent")
		check("Undoing it unticks Fit", not frappe.db.get_value("Job Map", sp.job_map, "fit_sample_approved"))

		photo = _sample(pending, "Photo")
		_status(photo, status="Sent", sent_date=nowdate())
		_status(photo, status="Rejected", buyer_comments="Wash too dark; match the approved lab dip.")
		check("A rejection with comments asks for a re-submit", photo.status == "Re-submit", photo.status)
		new = make_resubmit(photo.name)
		check(
			"Re-submit makes the next sample",
			frappe.db.get_value("Sample Program", new, "resubmit_of") == photo.name,
			new,
		)

		item = frappe.db.sql(
			"""select b.item_code, b.warehouse from `tabBin` b join `tabItem` i on i.name = b.item_code
			where b.actual_qty > 5 and i.has_batch_no = 0 and b.warehouse like 'Trim Store%%' limit 1""",
			as_dict=True,
		)
		department = frappe.get_all("Department", filters={"is_group": 0}, limit=1, pluck="name")
		if item and department:
			sample = _sample(pending, "Proto")
			di = frappe.get_doc(
				{
					"doctype": "Department Issue",
					"issue_type": "Issue",
					"department": department[0],
					"purpose": "Proto sample",
					"posting_date": nowdate(),
					"warehouse": item[0].warehouse,
					"sample_program": sample.name,
					"items": [{"item": item[0].item_code, "qty": 2}],
				}
			).insert()
			di.submit()
			cost = flt(frappe.db.get_value("Sample Program", sample.name, "sample_cost"))
			check(
				"A Department Issue records the sample cost",
				cost > 0 and abs(cost - flt(di.total_amount)) < 0.01,
				cost,
			)
	else:
		check("A Job Map pending approvals", False)

	cutting = _job_orders(cutting=True)
	if cutting:
		pp = _sample(cutting, "PP")
		_status(pp, status="Sent", sent_date=nowdate())
		_status(pp, status="Approved")
		try:
			_status(pp, status="Sent")
			check("PP approval cannot be undone once cutting has started", False, "undone")
		except frappe.ValidationError as e:
			check("PP approval cannot be undone once cutting has started", True, str(e)[:80])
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
