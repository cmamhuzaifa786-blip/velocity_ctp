"""Packing as Process, rolled back afterwards.

Turns the Velocity Settings flag on, issues a bundle received from Finishing to Packing (Process Issue),
receives it back (Process Receive, into Packing WIP), and checks that a Packing List packs only pieces
received from Packing. With the flag off, Packing is refused by Process Issue as before.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_packing_process.run
"""

from __future__ import annotations

import frappe
from frappe.utils import cint, nowdate

from velocity_ctp.production import flow
from velocity_ctp.velocity_ctp.doctype.packing_list.packing_list import finished_bundles

SAVEPOINT = "velocity_packing_process_test"


def _set_flag(value: int) -> None:
	frappe.db.set_single_value("Velocity Settings", "packing_as_process", value)
	frappe.clear_document_cache("Velocity Settings", "Velocity Settings")


def _checks() -> list[tuple[str, bool, str]]:
	results = []

	def check(label, ok, detail=""):
		results.append((label, bool(ok), str(detail)))

	bundle = frappe.get_all(
		"Bundle",
		filters={"status": "Received", "current_process": "Finishing", "packed_qty": 0},
		fields=["name", "garment_order", "qty"],
		limit=1,
	) or frappe.get_all(
		"Bundle",
		filters={"status": "Received", "current_process": "Finishing"},
		fields=["name", "garment_order", "qty", "packed_qty"],
		limit=1,
	)
	if not bundle:
		check("A bundle received from Finishing", False)
		return results
	b = bundle[0]
	partly_packed = cint(b.get("packed_qty")) > 0

	_set_flag(0)
	check("Flag off: Packing is not issuable", "Packing" not in [p.name for p in flow.issuable_processes()])
	check("Flag off: Packing List packs from Finishing", flow.packing_source_process() == "Finishing")

	_set_flag(1)
	check("Flag on: Packing is issuable", "Packing" in [p.name for p in flow.issuable_processes()])
	check("Flag on: Packing List packs from Packing", flow.packing_source_process() == "Packing")
	if partly_packed:
		# Only partly packed bundles on this site: they stay packable from Finishing and cannot go to Packing.
		reason = flow.issue_block(frappe.get_doc("Bundle", b.name), "Packing")
		check(
			"A partly packed bundle cannot be issued to Packing", reason and "partly packed" in reason, reason
		)
		check(
			"A partly packed bundle is still packable from Finishing",
			b.name in [x.name for x in finished_bundles(b.garment_order)],
		)
		return results
	check(
		"Flag on: the Finishing bundle is not packable yet",
		b.name not in [x.name for x in finished_bundles(b.garment_order)],
	)

	issue = frappe.get_doc(
		{
			"doctype": "Process Issue",
			"production_process": "Packing",
			"posting_date": nowdate(),
			"bundles": [{"bundle": b.name}],
		}
	).insert()
	issue.submit()
	bundle_doc = frappe.get_doc("Bundle", b.name)
	check(
		"Issued to Packing",
		bundle_doc.status == "Issued" and bundle_doc.current_process == "Packing",
		bundle_doc.status,
	)
	check(
		"Packing works in Packing WIP",
		(issue.target_warehouse or "").startswith("Packing WIP"),
		issue.target_warehouse,
	)

	open_qty = flow.outstanding_qty(bundle_doc)
	receive = frappe.get_doc(
		{
			"doctype": "Process Receive",
			"production_process": "Packing",
			"posting_date": nowdate(),
			"bundles": [
				{"bundle": b.name, "process_issue": issue.name, "issued_qty": open_qty, "fresh_qty": open_qty}
			],
		}
	).insert()
	receive.submit()
	bundle_doc.reload()
	check(
		"Received from Packing", bundle_doc.status == "Received" and bundle_doc.current_process == "Packing"
	)
	packable = {x.name: cint(x.qty) - cint(x.packed_qty) for x in finished_bundles(b.garment_order)}
	check("Packing List can now pack it", b.name in packable, packable)
	return results


def run() -> dict:
	frappe.db.savepoint(SAVEPOINT)
	try:
		results = _checks()
	finally:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.clear_document_cache("Velocity Settings", "Velocity Settings")
	for label, ok, detail in results:
		print(("PASS " if ok else "FAIL ") + label + ("" if ok else f"  [{detail}]"))
	passed = sum(1 for _l, ok, _d in results if ok)
	print(f"{passed}/{len(results)} passed")
	return {"passed": passed, "total": len(results)}
