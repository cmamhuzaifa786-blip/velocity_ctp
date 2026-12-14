"""Shade control, rolled back afterwards.

Uses CR-00002 (STJ-0001/26, markers MK-00003 on batch DNM12-L01-SA and MK-00004 on DNM12-L02-SB). The
batches get shades A and B inside the test. Checks: bundles carry the marker's batch and shade (the patch for
old bundles and new ones), a line cut from two batches gives separate bundles, a colour cut from two shades
is a warning (timeline) or, with "Block mixed shades per colour", refused; shade on the bundle tickets (A4 and
thermal), Process Challan and Packing List; mixed shades in a carton are warned; the Cutting Report, Order
Trace and Process Movement Report show the shade.

Run:  bench --site velocity.local execute velocity_ctp.tests.test_shade.run
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe.utils import add_days, cint, nowdate

from velocity_ctp.cutting import bundles, shade
from velocity_ctp.velocity_ctp.doctype.style.style import variant_key

SAVEPOINT = "velocity_shade_test"
CUT = "CR-00002"
ORDER = "STJ-0001/26"
SHADES = {"DNM12-L01-SA": "Shade A", "DNM12-L02-SB": "Shade B"}


def _refused(fn, text: str | None = None) -> tuple[bool, str]:
	try:
		fn()
		return False, "allowed"
	except frappe.ValidationError as e:
		frappe.clear_messages()
		return (text in str(e) if text else True), str(e)[:160]


def _block(on: bool) -> None:
	frappe.db.set_single_value("Velocity Settings", "block_mixed_shades", 1 if on else 0)
	frappe.clear_document_cache("Velocity Settings", "Velocity Settings")


def _checks() -> list[tuple[str, bool, str]]:
	results = []

	def check(label, ok, detail=""):
		results.append((label, bool(ok), str(detail)))

	for batch, value in SHADES.items():
		frappe.db.set_value("Batch", batch, "shade", value)
	frappe.db.set_value("Bundle", {"cut_receive": CUT}, {"fabric_batch": None, "shade": None})

	# --- existing bundles: the patch --------------------------------------------------------
	shade.backfill_bundles()
	old = frappe.get_all(
		"Bundle", filters={"cut_receive": CUT}, fields=["name", "order_colour", "fabric_batch", "shade"]
	)
	expected = {"Dark Indigo": "Shade A", "Black": "Shade B"}
	old = [b for b in old if b.order_colour in expected]  # a bundle with no Cut Receive line stays blank
	check(
		"Patch: existing bundles get the marker's batch and shade",
		old and all(b.shade == expected[b.order_colour] and b.fabric_batch for b in old),
		[(b.order_colour, b.fabric_batch, b.shade) for b in old][:4],
	)

	# --- a new Cut Receive: one colour cut from both batches ------------------------------------
	draft = frappe.copy_doc(frappe.get_doc("Cut Receive", CUT))
	markers = {p.cutting_marker for p in draft.pieces}
	second = sorted(markers)[-1]
	first = next(p for p in draft.pieces if p.cutting_marker != second)
	for (
		p
	) in draft.pieces:  # the second marker's pieces become Dark Indigo in the same size: one line, two shades
		if p.cutting_marker == second:
			p.colour, p.size, p.inseam = "Dark Indigo", first.size, first.inseam
	draft.flags.ignore_validate = draft.flags.ignore_links = draft.flags.ignore_permissions = True
	draft.insert()

	lines = shade.mixed_shades(draft)
	check(
		"Cut Receive: one colour from shades A and B is found",
		lines and "Dark Indigo" in lines[0] and "Shade A" in lines[0] and "Shade B" in lines[0],
		lines,
	)
	_block(False)
	shade.check_cut_receive(draft, submitting=True)
	frappe.clear_messages()
	comments = frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": "Cut Receive",
			"reference_name": draft.name,
			"content": ("like", "Mixed shades%"),
		},
		pluck="content",
	)
	check("Setting off: a warning, recorded in the timeline", comments, draft.name)
	_block(True)
	refused, msg = _refused(lambda: shade.check_cut_receive(draft, submitting=True), "block mixed shades")
	check("Block mixed shades per colour: submit refused", refused, msg)
	_block(False)
	clean = frappe.copy_doc(frappe.get_doc("Cut Receive", CUT))
	clean.name = CUT
	check("One shade per colour: no warning", not shade.mixed_shades(clean), shade.mixed_shades(clean))

	made = bundles.create_bundles(draft)
	new = frappe.get_all(
		"Bundle",
		filters={"cut_receive": draft.name},
		fields=["name", "colour", "order_colour", "size", "inseam", "fabric_batch", "shade", "qty"],
	)
	check("Bundles made for the new Cut Receive", made and len(new) == made, made)
	check(
		"Every new bundle has one batch and its shade",
		all(b.fabric_batch and b.shade == SHADES[b.fabric_batch] for b in new),
		[(b.fabric_batch, b.shade) for b in new][:4],
	)
	by_line = defaultdict(set)
	for b in new:
		by_line[(b.order_colour, b.size, b.inseam)].add(b.fabric_batch)
	both = [k for k, v in by_line.items() if len(v) > 1]
	check(
		"A size cut from two batches gives separate bundles per batch", both, dict(list(by_line.items())[:3])
	)

	# --- prints ------------------------------------------------------------------------------
	frappe.local.form_dict.ticket_size = "a4"
	a4 = frappe.get_print("Cut Receive", CUT, "Bundle Ticket")
	frappe.local.form_dict.ticket_size = "thermal"
	thermal = frappe.get_print("Cut Receive", CUT, "Bundle Ticket")
	frappe.local.form_dict.pop("ticket_size", None)
	check("Bundle tickets (A4) show the shade and batch", "Shade A" in a4 and "DNM12-L01-SA" in a4)
	check("Bundle tickets (thermal) show the shade", "Shade A" in thermal and "Shade B" in thermal)

	issue = (
		frappe.db.get_value("Process Issue Bundle", {"bundle": ("in", [b.name for b in old])}, "parent")
		or frappe.get_all("Process Issue", filters={"docstatus": 1}, limit=1, pluck="name")[0]
	)
	from velocity_ctp.production.printing import get_challan_lines

	challan_lines = get_challan_lines(issue)
	html = frappe.get_print("Process Issue", issue, "Process Challan")
	check(
		f"Process Challan {issue} shows the shade",
		">Shade<" in html and any(line["shade"] for line in challan_lines),
		[line.get("shade") for line in challan_lines][:4],
	)

	# --- packing: cartons that mix shades ---------------------------------------------------
	fake = [
		frappe._dict(
			name="B1", colour="Black", size="32", inseam=None, qty=15, packed_qty=0, shade="Shade A"
		),
		frappe._dict(
			name="B2", colour="Black", size="32", inseam=None, qty=15, packed_qty=0, shade="Shade B"
		),
	]
	cartons = [
		frappe._dict(
			idx=1, colour="Black", size="32", inseam=None, carton_from=1, carton_to=3, pcs_per_carton=10
		)
	]
	warnings = shade.carton_shades(cartons, fake, variant_key)
	check(
		"Packing List: carton row shows both shades, carton 2 mixes them",
		cartons[0].shade == "Shade A, Shade B" and warnings and "carton 2 (" in warnings[0],
		(cartons[0].shade, warnings),
	)
	cartons = [
		frappe._dict(
			idx=1, colour="Black", size="32", inseam=None, carton_from=1, carton_to=3, pcs_per_carton=5
		)
	]
	warnings = shade.carton_shades(cartons, fake, variant_key)
	check("Cartons that hold one shade each: no warning", not warnings, warnings)
	packing = frappe.get_all("Packing List", filters={"docstatus": 1}, limit=1, pluck="name")
	if packing:
		html = frappe.get_print("Packing List", packing[0], "Packing List")
		check("Packing List print has a Shade column", ">Shade<" in html, packing[0])

	# --- reports -----------------------------------------------------------------------------
	from velocity_ctp.api.trace import build_trace
	from velocity_ctp.velocity_ctp.report.cutting_report.cutting_report import execute as cutting_report
	from velocity_ctp.velocity_ctp.report.process_movement_report.process_movement_report import (
		execute as movement_report,
	)

	_cols, data = cutting_report(
		frappe._dict(from_date=add_days(nowdate(), -3650), to_date=add_days(nowdate(), 30))
	)[:2]
	shown = {r.get("batch_no"): r.get("shade") for r in data}
	check(
		"Cutting Report shows the shade per batch",
		shown.get("DNM12-L01-SA") == "Shade A" and shown.get("DNM12-L02-SB") == "Shade B",
		{k: v for k, v in shown.items() if k in SHADES},
	)
	trace = build_trace(ORDER)
	details = " ".join(d.get("details") or "" for s in trace["sections"] for d in s["docs"])
	check("Order Trace shows the shade on markers and bundles", "shade Shade A" in details, details[:200])
	_cols, rows = movement_report(
		frappe._dict(
			from_date=add_days(nowdate(), -3650), to_date=add_days(nowdate(), 30), garment_order=ORDER
		)
	)[:2]
	check(
		"Process Movement Report shows the bundle shade",
		rows and any(r.get("shade") in ("Shade A", "Shade B") for r in rows),
		rows[:1],
	)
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
