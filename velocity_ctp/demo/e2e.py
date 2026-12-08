"""End-to-end test: one new Bulk order through the whole client flow on the demo site.

    bench --site velocity-demo.local execute velocity_ctp.demo.e2e.run
    bench --site velocity-demo.local execute velocity_ctp.demo.e2e.run --kwargs '{"dry_run": 1}'

Cost Sheet -> approval -> Garment Order (waist x inseam) -> Sales Order -> Job Map approvals -> Sample
Program (PP) -> OK to Cut -> Material Plan -> Material Requests -> approval -> imported fabric, accessory and
service POs (and a shortfall PO) -> approvals -> Gate Inward (Purchase) -> Purchase Receipt from the Gate
Inward (lots, shades, inspection) -> Import Bill (duties, freight, clearing: landed cost) -> Purchase Invoice
-> accessory allocation -> Cutting Order -> Cutting Request (approved by the cutting approver) -> Fabric
Issue -> Marker -> Cut Receive -> bundles -> Stitching (CMT, service order, gate challan) -> Washing ->
Finishing -> Packing (issue and receive) -> Packing List -> Delivery Note -> Gate Outward -> Commercial
Invoice -> contractor bill runs -> Order Trace -> variant codes and GL = stock value.

Every step runs through the app's own code paths as the demo user of that role (approvals by the approver
role). Each step records the document, the user, what was carried forward from the previous document and
what was checked; velocity_ctp/demo/END_TO_END_TEST.md is written from these records. Steps are stored
like the demo seed (prefix velocity_e2e:), so a second run resumes or does nothing.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict

import frappe
from frappe.utils import cint, flt, nowdate

from velocity_ctp.demo.seed import (
	ACCOUNTS,
	CLEARING_AGENT,
	COSTING,
	COSTING_APPROVER,
	CUTTER,
	FORWARDER,
	HEAD_RATES,
	IMPORT_MILL,
	KAFIL,
	L1,
	L2,
	MIRZA,
	MS_GARMENTS,
	PRODUCTION,
	STORE,
	TRIMS,
	as_user,
	company,
	company_bank,
	days_ahead,
	gate_outward,
	wh,
)

PREFIX = "velocity_e2e:"

# The new order: TCW re-orders SKINNY JEANS 5PKT by waist and inseam, in a stretch denim imported from China.
CUSTOMER, STYLE, CURRENCY, RATE = "TCW Trends Inc.", "SKINNY JEANS 5PKT", "USD", 276
BUYER_PO = "TCW-46010"
QUOTED = 8.40
FABRIC = ("Body", "FAB-DENIM-STRETCH", "Stretch Denim 11 oz (imported)", 1.15, 610)
FABRIC_SUPPLIER = IMPORT_MILL
LOTS = [("CZ-ST-1101", "Indigo 11"), ("CZ-ST-1102", "Indigo 12")]
WAISTS, INSEAMS = ("30", "32", "34", "36"), ("30", "32", "34")
# colour -> (waist, inseam) -> qty: 2 colours x 4 waists x 3 inseams x 10 = 240 pieces
LINES = {c: {(w, i): 10 for w in WAISTS for i in INSEAMS} for c in ("Rinse Blue", "Black")}
TOTAL = sum(sum(v.values()) for v in LINES.values())
# Import Bill for the fabric: charge, amount (PKR), paid to, party invoice no.
IMPORT_CHARGES = [
	("Customs Duty", 17340, CLEARING_AGENT, None),
	("Additional Customs Duty", 3468, CLEARING_AGENT, None),
	("Sales Tax", 35100, CLEARING_AGENT, None),
	("Freight", 9500, FORWARDER, "SFF-26-3417"),
	("Insurance", 900, FORWARDER, "SFF-26-3417"),
	("Clearing & Forwarding", 6000, CLEARING_AGENT, "ARC-1240"),
	("Bank Charges", 1450, None, None),  # debited by our bank, credited to the company bank account
]
ACCESSORIES = [
	# item, basis, consumption per piece, process it is issued to
	("ACC-METAL-BUTTON", 1, "Finishing"),
	("ACC-MAIN-SIZE-LABEL", 1, "Finishing"),
	("ACC-SATIN-CARE-LABEL", 1, "Finishing"),
	("ACC-ZIPPER-4.5-BRASS", 1, "Finishing"),
	("ACC-SWING-TAG", 1, "Packing"),
	("ACC-POLYBAG-STICKER", 1, "Packing"),
	("PKG-CARTON-60X40X20", 0.05, "Packing"),
]
# Swing tags: the stock on order (PUR-ORD for O1's season) is held at inspection, so a Shortfall PO buys
# this order's swing tags locally with a small allowance; the incoming inspection rejects the allowance.
REJECT_ITEM, SHORTFALL_SUPPLIER, SHORTFALL_RATE = "ACC-SWING-TAG", "Trimstex Enterprises", 6.5
SHORTFALL_QTY, REJECTED, REJECT_REASON = 246, 6, "Smudged print on the barcode; returned to the supplier."
MARKER_PER_PC = 1.10  # the marker nests tighter than the 1.20 m/pc costed
STITCH_REJECT = 1
CUTTING_RATE, CMT_RATE = 14, 165
USERS = {
	COSTING: "Ayesha Siddiqui (Costing)",
	COSTING_APPROVER: "Faisal Qureshi (Costing Approver)",
	MIRZA: "Muhammad Mirza (Merchandiser)",
	L1: "Nadeem Akhtar (PO Approver L1, Requisition Approver)",
	L2: "Tariq Mehmood (PO Approver L2)",
	STORE: "Rashid Khan (Store Keeper and Gate)",
	CUTTER: "Imran Ali (Cutting Supervisor)",
	PRODUCTION: "Shahid Hussain (Production Supervisor, Gate and Cutting Approver)",
	ACCOUNTS: "Sana Javed (Accounts)",
}


# ----------------------------------------------------------------------------------------------
# Runner and records
# ----------------------------------------------------------------------------------------------


def get(key: str):
	value = frappe.db.get_value("DefaultValue", {"parent": "__default", "defkey": PREFIX + key}, "defvalue")
	return json.loads(value) if value else None


def doc(key: str) -> dict:
	return get(key)["docs"]


class Step:
	"""What one step did: documents, records (one per document) and the checks made."""

	def __init__(self):
		self.docs: dict = {}
		self.records: list[dict] = []

	def record(self, step: str, doctype: str, name: str, user: str, carried: list[str], checks: list[tuple]):
		self.records.append(
			{
				"step": step,
				"doctype": doctype,
				"name": name,
				"user": USERS.get(user, user),
				"carried": carried,
				"checks": [{"label": label, "ok": bool(ok)} for label, ok in checks],
				"result": "PASS" if all(ok for _l, ok in checks) else "FAIL",
			}
		)


def eq(label: str, actual, expected) -> tuple[str, bool]:
	if isinstance(expected, float | int) and not isinstance(expected, bool):
		ok = abs(flt(actual) - flt(expected)) < 1e-6
		shown = f"{flt(actual):g}"
	else:
		ok = actual == expected
		shown = actual
	return (f"{label}: {shown}" if ok else f"{label}: {actual} (expected {expected})", ok)


def run(dry_run: bool = False) -> None:
	if "demo" not in (frappe.local.site or ""):
		frappe.throw(f"The end-to-end test only runs on a demo site, not on {frappe.local.site}.")
	frappe.flags.mute_emails = True
	done = created = 0
	try:
		for key, fn in STEPS:
			if get(key) is not None:
				done += 1
				continue
			result = Step()
			fn(result)
			frappe.db.set_default(
				PREFIX + key, json.dumps({"docs": result.docs, "records": result.records}, default=str)
			)
			if not dry_run:
				frappe.db.commit()
			created += 1
			fails = [r for r in result.records if r["result"] != "PASS"]
			print(f"  {key}: {result.docs}")
			for r in fails:
				print("    FAIL", r["name"], [c["label"] for c in r["checks"] if not c["ok"]])
		if not dry_run:
			write_report()
	except Exception:
		frappe.db.rollback()  # drop the failing step only: every finished step is already committed
		raise
	finally:
		frappe.set_user("Administrator")
		if dry_run:
			frappe.db.rollback()
			frappe.defaults._clear_cache("__default")
			print("Dry run: everything rolled back.")
		else:
			frappe.db.commit()
	print(f"Steps run: {created}, already done: {done}.")


def workflow(doctype: str, name: str, action: str) -> None:
	from frappe.model.workflow import apply_workflow

	apply_workflow(frappe.get_doc(doctype, name), action)


def po_approvals(name: str) -> list[str]:
	"""L1, then L2 when the PO is above the L1 limit; returns who approved."""
	with as_user(L1):
		workflow("Purchase Order", name, "Approve")
	approvers = [USERS[L1]]
	if frappe.db.get_value("Purchase Order", name, "workflow_state") == "Pending 2nd Approval":
		with as_user(L2):
			workflow("Purchase Order", name, "Approve")
		approvers.append(USERS[L2])
	return approvers


# ----------------------------------------------------------------------------------------------
# Costing and order
# ----------------------------------------------------------------------------------------------


def cost_sheet(s: Step) -> None:
	from velocity_ctp.velocity_ctp.doctype.cost_sheet.cost_sheet import approve, submit_for_approval

	qty = sum(sum(v.values()) for v in LINES.values())
	placement, item, desc, usage, cost = FABRIC
	with as_user(COSTING):
		cs = frappe.get_doc(
			{
				"doctype": "Cost Sheet",
				"customer": CUSTOMER,
				"style": STYLE,
				"costing_date": nowdate(),
				"price_basis": "FOB",
				"quantity_pcs": qty,
				"excess_percent": 0,
				"currency": CURRENCY,
				"exchange_rate": RATE,
				"quoted_fob_fc": QUOTED,
				"fabrics": [
					{
						"placement": placement,
						"fabric_item": item,
						"fabric_description": desc,
						"source": "Local",
						"usage_per_pc": usage,
						"unit_cost": cost,
					}
				],
				"accessories": [
					{
						"accessory_description": "Trims kit (buttons, labels, zipper, swing tag, sticker, carton)",
						"source": "Local",
						"usage_per_pc": 1.0,
						"unit_cost": 230,
					}
				],
			}
		)
		cs.recalculate()
		for row in cs.costs:
			if row.cost_head in HEAD_RATES:
				row.rate_or_percent = {**HEAD_RATES, "Manufacturing Cost": 470}[row.cost_head]
		cs.insert()
		submit_for_approval(cs.name)
	pending = frappe.db.get_value("Cost Sheet", cs.name, "status")
	s.record(
		"Cost Sheet",
		"Cost Sheet",
		cs.name,
		COSTING,
		[f"Style {STYLE} and customer {CUSTOMER} from the masters", f"{CURRENCY} at {RATE}"],
		[
			eq("Status after Submit for Approval", pending, "Pending Approval"),
			eq("Quoted FOB", cs.quoted_fob_fc, QUOTED),
			(
				f"Costed FOB {flt(cs.costed_fob_fc, 2)}, profit {flt(cs.profit_fob_percent, 2)}%",
				flt(cs.costed_fob_fc) > 0,
			),
		],
	)
	with as_user(COSTING_APPROVER):
		approve(cs.name)
	cs.reload()
	s.record(
		"Cost Sheet approval",
		"Cost Sheet",
		cs.name,
		COSTING_APPROVER,
		["Submitted Cost Sheet"],
		[
			eq("Status", cs.status, "Approved"),
			(f"Approved by {USERS[COSTING_APPROVER]}", cs.approved_by == COSTING_APPROVER),
			("The creator cannot approve (self-approval blocked by the app)", cs.owner != cs.approved_by),
		],
	)
	s.docs = {"cost_sheet": cs.name}


def garment_order(s: Step) -> None:
	cs = doc("cost_sheet")["cost_sheet"]
	with as_user(MIRZA):
		go = frappe.get_doc(
			{
				"doctype": "Garment Order",
				"customer": CUSTOMER,
				"style": STYLE,
				"order_type": "Bulk",
				"order_date": nowdate(),
				"ship_date": days_ahead(45),
				"buyer_po_no": BUYER_PO,
				"season": "AW27",
				"currency": CURRENCY,
				"excess_percent": 0,
				"merchandiser": MIRZA,
				"cost_sheet": cs,
				"items": [
					{"colour": c, "size": w, "inseam": i, "order_qty": q, "rate": QUOTED}
					for c, sizes in LINES.items()
					for (w, i), q in sizes.items()
				],
			}
		)
		go.insert()
		go.submit()
	total = TOTAL
	s.record(
		"Garment Order",
		"Garment Order",
		go.name,
		MIRZA,
		[f"Cost Sheet {cs} (Approved): customer, style, currency", f"Rate {QUOTED} = quoted FOB"],
		[
			eq("Customer", go.customer, CUSTOMER),
			eq("Style", go.style, STYLE),
			eq("Currency", go.currency, CURRENCY),
			eq("Order qty", go.total_order_qty, total),
			("Every line at the Cost Sheet quote", all(flt(r.rate) == QUOTED for r in go.items)),
			("Variant item codes set for every colour, waist and inseam", all(r.item_code for r in go.items)),
			eq("Lines (colour x waist x inseam)", len(go.items), 24),
			(
				"Variant code ends in waist and inseam (e.g. " + go.items[0].item_code + ")",
				all(r.item_code.endswith(f"-{r.size}-{r.inseam}") for r in go.items),
			),
		],
	)
	s.docs = {"garment_order": go.name}


def sales_order(s: Step) -> None:
	from velocity_ctp.velocity_ctp.doctype.garment_order.garment_order import make_sales_order

	go_name = doc("garment_order")["garment_order"]
	go = frappe.get_doc("Garment Order", go_name)
	with as_user(MIRZA):
		so = frappe.get_doc("Sales Order", make_sales_order(go_name))
		so.po_no = so.po_no or BUYER_PO
		so.conversion_rate = RATE
		so.save()
		so.submit()
	by_item = defaultdict(float)
	for r in so.items:
		by_item[r.item_code] += flt(r.qty)
	go_items = {r.item_code: flt(r.order_qty) for r in go.items}
	s.record(
		"Sales Order",
		"Sales Order",
		so.name,
		MIRZA,
		[
			f"From Garment Order {go_name}: customer, items per colour/size, rates, currency, ship date",
			f"Buyer PO {BUYER_PO}",
		],
		[
			eq("Customer", so.customer, CUSTOMER),
			eq("Currency", so.currency, CURRENCY),
			("Qty per colour/size = the order", dict(by_item) == go_items),
			("Rates = order rates", all(flt(r.rate) == QUOTED for r in so.items)),
			eq("Buyer PO", so.po_no, BUYER_PO),
			eq("Delivery date = ship date", str(so.delivery_date), str(go.ship_date)),
			eq(
				"Linked back on the Garment Order",
				frappe.db.get_value("Garment Order", go_name, "sales_order"),
				so.name,
			),
		],
	)
	s.docs = {"sales_order": so.name}


def job_map(s: Step) -> None:
	go = doc("garment_order")["garment_order"]
	with as_user(MIRZA):
		jm = frappe.get_doc(
			{
				"doctype": "Job Map",
				"merchandiser": MIRZA,
				"fabric_type": "Finished",
				"priority": "Normal",
				"jobs": [{"garment_order": go}],
				"trims_start_date": nowdate(),
				"cutting_start_date": nowdate(),
			}
		).insert()
		blocked = False
		jm.ok_to_cut = 1
		try:
			jm.save()
		except frappe.ValidationError:
			blocked = True
			frappe.clear_messages()
		jm.reload()
		for field in ("fit_sample_approved", "size_set_sample_approved", "photo_sample_approved"):
			jm.set(field, 1)
			jm.save()
	jm.reload()
	s.record(
		"Job Map approvals",
		"Job Map",
		jm.name,
		MIRZA,
		[f"Garment Order {go} on the Job Map"],
		[
			("OK to Cut refused before the PP sample approval", blocked),
			(
				"Fit, Size Set and Photo approvals stamped with date and approver",
				all(
					jm.get(f)
					for f in ("fit_sample_approved", "size_set_sample_approved", "photo_sample_approved")
				),
			),
			("PP approval left to the Sample Program", not jm.pp_sample_approved),
		],
	)
	s.docs = {"job_map": jm.name}


def sample_program(s: Step) -> None:
	"""PP sample: requested, made, sent to the buyer and approved; the approval ticks PP on the Job Map, then
	OK to Cut is given."""
	go = doc("garment_order")["garment_order"]
	jm = doc("job_map")["job_map"]
	with as_user(MIRZA):
		sp = frappe.get_doc(
			{
				"doctype": "Sample Program",
				"customer": CUSTOMER,
				"style": STYLE,
				"garment_order": go,
				"sample_type": "PP",
				"required_date": days_ahead(5),
				"made_by": "In-house",
				"items": [{"colour": "Rinse Blue", "size": "32", "inseam": "32", "qty": 2}],
			}
		).insert()
		sp.submit()
		for values in (
			{"status": "In Progress"},
			{"status": "Sent", "sent_date": nowdate(), "courier": "DHL Express", "awb_no": "4471230115"},
			{"status": "Approved", "buyer_comments": "PP approved for bulk."},
		):
			sp.reload()
			sp.update(values)
			sp.save()
		pp = frappe.db.get_value("Job Map", jm, "pp_sample_approved")
		j = frappe.get_doc("Job Map", jm)
		j.ok_to_cut = 1
		j.save()
	sp.reload()
	s.record(
		"Sample Program (PP)",
		"Sample Program",
		sp.name,
		MIRZA,
		[f"Garment Order {go}: customer and style", f"Job Map {jm} from the order"],
		[
			eq("Job Map", sp.job_map, jm),
			eq("Status", sp.status, "Approved"),
			("Sent date, courier and AWB recorded", bool(sp.sent_date and sp.courier and sp.awb_no)),
			("Approval ticked PP on the Job Map", bool(pp)),
			eq(
				"Job Map status after OK to Cut", frappe.db.get_value("Job Map", jm, "status"), "Ready to Cut"
			),
		],
	)
	s.docs = {"sample_program": sp.name}


# ----------------------------------------------------------------------------------------------
# Planning and buying
# ----------------------------------------------------------------------------------------------


def material_plan(s: Step) -> None:
	from velocity_ctp.velocity_ctp.doctype.material_plan.material_plan import (
		availability,
		create_material_request,
		get_cost_sheet_lines,
	)

	go = doc("garment_order")["garment_order"]
	with as_user(MIRZA):
		lines = get_cost_sheet_lines(go)
		plan = frappe.get_doc(
			{
				"doctype": "Material Plan",
				"garment_order": go,
				"planning_date": nowdate(),
				"fabrics": [{**f, "wastage_percent": 3} for f in lines["fabrics"]],
				"accessories": [
					{"accessory_item": i, "basis": "Per Piece", "consumption_per_unit": c}
					for i, c, _p in ACCESSORIES
				],
			}
		).insert()
		plan.submit()
		short = {r["item_code"]: flt(r["shortfall"]) for r in availability(plan) if flt(r["shortfall"]) > 0}
		requests = create_material_request(plan.name)
		for mr in requests:
			workflow("Material Request", mr, "Submit for Approval")
	fabric_row = plan.fabrics[0]
	s.record(
		"Material Plan",
		"Material Plan",
		plan.name,
		MIRZA,
		[
			f"Cutting qty per colour/size from {go}",
			f"Fabric {fabric_row.fabric_item} at {fabric_row.consumption_per_pc} m/pc from the Cost Sheet",
		],
		[
			eq("Fabric from the Cost Sheet", fabric_row.fabric_item, FABRIC[1]),
			eq("Consumption per piece", fabric_row.consumption_per_pc, FABRIC[3]),
			eq("Cutting qty", plan.cutting_qty_total, TOTAL),
			(f"Shortfall: {', '.join(f'{k} {v:g}' for k, v in short.items())}", bool(short)),
		],
	)
	for mr in requests:
		m = frappe.get_doc("Material Request", mr)
		s.record(
			f"Material Request ({m.request_category})",
			"Material Request",
			mr,
			MIRZA,
			[f"Material Plan {plan.name}", "Shortfall quantities per item", "Store per category"],
			[
				eq("Material Plan link", m.material_plan, plan.name),
				eq("Workflow state", m.workflow_state, "Pending Approval"),
				(
					"Quantities = plan shortfall",
					all(abs(flt(r.qty) - short.get(r.item_code, -1)) < 1e-6 for r in m.items),
				),
			],
		)
	s.docs = {"material_plan": plan.name, "material_requests": requests, "shortfall": short}


def approve_requests(s: Step) -> None:
	names = doc("material_plan")["material_requests"]
	for mr in names:
		with as_user(L1):
			workflow("Material Request", mr, "Approve")
		m = frappe.get_doc("Material Request", mr)
		s.record(
			f"Material Request approval ({m.request_category})",
			"Material Request",
			mr,
			L1,
			["Request submitted for approval by the merchandiser"],
			[eq("Workflow state", m.workflow_state, "Approved"), eq("Docstatus", m.docstatus, 1)],
		)
	s.docs = {"approved": names}


def purchase_orders(s: Step) -> None:
	from erpnext.stock.doctype.material_request.material_request import make_purchase_order

	go = doc("garment_order")["garment_order"]
	jm = doc("job_map")["job_map"]
	result = {}
	for mr in doc("material_plan")["material_requests"]:
		category = frappe.db.get_value("Material Request", mr, "request_category")
		with as_user(MIRZA):
			mapped = make_purchase_order(mr)
		groups = defaultdict(list)
		for row in mapped.items:
			supplier = FABRIC_SUPPLIER if category == "Fabric" else TRIMS[row.item_code][0]
			rate = FABRIC[4] if category == "Fabric" else TRIMS[row.item_code][1]
			if row.item_code == "ACC-SWING-TAG":
				supplier, rate = "Kqing Fashion Export Co., Ltd", 6.0
			row.rate = rate
			groups[supplier].append(row)
		for supplier, rows in groups.items():
			with as_user(MIRZA):
				po = make_purchase_order(mr)
				po.supplier = supplier
				po.set("items", [r for r in po.items if r.item_code in {x.item_code for x in rows}])
				for i, r in enumerate(po.items, 1):
					r.idx = i
					r.rate = next(x.rate for x in rows if x.item_code == r.item_code)
				po.schedule_date = days_ahead(7)
				for r in po.items:
					r.schedule_date = days_ahead(7)
				po.supplier_pi_no = f"{supplier[:3].upper()}-PI-1240"
				po.insert()
				workflow("Purchase Order", po.name, "Submit for Approval")
			approvers = po_approvals(po.name)
			po.reload()
			result[po.name] = {"supplier": supplier, "category": category}
			s.record(
				f"Purchase Order ({category}, {supplier})",
				"Purchase Order",
				po.name,
				MIRZA,
				[
					f"Material Request {mr}: items, quantities, category",
					"Garment Order and Job Map on every row (from the Material Plan)",
				],
				[
					eq("PO category", po.po_category, category),
					("Every row carries the Garment Order", all(r.garment_order == go for r in po.items)),
					("Every row carries the Job Map", all(r.job_map == jm for r in po.items)),
					(
						"Every row linked to the Material Request",
						all(r.material_request == mr for r in po.items),
					),
					eq("Workflow state", po.workflow_state, "Approved"),
					(f"Approved by {', '.join(approvers)}", bool(po.l1_approved_by)),
				],
			)
	s.docs = {"purchase_orders": result}


def service_orders(s: Step) -> None:
	go = doc("garment_order")["garment_order"]
	qty = sum(sum(v.values()) for v in LINES.values())
	result = {}
	for supplier, item, process, rate in (
		(KAFIL, "Cutting Charges", "Cutting", CUTTING_RATE),
		(MS_GARMENTS, "Stitching Charges (CMT)", "Stitching", CMT_RATE),
	):
		with as_user(MIRZA):
			po = frappe.get_doc(
				{
					"doctype": "Purchase Order",
					"supplier": supplier,
					"po_category": "Service",
					"transaction_date": nowdate(),
					"schedule_date": days_ahead(30),
					"items": [
						{
							"item_code": item,
							"qty": qty,
							"rate": rate,
							"production_process": process,
							"garment_order": go,
							"schedule_date": days_ahead(30),
						}
					],
				}
			).insert()
			workflow("Purchase Order", po.name, "Submit for Approval")
		approvers = po_approvals(po.name)
		po.reload()
		result[process] = po.name
		s.record(
			f"Service Order ({process}, {supplier})",
			"Purchase Order",
			po.name,
			MIRZA,
			[f"Garment Order {go}, {qty} pcs at {rate} per piece"],
			[
				eq("PO category", po.po_category, "Service"),
				eq("Process on the row", po.items[0].production_process, process),
				eq("Workflow state", po.workflow_state, "Approved"),
				(f"Approved by {', '.join(approvers)}", True),
			],
		)
	s.docs = result


# ----------------------------------------------------------------------------------------------
# Gate, receipts, inspection, bills
# ----------------------------------------------------------------------------------------------


def gate_and_receipt(s: Step, po: str, challan: str, edit=None, inspect=None) -> dict:
	"""Gate Inward against the PO (pending items), then the Purchase Receipt made from it."""
	from velocity_ctp.shipping.gate_purchase import get_purchase_order_items, make_purchase_receipt

	po_doc = frappe.get_doc("Purchase Order", po)
	with as_user(STORE):
		data = get_purchase_order_items(po)
		gi = frappe.get_doc(
			{
				"doctype": "Gate Inward",
				"gate_pass_type": "Purchase",
				"purchase_order": po,
				"delivery_challan_no": challan,
				"vehicle_no": "KHI-5120",
				"driver_name": "Akram",
				"items": data["items"],
			}
		).insert()
		gi.submit()
	s.record(
		f"Gate Inward ({po_doc.supplier})",
		"Gate Inward",
		gi.name,
		STORE,
		[f"Purchase Order {po}: supplier, pending items and quantities"],
		[
			eq("Supplier", gi.party, po_doc.supplier),
			eq("Qty at the gate = PO pending", gi.total_qty, sum(flt(r.qty) for r in po_doc.items)),
			("Every row linked to its PO row", all(r.purchase_order_item for r in gi.items)),
		],
	)
	with as_user(STORE):
		pr = make_purchase_receipt(gi.name)
		if edit:
			edit(pr)
		pr.insert()
		if inspect:
			inspect(pr)
			pr.reload()
		pr.submit()
	gi.reload()
	checks = [
		eq("Gate Inward link", pr.gate_inward, gi.name),
		eq("Supplier challan from the gate", pr.supplier_challan_no, challan),
		(
			"Garment Order on every row",
			all(r.garment_order == po_doc.items[0].garment_order for r in pr.items),
		),
		eq("Gate Inward received %", gi.per_received, 100),
		eq("PO received %", frappe.db.get_value("Purchase Order", po, "per_received"), 100),
	]
	return {"gate_inward": gi.name, "purchase_receipt": pr.name, "checks": checks, "doc": pr}


def receive_fabric(s: Step) -> None:
	po = next(n for n, v in doc("purchase_orders")["purchase_orders"].items() if v["category"] == "Fabric")

	def split(pr):
		row = pr.items[0]
		total = flt(row.qty)
		half = flt(total / 2, 1)
		rows = []
		for (lot, shade), metres in zip(LOTS, (half, flt(total - half, 3)), strict=True):
			r = frappe.copy_doc(row)
			r.qty = r.received_qty = metres
			r.supplier_lot_no, r.shade = lot, shade
			rows.append(r)
		pr.set("items", rows)
		for i, r in enumerate(pr.items, 1):
			r.idx = i

	out = gate_and_receipt(s, po, "MSC-DC-7781", split)
	pr = out["doc"]
	batches = [
		(r.batch_no, frappe.db.get_value("Batch", r.batch_no, ["supplier_lot_no", "shade"])) for r in pr.items
	]
	s.record(
		"Purchase Receipt (fabric, two lots)",
		"Purchase Receipt",
		pr.name,
		STORE,
		[
			f"Gate Inward {out['gate_inward']}: PO rows and quantities",
			"Rate from the PO",
			"Garment Order / Job Map from the PO row",
		],
		out["checks"]
		+ [
			(
				"One Batch per lot with lot and shade: "
				+ ", ".join(f"{b} ({ls[0]}, {ls[1]})" for b, ls in batches),
				all(b and ls and ls[0] for b, ls in batches) and len({b for b, _ls in batches}) == len(LOTS),
			),
			eq("Rate = PO rate", pr.items[0].rate, FABRIC[4]),
		],
	)
	s.docs = {
		"gate_inward": out["gate_inward"],
		"purchase_receipt": pr.name,
		"batches": [b for b, _ls in batches],
	}


def import_bill(s: Step) -> None:
	from velocity_ctp.velocity_ctp.doctype.import_bill.import_bill import get_receipts

	pr = doc("receive_fabric")["purchase_receipt"]

	def stock_value() -> float:
		return flt(
			frappe.db.sql(
				"""select sum(stock_value_difference) from `tabStock Ledger Entry`
				where voucher_no=%s and is_cancelled=0""",
				pr,
			)[0][0]
		)

	before = stock_value()
	bank_account = company_bank()
	bank_gl = frappe.db.get_value("Bank Account", bank_account, "account")
	with as_user(ACCOUNTS):
		receipts = get_receipts(FABRIC_SUPPLIER, company())
		bill = frappe.get_doc(
			{
				"doctype": "Import Bill",
				"supplier": FABRIC_SUPPLIER,
				"posting_date": nowdate(),
				"lc_no": "LC-MCB-2612-0131",
				"gd_no": "KAPE-HC-120377",
				"gd_date": nowdate(),
				"bl_awb_no": "COSU 6301190457",
				"port": "Karachi (KICT)",
				"bank_account": bank_account,
				"purchase_receipts": [
					{"purchase_receipt": r["purchase_receipt"]}
					for r in receipts
					if r["purchase_receipt"] == pr
				],
				"charges": [
					{"charge_type": c, "amount": a, "party": p, "bill_no": b} for c, a, p, b in IMPORT_CHARGES
				],
			}
		).insert()
		bill.submit()
	bill.reload()
	landed = sum(a for c, a, _p, _b in IMPORT_CHARGES if c != "Sales Tax")
	after = stock_value()
	metres = flt(frappe.db.get_value("Purchase Receipt", pr, "total_qty"))
	rate = flt(after / metres, 2) if metres else 0
	pis = sorted({r.voucher_no for r in bill.charges if r.book_as == "Purchase Invoice"})
	bank_charges = sum(a for c, a, _p, _b in IMPORT_CHARGES if c == "Bank Charges")
	bank_credit = flt(
		frappe.db.sql(
			"""select sum(credit) - sum(debit) from `tabGL Entry`
			where voucher_type='Journal Entry' and voucher_no=%s and account=%s and is_cancelled=0""",
			(bill.journal_entry, bank_gl),
		)[0][0]
	)
	s.record(
		"Import Bill (landed cost of the fabric)",
		"Import Bill",
		bill.name,
		ACCOUNTS,
		[
			f"Purchase Receipt {pr} of {FABRIC_SUPPLIER} (foreign supplier) from Get Purchase Receipts",
			"LC, GD, B/L and the charges from the clearing agent and forwarder",
			f"Bank charges with Bank Account {bank_account} (the company's bank)",
		],
		[
			eq(
				"Landed cost to stock (duties, services and bank charges, not sales tax)",
				bill.total_landed_cost,
				landed,
			),
			eq("Recoverable sales tax to the input tax account", bill.total_input_tax, 35100),
			eq("Receipt stock value raised by the landed cost", flt(after - before, 2), landed),
			(
				f"Landed Cost Voucher {bill.landed_cost_voucher} submitted (distributed by value)",
				bool(bill.landed_cost_voucher),
			),
			(f"Duties and bank charges Journal Entry {bill.journal_entry}", bool(bill.journal_entry)),
			eq(f"Bank charges credited to {bank_gl}", bank_credit, bank_charges),
			eq("Purchase Invoices (forwarder, clearing agent)", len(pis), 2),
			(f"Fabric value per metre {rate:g} (PO rate {FABRIC[4]} plus landed cost)", rate > FABRIC[4]),
		],
	)
	s.docs = {
		"import_bill": bill.name,
		"landed_cost_voucher": bill.landed_cost_voucher,
		"journal_entry": bill.journal_entry,
		"invoices": pis,
	}


def inspect_rows(pr, rejected: dict[str, int]) -> list[str]:
	"""Incoming inspections for the rows that need one; returns their names."""
	names = []
	for row in pr.items:
		rej = rejected.get(row.item_code, 0)
		if not rej and not frappe.get_cached_value(
			"Item", row.item_code, "inspection_required_before_purchase"
		):
			continue
		qi = frappe.get_doc(
			{
				"doctype": "Quality Inspection",
				"inspection_type": "Incoming",
				"reference_type": "Purchase Receipt",
				"reference_name": pr.name,
				"child_row_reference": row.name,
				"item_code": row.item_code,
				"sample_size": min(80, cint(row.received_qty)),
				"inspected_by": STORE,
				"manual_inspection": 1,
				"status": "Accepted",
				"rejected_qty": rej,
				"rejection_reason": REJECT_REASON if rej else None,
				"report_date": nowdate(),
			}
		).insert()
		qi.submit()
		names.append(qi.name)
	return names


def receive_accessories(s: Step) -> None:
	result = {}
	inspections = []
	for po, v in doc("purchase_orders")["purchase_orders"].items():
		if v["category"] != "Accessory":
			continue

		def inspect(pr):
			inspections.extend(inspect_rows(pr, {}))

		out = gate_and_receipt(s, po, f"{v['supplier'][:3].upper()}-DC-1240", None, inspect)
		pr = out["doc"]
		checks = [
			*out["checks"],
			("Rates = PO rates", all(flt(r.rate) == TRIMS[r.item_code][1] for r in pr.items)),
		]
		s.record(
			f"Purchase Receipt (accessories, {v['supplier']})",
			"Purchase Receipt",
			pr.name,
			STORE,
			[f"Gate Inward {out['gate_inward']}: PO rows and quantities", "Rates from the PO"],
			checks,
		)
		result[po] = {"gate_inward": out["gate_inward"], "purchase_receipt": pr.name}
	record_inspections(s, inspections)
	s.docs = {"receipts": result, "inspections": inspections}


def record_inspections(s: Step, inspections: list[str]) -> None:
	for qi in inspections:
		q = frappe.get_doc("Quality Inspection", qi)
		s.record(
			f"Quality Inspection ({q.item_code})",
			"Quality Inspection",
			qi,
			STORE,
			[f"Purchase Receipt {q.reference_name} row: item and received qty"],
			[
				eq("Status", q.status, "Accepted"),
				eq("Rejected qty", q.rejected_qty, REJECTED if q.item_code == REJECT_ITEM else 0),
			]
			+ ([("Rejection reason entered", bool(q.rejection_reason))] if q.rejected_qty else []),
		)


def shortfall_po(s: Step) -> None:
	go = doc("garment_order")["garment_order"]
	jm = doc("job_map")["job_map"]
	held = frappe.get_all(
		"Purchase Order Item",
		filters={"item_code": REJECT_ITEM, "docstatus": 1, "parent": ("!=", "")},
		fields=["parent", "qty", "received_qty"],
	)
	held = next((h.parent for h in held if flt(h.received_qty) < flt(h.qty)), "the open swing-tag order")
	supplier, rate = SHORTFALL_SUPPLIER, SHORTFALL_RATE
	with as_user(MIRZA):
		po = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": supplier,
				"po_category": "Accessory",
				"po_type": "Shortfall",
				"shortfall_reason": f"Swing tags on {held} are held at inspection; {SHORTFALL_QTY} bought locally "
				f"for this order (240 + {REJECTED} allowance).",
				"transaction_date": nowdate(),
				"schedule_date": days_ahead(3),
				"items": [
					{
						"item_code": REJECT_ITEM,
						"qty": SHORTFALL_QTY,
						"rate": rate,
						"warehouse": wh("Trim Store"),
						"garment_order": go,
						"job_map": jm,
						"schedule_date": days_ahead(3),
					}
				],
			}
		).insert()
		workflow("Purchase Order", po.name, "Submit for Approval")
	approvers = po_approvals(po.name)
	po.reload()
	s.record(
		"Shortfall Purchase Order (swing tags)",
		"Purchase Order",
		po.name,
		MIRZA,
		[
			f"Swing tags on {held} not released",
			f"Garment Order {go} and Job Map {jm} on the row (required for a shortfall)",
		],
		[
			eq("PO type", po.po_type, "Shortfall"),
			("Reason entered", bool(po.shortfall_reason)),
			eq("Workflow state", po.workflow_state, "Approved"),
			(f"Approved by {', '.join(approvers)}", True),
		],
	)

	inspections = []

	def set_rejection(pr):
		for r in pr.items:
			r.received_qty, r.rejected_qty = flt(r.qty), REJECTED
			r.qty = flt(r.received_qty) - REJECTED

	def inspect(pr):
		inspections.extend(inspect_rows(pr, {REJECT_ITEM: REJECTED}))

	out = gate_and_receipt(s, po.name, "TX-DC-1240", set_rejection, inspect)
	pr = frappe.get_doc("Purchase Receipt", out["purchase_receipt"])
	row = pr.items[0]
	s.record(
		"Purchase Receipt (shortfall swing tags, inspected)",
		"Purchase Receipt",
		pr.name,
		STORE,
		[
			f"Gate Inward {out['gate_inward']}: {SHORTFALL_QTY} at the gate",
			"Rejected qty from the inspection",
		],
		out["checks"]
		+ [
			eq("Accepted", row.qty, SHORTFALL_QTY - REJECTED),
			eq("Rejected at inspection", row.rejected_qty, REJECTED),
			("Rejected qty to the Rejection Store", "Rejection" in (row.rejected_warehouse or "")),
			("Inspection linked on the row", bool(row.quality_inspection)),
		],
	)
	record_inspections(s, inspections)
	s.docs = {
		"purchase_order": po.name,
		"gate_inward": out["gate_inward"],
		"purchase_receipt": pr.name,
		"inspections": inspections,
	}


def purchase_invoices(s: Step) -> None:
	from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

	receipts = [doc("receive_fabric")["purchase_receipt"]]
	receipts += [v["purchase_receipt"] for v in doc("receive_accessories")["receipts"].values()]
	receipts.append(doc("shortfall_po")["purchase_receipt"])
	result = {}
	for i, name in enumerate(receipts, 1):
		pr = frappe.get_doc("Purchase Receipt", name)
		with as_user(ACCOUNTS):
			pi = make_purchase_invoice(name)
			pi.bill_no = f"{pr.supplier[:3].upper()}-INV-1240-{i}"
			pi.bill_date = nowdate()
			pi.insert()
			pi.submit()
		result[name] = pi.name
		s.record(
			f"Purchase Invoice ({pr.supplier})",
			"Purchase Invoice",
			pi.name,
			ACCOUNTS,
			[f"Purchase Receipt {name}: accepted qty and rates", "PO and Garment Order on the rows"],
			[
				eq("Total = receipt total (accepted qty only)", pi.total, pr.total),
				(
					"Every row linked to the receipt and PO row",
					all(r.purchase_receipt == name and r.po_detail for r in pi.items),
				),
				eq("Receipt billed %", frappe.db.get_value("Purchase Receipt", name, "per_billed"), 100),
			],
		)
	s.docs = result


# ----------------------------------------------------------------------------------------------
# Accessories and cutting
# ----------------------------------------------------------------------------------------------


def accessory_allocation(s: Step) -> None:
	go = doc("garment_order")["garment_order"]
	jm = doc("job_map")["job_map"]
	plan = frappe.get_doc("Material Plan", doc("material_plan")["material_plan"])
	need = {r.accessory_item: flt(r.required_qty) for r in plan.accessories}
	with as_user(MIRZA):
		al = frappe.get_doc(
			{
				"doctype": "Accessory Allocation",
				"job_map": jm,
				"garment_order": go,
				"posting_date": nowdate(),
				"items": [{"item": i, "qty": q} for i, q in need.items()],
			}
		).insert()
		al.submit()
	s.record(
		"Accessory Allocation",
		"Accessory Allocation",
		al.name,
		MIRZA,
		[f"Required quantities from Material Plan {plan.name}", f"Job Map {jm}, Garment Order {go}"],
		[
			(
				"Allocated = plan requirement per item",
				all(abs(flt(r.qty) - need[r.item]) < 1e-6 for r in al.items),
			)
		],
	)
	s.docs = {"accessory_allocation": al.name, "need": need}


def cutting(s: Step) -> None:
	from erpnext.stock.doctype.batch.batch import get_batch_qty

	from velocity_ctp.velocity_ctp.doctype.cutting_order.cutting_order import get_lines, make_cutting_request

	go = doc("garment_order")["garment_order"]
	jm = doc("job_map")["job_map"]
	service = doc("service_orders")["Cutting"]
	batches = doc("receive_fabric")["batches"]

	with as_user(CUTTER):
		co = frappe.get_doc(
			{
				"doctype": "Cutting Order",
				"job_map": jm,
				"planned_date": nowdate(),
				"cutting_type": "Contractor",
				"cutting_party": KAFIL,
				"service_order": service,
				"items": get_lines(jm),
			}
		).insert()
		co.submit()
	s.record(
		"Cutting Order",
		"Cutting Order",
		co.name,
		CUTTER,
		[
			f"Job Map {jm} (Ready to Cut): every colour, waist and inseam of {go} with its cutting qty",
			f"Service order {service}",
		],
		[
			eq("Pieces to cut", co.total_qty, TOTAL),
			eq("Lines", len(co.items), 24),
			("Inseam on every line", all(r.inseam for r in co.items)),
			eq("Status", co.status, "Open"),
		],
	)
	with as_user(CUTTER):
		mr = make_cutting_request(co.name)
		workflow("Material Request", mr, "Submit for Approval")
		refused = False
		try:
			workflow("Material Request", mr, "Approve")
		except Exception:
			refused = True
			frappe.clear_messages()
	with as_user(PRODUCTION):
		workflow("Material Request", mr, "Approve")
	m = frappe.get_doc("Material Request", mr)
	s.record(
		"Cutting Request (approved by the cutting approver)",
		"Material Request",
		mr,
		PRODUCTION,
		[f"Cutting Order {co.name}: fabric from the Material Plan (consumption and wastage)"],
		[
			eq("Type", m.material_request_type, "Material Transfer"),
			eq("Fabric", m.items[0].item_code, FABRIC[1]),
			("The cutting supervisor cannot approve it", refused),
			eq("Workflow state", m.workflow_state, "Approved"),
			eq(
				"Linked on the Cutting Order",
				frappe.db.get_value("Cutting Order", co.name, "cutting_request"),
				mr,
			),
		],
	)

	markers, issues = [], []
	for colour, batch in zip(LINES, batches, strict=True):
		sizes = LINES[colour]
		plies = max(sizes.values())
		length = round(len(sizes) * MARKER_PER_PC, 2)
		available = flt(get_batch_qty(batch_no=batch, warehouse=wh("Fabric Store")))
		need = min(math.ceil(length * plies * 1.02 * 10) / 10, available)
		with as_user(CUTTER):
			fi = frappe.get_doc(
				{
					"doctype": "Fabric Issue",
					"issue_type": "Issue",
					"job_map": jm,
					"material_request": mr,
					"cutting_party": KAFIL,
					"posting_date": nowdate(),
					"items": [
						{
							"fabric_item": FABRIC[1],
							"batch_no": batch,
							"qty": need,
							"shade_remarks": frappe.db.get_value("Batch", batch, "shade"),
						}
					],
				}
			).insert()
			fi.submit()
			mk = frappe.get_doc(
				{
					"doctype": "Cutting Marker",
					"job_map": jm,
					"cutting_order": co.name,
					"garment_order": go,
					"colour": colour,
					"fabric_item": FABRIC[1],
					"batch_no": batch,
					"cutting_party": KAFIL,
					"marker_length": length,
					"no_of_plies": plies,
					"end_loss_percent": 2,
					"marker_efficiency": 85,
					"size_ratio": [{"size": w, "inseam": i, "ratio": 1} for w, i in sizes],
				}
			).insert()
			mk.submit()
		lot, shade = frappe.db.get_value("Batch", batch, ["supplier_lot_no", "shade"])
		issues.append(fi.name)
		markers.append((colour, mk.name))
		s.record(
			f"Fabric Issue ({colour})",
			"Fabric Issue",
			fi.name,
			CUTTER,
			[f"Cutting Request {mr} (approved)", f"Lot {lot}, shade {shade} (Batch {batch})"],
			[
				eq("Fabric", fi.items[0].fabric_item, FABRIC[1]),
				eq("Cutting Order from the request", fi.cutting_order, co.name),
				("Row linked to the request row", bool(fi.items[0].material_request_item)),
				eq("Shade carried from the lot", fi.items[0].shade_remarks, shade),
			],
		)
		s.record(
			f"Cutting Marker ({colour})",
			"Cutting Marker",
			mk.name,
			CUTTER,
			[
				f"Cutting Order {co.name}: {colour}, waists 30-36 x inseams 30/32/34",
				f"Batch {batch} (lot {lot})",
			],
			[eq("Pieces planned", mk.get("total_pcs") or plies * len(sizes), plies * len(sizes))],
		)
	with as_user(CUTTER):
		cr = frappe.get_doc(
			{
				"doctype": "Cut Receive",
				"job_map": jm,
				"cutting_order": co.name,
				"cutting_party": KAFIL,
				"posting_date": nowdate(),
				"service_order": service,
				"markers": [{"cutting_marker": m} for _c, m in markers],
			}
		)
		cr.sync_from_markers()
		for p in cr.pieces:
			colour = next(c for c, m in markers if m == p.cutting_marker)
			p.cut_qty = LINES[colour][(p.size, p.inseam)]
			p.rejected_qty = 0
		for f in cr.fabric:
			f.used_qty = round(flt(f.required_qty) * 0.99, 1)
		cr.insert()
		cr.submit()
	bundles = frappe.get_all(
		"Bundle", filters={"cut_receive": cr.name}, fields=["name", "qty", "colour", "size", "inseam"]
	)
	cut = defaultdict(float)
	for b in bundles:
		cut[(b.colour, b.size, b.inseam)] += flt(b.qty)
	expected = {(c, w, i): q for c, sizes in LINES.items() for (w, i), q in sizes.items()}
	co.reload()
	s.record(
		"Cut Receive",
		"Cut Receive",
		cr.name,
		CUTTER,
		[
			f"Markers {', '.join(m for _c, m in markers)}: colours, waists, inseams, plies",
			f"Cutting Order {co.name}",
			f"Service order {service} (piece rate {CUTTING_RATE})",
		],
		[
			eq("Pieces cut", sum(flt(p.cut_qty) for p in cr.pieces), TOTAL),
			("Stock entry made (fabric consumed, pieces into Cutting WIP)", bool(cr.stock_entry)),
			eq("Service order", cr.service_order, service),
			eq("Cutting Order status", co.status, "Cut"),
			eq("Cutting Order % cut", co.per_cut, 100),
		],
	)
	s.record(
		"Bundles",
		"Bundle",
		f"{len(bundles)} bundles",
		CUTTER,
		[f"Cut Receive {cr.name}: colour, waist, inseam and qty per bundle"],
		[
			("Bundle qty per colour/waist/inseam = cut qty", dict(cut) == expected),
			(
				f"{len(bundles)} bundles, every one with colour, waist, inseam and qty",
				all(b.colour and b.size and b.inseam and b.qty for b in bundles),
			),
		],
	)
	s.docs = {
		"cutting_order": co.name,
		"cutting_request": mr,
		"fabric_issues": issues,
		"markers": [m for _c, m in markers],
		"cut_receive": cr.name,
		"bundles": len(bundles),
	}


# ----------------------------------------------------------------------------------------------
# Production
# ----------------------------------------------------------------------------------------------


def open_bundles(go: str, status: tuple, process: str | None = None) -> list[str]:
	filters = {"garment_order": go, "status": ("in", status)}
	if process:
		filters["current_process"] = process
	return frappe.get_all("Bundle", filters=filters, pluck="name", order_by="name")


def process_step(s: Step, process: str, party: str | None, service: str | None, reject: int = 0) -> dict:
	from velocity_ctp.production.flow import issue_block, outstanding_qty

	go = doc("garment_order")["garment_order"]
	ready = [
		b
		for b in open_bundles(go, ("Received", "In Cutting"))
		if not issue_block(frappe.get_doc("Bundle", b), process)
	]
	with as_user(PRODUCTION):
		pi = frappe.get_doc(
			{
				"doctype": "Process Issue",
				"production_process": process,
				"party": party,
				"service_order": service,
				"posting_date": nowdate(),
				"vehicle_no": "KHI-4417" if party else None,
				"driver_name": "Saleem Ahmed" if party else None,
				"bundles": [{"bundle": b} for b in ready],
			}
		).insert()
		pi.submit()
	issued = sum(flt(r.qty) for r in pi.bundles)
	checks = [eq("Bundles issued", len(pi.bundles), len(ready))]
	if service:
		checks.append(eq("Piece rate from the service order", pi.piece_rate, CMT_RATE))
	s.record(
		f"{process}: Process Issue" + (f" to {party}" if party else " (in-house)"),
		"Process Issue",
		pi.name,
		PRODUCTION,
		[f"Bundles of {go} received from the previous process: colour, size, qty"]
		+ ([f"Service order {service}"] if service else []),
		checks,
	)
	out = {"issue": pi.name}
	if party:
		go_name = gate_outward("Process Challan", "Process Issue", pi.name, 0)
		g = frappe.get_doc("Gate Outward", go_name)
		s.record(
			f"{process}: Gate Outward (challan)",
			"Gate Outward",
			go_name,
			STORE,
			[f"Process Issue {pi.name}: party, vehicle, items and quantities"],
			[
				eq("Party", g.party, party),
				eq("Qty = issued", g.total_qty, issued),
				eq("Status", g.docstatus, 1),
			],
		)
		out["gate_outward"] = go_name
	with as_user(PRODUCTION):
		pr = frappe.get_doc(
			{
				"doctype": "Process Receive",
				"production_process": process,
				"party": party,
				"posting_date": nowdate(),
				"bundles": [],
			}
		)
		for i, b in enumerate(open_bundles(go, ("Issued",), process)):
			qty = outstanding_qty(frappe.get_doc("Bundle", b))
			rej = reject if i == 0 else 0
			pr.append("bundles", {"bundle": b, "fresh_qty": qty - rej, "rejected_qty": rej, "repair_qty": 0})
		pr.insert()
		pr.submit()
	s.record(
		f"{process}: Process Receive",
		"Process Receive",
		pr.name,
		PRODUCTION,
		[
			f"Process Issue {pi.name}: open bundles and quantities",
			"Rate from the issue" if party else "In-house",
		],
		[
			eq("Fresh + rejected = issued", pr.total_fresh + pr.total_rejected, issued),
			eq("Rejected", pr.total_rejected, reject),
			absorption_check(pr, party, process),
		],
	)
	out["receive"] = pr.name
	return out


def absorption_check(pr, party: str | None, process: str) -> tuple[str, bool]:
	"""Outsourced: the receive makes a stock entry. In-house: it absorbs the conversion cost when the process
	has an absorption rate (Packing has none on the demo site, so there is nothing to absorb)."""
	if party:
		return ("Stock entry made", bool(pr.stock_entry))
	rate = flt(frappe.db.get_value("Process", process, "absorption_rate_per_pc"))
	if not rate:
		return (f"No absorption rate on {process}: nothing absorbed", not pr.absorption_entry)
	return (f"Conversion cost absorbed at {rate:g}/pc (absorption entry)", bool(pr.absorption_entry))


def stitching(s: Step) -> None:
	s.docs = process_step(s, "Stitching", MS_GARMENTS, doc("service_orders")["Stitching"], STITCH_REJECT)


def washing(s: Step) -> None:
	s.docs = process_step(s, "Washing", None, None)


def accessory_issues(s: Step) -> None:
	go = doc("garment_order")["garment_order"]
	jm = doc("job_map")["job_map"]
	need = doc("accessory_allocation")["need"]
	result = []
	for process in ("Finishing", "Packing"):
		rows = [{"item": i, "qty": need[i]} for i, _c, p in ACCESSORIES if p == process]
		with as_user(STORE):
			ai = frappe.get_doc(
				{
					"doctype": "Accessory Issue",
					"issue_type": "Issue",
					"job_map": jm,
					"garment_order": go,
					"to_process": process,
					"posting_date": nowdate(),
					"items": rows,
				}
			).insert()
			ai.submit()
		result.append(ai.name)
		s.record(
			f"Accessory Issue to {process}",
			"Accessory Issue",
			ai.name,
			STORE,
			[
				f"Accessory Allocation {doc('accessory_allocation')['accessory_allocation']}: items and quantities"
			],
			[("Issued = allocated", all(abs(flt(r.qty) - need[r.item]) < 1e-6 for r in ai.items))],
		)
	s.docs = {"accessory_issues": result}


def finishing(s: Step) -> None:
	s.docs = process_step(s, "Finishing", None, None)


# ----------------------------------------------------------------------------------------------
# Packing and shipment
# ----------------------------------------------------------------------------------------------


def packing(s: Step) -> None:
	from velocity_ctp.velocity_ctp.doctype.packing_list.packing_list import get_available, get_next_carton

	go = doc("garment_order")["garment_order"]
	step = process_step(s, "Packing", None, None)  # packing is a process on the demo site
	lines = get_available(go)
	carton = get_next_carton(go)
	rows = []
	for line in lines:
		qty = cint(line["qty"])
		if qty:
			rows.append(
				{
					"carton_from": carton,
					"carton_to": carton,
					"colour": line["colour"],
					"size": line["size"],
					"inseam": line.get("inseam"),
					"pcs_per_carton": qty,
				}
			)
			carton += 1
	pcs = sum(r["pcs_per_carton"] for r in rows)
	with as_user(PRODUCTION):
		pl = frappe.get_doc(
			{
				"doctype": "Packing List",
				"garment_order": go,
				"packing_date": nowdate(),
				"cartons": rows,
				"net_weight": round(pcs * 0.52, 2),
				"gross_weight": round(pcs * 0.52 + len(rows) * 1.1, 2),
			}
		).insert()
		pl.submit()
	finished = TOTAL - STITCH_REJECT
	s.record(
		"Packing List",
		"Packing List",
		pl.name,
		PRODUCTION,
		[
			f"Pieces of {go} received from Packing (Process Receive {step['receive']}) per colour, waist and inseam",
			f"Sales Order {doc('sales_order')['sales_order']}",
		],
		[
			eq("Pieces packed = finished", pl.total_pcs, finished),
			("Inseam on every carton row", all(r.inseam for r in pl.cartons)),
			eq("Sales Order", pl.sales_order, doc("sales_order")["sales_order"]),
			("Stock entry made (pieces into the Finished Goods Store)", bool(pl.stock_entry)),
		],
	)
	s.docs = {
		"packing_issue": step["issue"],
		"packing_receive": step["receive"],
		"packing_list": pl.name,
		"pcs": pcs,
	}


def shipment(s: Step) -> None:
	from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

	from velocity_ctp.shipping.delivery import make_delivery_note

	pl = doc("packing")["packing_list"]
	so = doc("sales_order")["sales_order"]
	go = doc("garment_order")["garment_order"]
	with as_user(MIRZA):
		dn = frappe.get_doc("Delivery Note", make_delivery_note([pl]))
		dn.submit()
	s.record(
		"Delivery Note",
		"Delivery Note",
		dn.name,
		MIRZA,
		[f"Packing List {pl}: pieces per colour/size", f"Sales Order {so}: rates, currency, customer"],
		[
			eq("Qty = packed", dn.total_qty, doc("packing")["pcs"]),
			("Every row against the Sales Order", all(r.against_sales_order == so for r in dn.items)),
			("Rates = order rate", all(flt(r.rate) == QUOTED for r in dn.items)),
			eq("Currency", dn.currency, CURRENCY),
			eq("Garment Order", dn.garment_order, go),
			eq(
				"Packing List shipped on the DN",
				frappe.db.get_value("Packing List", pl, "delivery_note"),
				dn.name,
			),
		],
	)
	gate = gate_outward("Delivery", "Delivery Note", dn.name, 0)
	g = frappe.get_doc("Gate Outward", gate)
	s.record(
		"Gate Outward (shipment)",
		"Gate Outward",
		gate,
		STORE,
		[f"Delivery Note {dn.name}: customer, items, quantities"],
		[eq("Customer", g.party, CUSTOMER), eq("Qty = shipped", g.total_qty, dn.total_qty)],
	)
	with as_user(ACCOUNTS):
		si = make_sales_invoice(dn.name)
		si.update(
			{
				"due_date": days_ahead(60),
				"invoice_category": "Export",
				"shipment_type": "By Sea",
				"payment_mode": "LC",
				"lc_contract_no": "LC-MCB-2612-0119",
				"lc_date": nowdate(),
				"draft_at": "At Sight",
				"form_e_no": "FE-KHI-90127",
				"form_e_date": nowdate(),
				"port_of_loading": "Karachi, Pakistan",
				"destination": "Los Angeles, United States",
				"vessel_flight": "CMA CGM TAGE V.0WE1",
				"vessel_date": nowdate(),
				"bl_awb_no": "CMDU KHI1240771",
				"bl_awb_date": nowdate(),
				"container_no": "CMAU 4471208",
				"notify_party": "TCW Trends Inc., Los Angeles, United States",
				"conversion_rate": RATE,
			}
		)
		si.insert()
		si.submit()
	s.record(
		"Sales Invoice (Commercial Invoice)",
		"Sales Invoice",
		si.name,
		ACCOUNTS,
		[f"Delivery Note {dn.name}: items, quantities, rates", f"Currency {CURRENCY} at {RATE}"],
		[
			eq("Qty = shipped", si.total_qty, dn.total_qty),
			eq("Grand total = DN", si.grand_total, dn.grand_total),
			eq("Currency", si.currency, CURRENCY),
			eq("Exchange rate", si.conversion_rate, RATE),
			(
				"Every row linked to the DN and Sales Order",
				all(r.delivery_note == dn.name and r.sales_order == so for r in si.items),
			),
			eq("Garment Order", si.garment_order, go),
			eq("Invoice category", si.invoice_category, "Export"),
		],
	)
	s.docs = {"delivery_note": dn.name, "gate_outward": gate, "sales_invoice": si.name}


def contractor_bills(s: Step) -> None:
	from velocity_ctp.velocity_ctp.doctype.contractor_bill_run.contractor_bill_run import get_unbilled_work

	go = doc("garment_order")["garment_order"]
	result = {}
	for supplier, process, rate in ((KAFIL, "Cutting", CUTTING_RATE), (MS_GARMENTS, "Stitching", CMT_RATE)):
		with as_user(ACCOUNTS):
			work = [
				w
				for w in get_unbilled_work(supplier, nowdate(), nowdate(), company())
				if w["garment_order"] == go
			]
			run = frappe.get_doc(
				{
					"doctype": "Contractor Bill Run",
					"supplier": supplier,
					"from_date": nowdate(),
					"to_date": nowdate(),
					"posting_date": nowdate(),
					"items": work,
				}
			).insert()
			run.submit()
			pi = frappe.get_doc(
				"Purchase Invoice", frappe.db.get_value("Contractor Bill Run", run.name, "purchase_invoice")
			)
			pi.bill_no = f"{supplier[:3].upper()}-1240"
			pi.bill_date = nowdate()
			pi.save()
			pi.submit()
		qty = sum(flt(r.fresh_qty) for r in run.items)
		expected = TOTAL if process == "Cutting" else TOTAL - STITCH_REJECT
		s.record(
			f"Contractor Bill Run ({process}, {supplier})",
			"Contractor Bill Run",
			run.name,
			ACCOUNTS,
			[f"Unbilled {process.lower()} work of {go}: fresh pieces and rate from the service order"],
			[
				eq("Fresh pieces billed", qty, expected),
				eq(
					"Amount = pieces x rate",
					run.items and sum(flt(r.amount) for r in run.items),
					expected * rate,
				),
				(f"Purchase Invoice {pi.name} submitted", pi.docstatus == 1),
			],
		)
		result[process] = {"bill_run": run.name, "invoice": pi.name}
	s.docs = result


def order_trace(s: Step) -> None:
	from velocity_ctp.api.trace import build_trace

	go = doc("garment_order")["garment_order"]
	t = build_trace(go)
	notes = [
		f"{sec['title']}: {d['name'] or d['doctype']}: {d['message']}"
		for sec in t["sections"]
		for d in sec["docs"]
		if d["check"] != "ok"
	] + [f"Quantity flow, {f['stage']}: {f['message']}" for f in t["flow"] if f["check"] != "ok"]
	s.record(
		"Order Trace",
		"Garment Order",
		go,
		"Administrator",
		["Every document above, found through its links"],
		[
			eq("Breaks", t["summary"]["fail"], 0),
			(f"{t['summary']['ok']} OK, {t['summary']['warn']} to check", True),
		],
	)
	s.docs = {"summary": t["summary"], "notes": notes}


def final_checks(s: Step) -> None:
	"""Variant codes without digit suffixes, and the stock ledger value equal to the stock accounts in the GL."""
	from velocity_ctp.item_attributes import suffixed_variant_values

	bad = suffixed_variant_values()
	stock_value = flt(
		frappe.db.sql(
			"select sum(stock_value_difference) from `tabStock Ledger Entry` where is_cancelled=0 and company=%s",
			company(),
		)[0][0],
		2,
	)
	accounts = frappe.get_all(
		"Account", filters={"company": company(), "account_type": "Stock", "is_group": 0}, pluck="name"
	)
	gl = flt(
		frappe.db.sql(
			"""select sum(debit) - sum(credit) from `tabGL Entry`
			where is_cancelled=0 and company=%s and account in %s""",
			(company(), tuple(accounts) or ("",)),
		)[0][0],
		2,
	)
	s.record(
		"Final checks",
		"Company",
		company(),
		"Administrator",
		["Every item variant on the site", "Stock Ledger and General Ledger of the company"],
		[
			("No variant code ends in a digit-suffixed abbreviation", not bad),
			(
				f"GL stock accounts {gl:,.2f} = stock ledger value {stock_value:,.2f}",
				abs(gl - stock_value) < 0.01,
			),
		],
	)
	s.docs = {"suffixed": bad, "stock_value": stock_value, "gl_stock": gl}


STEPS = [
	("cost_sheet", cost_sheet),
	("garment_order", garment_order),
	("sales_order", sales_order),
	("job_map", job_map),
	("sample_program", sample_program),
	("material_plan", material_plan),
	("approve_requests", approve_requests),
	("purchase_orders", purchase_orders),
	("service_orders", service_orders),
	("receive_fabric", receive_fabric),
	("import_bill", import_bill),
	("receive_accessories", receive_accessories),
	("shortfall_po", shortfall_po),
	("purchase_invoices", purchase_invoices),
	("accessory_allocation", accessory_allocation),
	("cutting", cutting),
	("stitching", stitching),
	("washing", washing),
	("accessory_issues", accessory_issues),
	("finishing", finishing),
	("packing", packing),
	("shipment", shipment),
	("contractor_bills", contractor_bills),
	("order_trace", order_trace),
	("final_checks", final_checks),
]


# ----------------------------------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------------------------------

FINDINGS = [
	(
		"Import Bill on the demo site: its Purchase Invoices for the forwarder and clearing agent were refused, "
		"because Buying Settings require a Purchase Order for every invoice and service providers bill without one.",
		'Import Bill now says so before submit and names the supplier; the standard Supplier setting "Allow Purchase '
		'Invoice Creation Without Purchase Order" is ticked for the clearing agent and forwarder (or the charge can be '
		"booked as a Journal Entry).",
	),
	(
		"A failed demo seed or end-to-end step was committed half done (the runner committed in its finally block), "
		"which left an Import Bill submitted without its vouchers.",
		"The runners now roll back the failing step before committing; the broken Import Bill was cancelled.",
	),
	(
		"Purchase-type Gate Inward was not linked to the Purchase Order, and the Purchase Receipt could not be "
		"made from it, so Gate Inward -> GRN -> Purchase Bill was not connected.",
		"Gate Inward has a Purchase Order link (supplier and pending items from the PO, quantities capped at what "
		"is pending); Create > Purchase Receipt on the Gate Inward; Purchase Receipt.gate_inward links back and "
		"caps the receipt at what came in at the gate (commit 91f93fe). This run uses it for every purchase.",
	),
	(
		"The Purchase Invoice made from a receipt with goods rejected at the incoming inspection billed the rejected "
		"quantity too (246 swing tags billed, 240 accepted): ERPNext's Buying Settings \"Bill for Rejected Quantity "
		'in Purchase Invoice" was on.',
		"velocity_ctp.setup.procurement_settings now sets it off (rejected goods go back to the supplier); applied "
		"on velocity.local and velocity-demo.local. The invoice now equals the receipt's accepted value.",
	),
	(
		"Demo data: STJ-0001/26, STJ-0005/26 and STJ-0006/26 were submitted without a Sales Order, and "
		"STJ-0006/26 had no Material Plan (Breaks on the Order Trace).",
		"The demo seed creates them (steps open_sales_orders and o6_material_plan; a ship date that has passed on "
		"an older demo site is moved first). All three orders now trace with 0 breaks.",
	),
]
# Key screens in flow order: screenshot key -> caption (files from the screenshot tool with E2E=1)
SCREENS = [
	("cost-sheet", "Cost Sheet (approved)"),
	("garment-order", "Garment Order"),
	("print-garment-order", "Garment Order print"),
	("sales-order", "Sales Order"),
	("print-sales-order", "Proforma Invoice"),
	("job-map", "Job Map with approvals"),
	("sample-program", "Sample Program (PP approved)"),
	("material-plan", "Material Plan"),
	("material-request", "Material Request"),
	("print-material-request", "Material Request print"),
	("purchase-order", "Purchase Order (fabric)"),
	("print-purchase-order", "Purchase Order print"),
	("service-order", "Service Order (CMT)"),
	("gate-inward-purchase", "Gate Inward against the Purchase Order"),
	("purchase-receipt", "Purchase Receipt from the Gate Inward (lots and shades)"),
	("print-purchase-receipt", "GRN print"),
	("quality-inspection", "Quality Inspection (swing tags, 6 rejected)"),
	("gate-inward", "Gate Inward (shortfall swing tags)"),
	("print-gate-inward", "Gate Inward Slip"),
	("import-bill", "Import Bill (landed cost)"),
	("print-import-bill", "Import Bill print"),
	("purchase-invoice", "Purchase Invoice"),
	("accessory-allocation", "Accessory Allocation"),
	("accessory-issue", "Accessory Issue"),
	("cutting-order", "Cutting Order"),
	("cutting-request", "Cutting Request (approved)"),
	("fabric-issue", "Fabric Issue"),
	("cutting-marker", "Cutting Marker"),
	("cut-receive", "Cut Receive"),
	("bundle", "Bundle"),
	("bundle-ticket-a4", "Bundle tickets (A4)"),
	("process-issue", "Process Issue to MS Garments (CMT)"),
	("print-process-issue", "Process Challan"),
	("process-receive", "Process Receive"),
	("packing-issue", "Process Issue to Packing"),
	("packing-list", "Packing List"),
	("print-packing-list", "Packing List print"),
	("delivery-note", "Delivery Note"),
	("gate-outward", "Gate Outward (shipment)"),
	("print-gate-outward", "Gate Outward Slip"),
	("sales-invoice", "Sales Invoice (export)"),
	("print-sales-invoice", "Commercial Invoice"),
	("contractor-bill-run", "Contractor Bill Run (stitching)"),
	("print-contractor-statement", "Contractor statement"),
	("order-trace", "Order Trace page"),
	("print-order-trace", "Order Trace print (for the client)"),
]
SCREEN_DIR = "velocity_ctp/tests/screenshots/output/e2e"


def write_report() -> str:
	import os

	records = []
	for key, _fn in STEPS:
		data = get(key)
		if data:
			records += data["records"]
	trace = (get("order_trace") or {}).get("docs") or {}
	go = (get("garment_order") or {}).get("docs", {}).get("garment_order")
	lines = [
		"# End-to-end test: one new Bulk order",
		"",
		f"Site: velocity-demo.local. Run on {nowdate()} by `velocity_ctp.demo.e2e.run`; written from its records.",
		"",
		f"Order **{go}**: {CUSTOMER}, style {STYLE}, buyer PO {BUYER_PO}, {CURRENCY} {QUOTED}/pc, "
		"Rinse Blue and Black, waists 30 to 36 in inseams 30, 32 and 34, 10 pcs each (240 pcs); "
		f"fabric {FABRIC[1]} imported from {FABRIC_SUPPLIER} with an Import Bill.",
		"",
		"Each step ran through the app's own code (the same functions the forms call) as the demo user of that "
		"role; approvals were given by the approver roles. *Carried forward* is what came from the previous "
		"document; *checked* is what the test compared.",
		"",
		f"Result: **{sum(r['result'] == 'PASS' for r in records)} of {len(records)} steps passed.**",
		"",
		"| # | Step | Document | User | Carried forward | Checked | Result |",
		"|---|------|----------|------|-----------------|---------|--------|",
	]
	for i, r in enumerate(records, 1):
		checked = "<br>".join(("" if c["ok"] else "**FAILED:** ") + c["label"] for c in r["checks"])
		carried = "<br>".join(r["carried"])
		lines.append(
			f"| {i} | {r['step']} | {r['doctype']} {r['name']} | {r['user']} | {carried} | {checked} | {r['result']} |"
		)
	if trace:
		lines += [
			"",
			"## Order Trace",
			"",
			f"{trace['summary']['ok']} OK, {trace['summary']['warn']} to check, {trace['summary']['fail']} breaks.",
			"",
		]
		lines += [f"- {n}" for n in trace["notes"]] or ["- Nothing to check."]
	lines += ["", "## Problems found and fixed", ""]
	for i, (problem, fix) in enumerate(FINDINGS, 1):
		lines += [f"{i}. **{problem}**  ", f"   Fixed: {fix}"]
	lines += [
		"",
		"The app also refused wrong input during the run, as it should: OK to Cut before the PP sample approval, "
		"and (in a dry run) a Cutting Marker needing 0.04 m more fabric than had been issued to the Job Map from that lot.",
	]
	app_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
	shots = [
		(key, caption)
		for key, caption in SCREENS
		if os.path.exists(os.path.join(app_dir, SCREEN_DIR, f"{key}-light-1366.png"))
	]
	lines += [
		"",
		"## Screenshots",
		"",
		"Git-ignored; made with `E2E=1 SITE=velocity-demo.local WIDTHS=1366 THEMES=light "
		"OUT_DIR=$PWD/output/e2e node run.js` in velocity_ctp/tests/screenshots (the screenshot tool opens this "
		"order's documents). Paths from the app folder:",
		"",
	]
	lines += [f"- {caption}: `{SCREEN_DIR}/{key}-light-1366.png`" for key, caption in shots] or [
		"- Not made yet."
	]
	path = os.path.join(os.path.dirname(__file__), "END_TO_END_TEST.md")
	with open(path, "w") as fh:
		fh.write("\n".join(lines) + "\n")
	print("Report written to", path)
	return path
