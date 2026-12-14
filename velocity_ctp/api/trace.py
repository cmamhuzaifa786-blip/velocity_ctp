"""Order Trace: every document linked to one Garment Order, in flow order, with the quantity flow per stage
and checks that flag a break (missing link, quantity or value mismatch).

Used by the Order Trace page (velocity_ctp/velocity_ctp/page/order_trace) and the "Order Trace" print format
of Garment Order. Read-only: nothing is changed.

Each section is {key, title, docs: [row], note}; each row is
{doctype, name, date, status, approver, party, qty, value, currency, details, check, message}
with check "ok", "warn" (worth a look) or "fail" (a break in the flow), and message saying why.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

OK, WARN, FAIL = "ok", "warn", "fail"
EPS = 0.001


@frappe.whitelist()
def get_order_trace(garment_order: str) -> dict:
	frappe.has_permission("Garment Order", "read", doc=garment_order, throw=True)
	return build_trace(garment_order)


def get_order_trace_data(garment_order: str) -> dict:
	"""Jinja method for the Order Trace print format (printing already checks the Garment Order permission)."""
	return build_trace(garment_order)


# ----------------------------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------------------------


def row(doctype, name, date=None, status=None, approver=None, party=None, qty=None, value=None, currency=None,
		details=None, check=OK, message=None) -> dict:  # fmt: skip
	return {
		"doctype": doctype,
		"name": name,
		"date": str(date) if date else None,
		"status": status,
		"approver": approver,
		"party": party,
		"qty": qty,
		"value": value,
		"currency": currency,
		"details": details,
		"check": check,
		"message": message,
	}


def doc_status(doc: dict) -> str:
	if doc.get("workflow_state"):
		return _(doc.workflow_state)
	if doc.get("status"):
		return _(doc.status)
	return {0: _("Draft"), 1: _("Submitted"), 2: _("Cancelled")}.get(cint(doc.get("docstatus")), "")


def workflow_approver(doctype: str, name: str) -> str | None:
	"""Who moved the document to an Approved state (workflow comments), as a full name."""
	comments = frappe.get_all(
		"Comment",
		filters={"reference_doctype": doctype, "reference_name": name, "comment_type": "Workflow"},
		fields=["content", "owner"],
		order_by="creation desc",
	)
	for c in comments:
		if "approved" in (c.content or "").lower():
			return user_name(c.owner)
	return None


def user_name(user: str | None) -> str | None:
	if not user:
		return None
	return frappe.get_cached_value("User", user, "full_name") or user


def parents(child_doctype: str, filters: dict, parent_doctype: str) -> list[str]:
	names = frappe.get_all(
		child_doctype, filters={**filters, "parenttype": parent_doctype}, pluck="parent", distinct=True
	)
	return sorted(set(names))


def live(doctype: str, filters: dict | list, fields: list[str], order_by: str = "creation asc") -> list:
	"""Draft and submitted documents (cancelled ones are not part of the flow)."""
	if isinstance(filters, dict):
		filters = {**filters, "docstatus": ("<", 2)}
	else:
		filters = [*filters, ["docstatus", "<", 2]]
	return frappe.get_all(doctype, filters=filters, fields=fields, order_by=order_by)


def draft_note(doc) -> tuple[str, str | None]:
	return (WARN, _("Not submitted yet.")) if cint(doc.docstatus) == 0 else (OK, None)


def section(key: str, title: str, docs: list, note: str | None = None, required: bool = False,
			missing: str | None = None) -> dict:  # fmt: skip
	if not docs and required:
		docs = [row(None, None, check=FAIL, message=missing or _("Missing."))]
	return {"key": key, "title": title, "docs": docs, "note": note}


def qty_str(value: float) -> str:
	return f"{flt(value):,.0f}" if abs(flt(value) - round(flt(value))) < EPS else f"{flt(value):,.2f}"


# ----------------------------------------------------------------------------------------------
# Trace
# ----------------------------------------------------------------------------------------------


def build_trace(garment_order: str) -> dict:
	go = frappe.get_doc("Garment Order", garment_order)
	t = Trace(go)
	t.run()
	return t.result()


class Trace:
	def __init__(self, go):
		self.go = go
		self.sections: list[dict] = []
		self.flow: list[dict] = []
		self.today = getdate(nowdate())

	# ------------------------------------------------------------------ result
	def result(self) -> dict:
		counts = defaultdict(int)
		for s in self.sections:
			for d in s["docs"]:
				counts[d["check"]] += 1
		for f in self.flow:
			counts[f["check"]] += 1
		go = self.go
		return {
			"order": {
				"name": go.name,
				"customer": go.customer,
				"style": go.style,
				"style_name": frappe.db.get_value("Style", go.style, "style_name"),
				"buyer_po_no": go.get("buyer_po_no"),
				"order_date": str(go.order_date) if go.order_date else None,
				"ship_date": str(go.ship_date) if go.ship_date else None,
				"status": go.status,
				"currency": go.currency,
				"total_order_qty": flt(go.total_order_qty),
				"total_cutting_qty": flt(go.total_cutting_qty),
				"total_amount": flt(go.total_amount),
			},
			"flow": self.flow,
			"sections": self.sections,
			"summary": {"ok": counts[OK], "warn": counts[WARN], "fail": counts[FAIL]},
		}

	def add(self, *args, **kwargs):
		self.sections.append(section(*args, **kwargs))

	# ------------------------------------------------------------------ run
	def run(self) -> None:
		self.cost_sheets()
		self.garment_order()
		self.sales_orders()
		self.job_maps()
		self.sample_programs()
		self.material_plans()
		self.material_requests()
		self.purchase_orders()
		self.gate_inwards()
		self.purchase_receipts()
		self.quality_inspections()
		self.purchase_invoices()
		self.accessories()
		self.cutting_orders()
		self.cutting_requests()
		self.fabric_issues()
		self.cutting()
		self.bundles()
		self.processes()
		self.contractor_bills()
		self.packing_lists()
		self.delivery_notes()
		self.gate_outwards()
		self.sales_invoices()
		self.quantity_flow()

	# ------------------------------------------------------------------ costing and order
	def cost_sheets(self) -> None:
		docs = []
		linked = self.go.cost_sheet
		if linked:
			base = frappe.db.get_value("Cost Sheet", linked, "base_cost_sheet") or linked
			sheets = frappe.get_all(
				"Cost Sheet",
				or_filters={"name": base, "base_cost_sheet": base},
				fields=["name", "costing_date", "status", "approved_by", "approved_on", "quantity_pcs", "currency",
						"quoted_fob_fc", "costed_fob_fc", "profit_fob_percent", "revision_no", "docstatus"],
				order_by="revision_no asc, creation asc",
			)  # fmt: skip
			for cs in sheets:
				check, message = OK, None
				if cs.name == linked and cs.status != "Approved":
					check, message = (
						FAIL,
						_("The order uses this Cost Sheet, but it is {0}.").format(_(cs.status)),
					)
				elif cs.name != linked and cs.status == "Approved":
					check, message = WARN, _("An approved revision that the order does not use.")
				docs.append(
					row("Cost Sheet", cs.name, cs.costing_date, _(cs.status), user_name(cs.approved_by),
						qty=cs.quantity_pcs, value=cs.quoted_fob_fc, currency=cs.currency,
						details=_("Revision {0} · costed {1} · quoted {2} · margin {3}%").format(
							cint(cs.revision_no), flt(cs.costed_fob_fc, 2), flt(cs.quoted_fob_fc, 2),
							flt(cs.profit_fob_percent, 2)) + (" · " + _("used by the order") if cs.name == linked else ""),
						check=check, message=message)
				)  # fmt: skip
		self.add(
			"cost_sheet", _("Cost Sheet"), docs, required=True, missing=_("The order has no Cost Sheet.")
		)

	def garment_order(self) -> None:
		go = self.go
		check, message = draft_note(go)
		rate_mismatch = []
		if go.cost_sheet:
			quoted = flt(frappe.db.get_value("Cost Sheet", go.cost_sheet, "quoted_fob_fc"), 2)
			rate_mismatch = sorted({flt(i.rate, 2) for i in go.items if flt(i.rate, 2) != quoted})
			if rate_mismatch and check == OK:
				check = WARN
				message = _("Order rate {0} differs from the Cost Sheet quote {1}.").format(
					", ".join(str(r) for r in rate_mismatch), quoted
				)
		colours = len({i.colour for i in go.items})
		self.add(
			"garment_order",
			_("Garment Order"),
			[
				row("Garment Order", go.name, go.order_date, doc_status(go), party=go.customer,
					qty=go.total_order_qty, value=go.total_amount, currency=go.currency,
					details=_("{0} colours · {1} lines · excess {2}% · cutting qty {3} · ship {4}").format(
						colours, len(go.items), flt(go.excess_percent), qty_str(go.total_cutting_qty),
						frappe.format(go.ship_date, {"fieldtype": "Date"})),
					check=check, message=message)
			],
		)  # fmt: skip

	def sales_orders(self) -> None:
		go = self.go
		names = set(frappe.get_all("Sales Order", filters={"garment_order": go.name}, pluck="name"))
		if go.sales_order:
			names.add(go.sales_order)
		docs = []
		self.so_rates = {}
		for so in live("Sales Order", [["name", "in", list(names) or [""]]],
					   ["name", "transaction_date", "status", "docstatus", "total_qty", "grand_total", "currency",
						"per_delivered", "per_billed", "customer"]):  # fmt: skip
			check, message = draft_note(so)
			items = frappe.get_all(
				"Sales Order Item", filters={"parent": so.name}, fields=["item_code", "qty", "rate"]
			)
			self.so_rates.update({i.item_code: flt(i.rate) for i in items})
			ordered = {i.item_code: flt(i.order_qty) for i in go.items}
			on_so = defaultdict(float)
			for i in items:
				on_so[i.item_code] += flt(i.qty)
			diff = [
				code
				for code in set(ordered) | set(on_so)
				if abs(ordered.get(code, 0) - on_so.get(code, 0)) > EPS
			]
			if diff:
				check = FAIL
				message = _("Quantities differ from the Garment Order for {0} item(s), e.g. {1}.").format(
					len(diff), sorted(diff)[0]
				)
			elif so.currency != go.currency:
				check, message = (
					FAIL,
					_("Currency {0} differs from the order ({1}).").format(so.currency, go.currency),
				)
			docs.append(
				row("Sales Order", so.name, so.transaction_date, doc_status(so), party=so.customer, qty=so.total_qty,
					value=so.grand_total, currency=so.currency,
					details=_("Delivered {0}% · billed {1}%").format(flt(so.per_delivered, 1), flt(so.per_billed, 1)),
					check=check, message=message)
			)  # fmt: skip
		if go.sales_order and go.sales_order not in {d["name"] for d in docs}:
			docs.append(
				row(
					"Sales Order", go.sales_order, check=FAIL, message=_("Linked on the order but cancelled.")
				)
			)
		self.sales_order_names = [d["name"] for d in docs if d["name"]]
		self.add("sales_order", _("Sales Order"), docs, required=go.docstatus == 1,
				 missing=_("No Sales Order yet (Create > Sales Order on the Garment Order)."))  # fmt: skip

	def job_maps(self) -> None:
		names = parents("Job Map Order", {"garment_order": self.go.name}, "Job Map")
		docs = []
		labels = (("fit_sample", _("Fit")), ("size_set_sample", _("Size Set")), ("photo_sample", _("Photo")),
				  ("pp_sample", _("PP")), ("ok_to_cut", _("OK to Cut")))  # fmt: skip
		for name in names:
			jm = frappe.get_doc("Job Map", name)
			done = [
				label
				for field, label in labels
				if cint(jm.get(field if field == "ok_to_cut" else f"{field}_approved"))
			]
			pending = [label for field, label in labels if label not in done]
			orders = len(jm.jobs)
			docs.append(
				row("Job Map", jm.name, jm.creation, _(jm.status), user_name(jm.get("ok_to_cut_by")),
					details=_("Approved: {0}").format(", ".join(done) or _("none"))
					+ (" · " + _("pending: {0}").format(", ".join(pending)) if pending else "")
					+ (" · " + _("{0} orders on this Job Map").format(orders) if orders > 1 else ""),
					check=OK if not pending or not self.has_cutting() else FAIL,
					message=None if not pending or not self.has_cutting() else _("Cut before every approval was given."))
			)  # fmt: skip
		self.job_map_names = names
		self.add("job_map", _("Job Map"), docs, required=True, missing=_("The order is on no Job Map."))

	def sample_programs(self) -> None:
		filters = [["garment_order", "=", self.go.name]]
		names = set(frappe.get_all("Sample Program", filters=filters, pluck="name"))
		if self.job_map_names:
			names |= set(
				frappe.get_all(
					"Sample Program", filters={"job_map": ("in", self.job_map_names)}, pluck="name"
				)
			)
		docs = []
		for sp in live("Sample Program", [["name", "in", list(names) or ["__none__"]]],
					   ["name", "creation", "docstatus", "status", "sample_type", "required_date", "sent_date", "awb_no",
						"courier", "total_qty", "sample_cost", "made_by", "contractor", "decided_by"]):  # fmt: skip
			check, message = draft_note(sp)
			if check == OK and sp.status in ("Requested", "In Progress", "Re-submit") and sp.required_date and \
					getdate(sp.required_date) < self.today:  # fmt: skip
				check, message = (
					WARN,
					_("Overdue: required by {0}.").format(frappe.format(sp.required_date, "Date")),
				)
			elif check == OK and sp.status == "Sent":
				check, message = WARN, _("Waiting for the buyer's decision.")
			docs.append(
				row("Sample Program", sp.name, sp.sent_date or sp.creation, _(sp.status), user_name(sp.decided_by),
					party=sp.contractor or _(sp.made_by or ""), qty=sp.total_qty, value=sp.sample_cost or None,
					currency=frappe.get_cached_value("Company", self.go.company, "default_currency"),
					details=_("{0} sample · due {1}").format(_(sp.sample_type), frappe.format(sp.required_date, "Date"))
					+ (" · " + " ".join(v for v in (sp.courier, sp.awb_no) if v) if sp.awb_no or sp.courier else ""),
					check=check, message=message)
			)  # fmt: skip
		self.add("sample_program", _("Sample Programs"), docs)

	def has_cutting(self) -> bool:
		if not hasattr(self, "_has_cutting"):
			self._has_cutting = bool(
				frappe.db.exists("Cut Receive Piece", {"garment_order": self.go.name, "docstatus": 1})
			)
		return self._has_cutting

	# ------------------------------------------------------------------ planning and procurement
	def material_plans(self) -> None:
		docs = []
		for mp in live("Material Plan", {"garment_order": self.go.name},
					   ["name", "planning_date", "docstatus", "cutting_qty_total", "material_request"]):  # fmt: skip
			check, message = draft_note(mp)
			if check == OK and abs(flt(mp.cutting_qty_total) - flt(self.go.total_cutting_qty)) > EPS:
				check = WARN
				message = _("Planned for {0} pcs; the order now cuts {1}.").format(
					qty_str(mp.cutting_qty_total), qty_str(self.go.total_cutting_qty)
				)
			fabrics = frappe.get_all(
				"Material Plan Fabric", filters={"parent": mp.name}, fields=["fabric_item"]
			)
			accessories = frappe.db.count("Material Plan Accessory", {"parent": mp.name})
			docs.append(
				row("Material Plan", mp.name, mp.planning_date, doc_status(mp), qty=mp.cutting_qty_total,
					details=_("{0} fabric(s), {1} accessory line(s)").format(len(fabrics), accessories),
					check=check, message=message)
			)  # fmt: skip
		self.plan_names = [d["name"] for d in docs]
		self.add("material_plan", _("Material Plan"), docs, required=True, missing=_("No Material Plan."))

	def material_requests(self) -> None:
		names = set()
		if self.plan_names:
			names |= set(
				frappe.get_all(
					"Material Request", filters={"material_plan": ["in", self.plan_names]}, pluck="name"
				)
			)
			names |= {n for n in frappe.get_all("Material Plan", filters={"name": ["in", self.plan_names]},
												pluck="material_request") if n}  # fmt: skip
		docs = []
		for mr in live("Material Request", [["name", "in", list(names) or [""]]],
					   ["name", "transaction_date", "status", "workflow_state", "docstatus", "request_category",
						"per_ordered", "material_request_type"]):  # fmt: skip
			qty = sum(
				flt(q)
				for q in frappe.get_all("Material Request Item", filters={"parent": mr.name}, pluck="qty")
			)
			check, message = OK, None
			if cint(mr.docstatus) == 0:
				check, message = (
					WARN,
					_("Waiting for approval.") if mr.workflow_state else _("Not submitted yet."),
				)
			docs.append(
				row("Material Request", mr.name, mr.transaction_date, doc_status(mr),
					workflow_approver("Material Request", mr.name), qty=qty,
					details=_("{0} · ordered {1}%").format(_(mr.request_category or mr.material_request_type),
														  flt(mr.per_ordered, 1)),
					check=check, message=message)
			)  # fmt: skip
		self.mr_names = [d["name"] for d in docs]
		self.add("material_request", _("Material Requests"), docs)

	def purchase_orders(self) -> None:
		go = self.go.name
		names = set(parents("Purchase Order Item", {"garment_order": go}, "Purchase Order"))
		if self.mr_names:
			names |= set(
				parents("Purchase Order Item", {"material_request": ["in", self.mr_names]}, "Purchase Order")
			)
		for dt in ("Cut Receive", "Process Issue"):
			names |= {
				n
				for n in frappe.get_all(
					dt, filters={"name": ["in", self.cut_and_issue_names(dt)]}, pluck="service_order"
				)
				if n
			}
		docs = []
		for po in live("Purchase Order", [["name", "in", list(names) or [""]]],
					   ["name", "transaction_date", "schedule_date", "status", "workflow_state", "docstatus", "supplier",
						"po_category", "po_type", "grand_total", "currency", "per_received", "per_billed",
						"l1_approved_by", "l2_approved_by"]):  # fmt: skip
			items = frappe.get_all("Purchase Order Item", filters={"parent": po.name},
								   fields=["qty", "received_qty", "garment_order", "material_request", "item_code"])  # fmt: skip
			mine = [
				i
				for i in items
				if i.garment_order == go or (i.material_request and i.material_request in self.mr_names)
			]
			qty = sum(flt(i.qty) for i in mine or items)
			kind = (
				_("Service order") if po.po_category == "Service" else _(po.po_category or "Purchase Order")
			)
			if po.po_type == "Shortfall":
				kind += " · " + _("Shortfall")
			approvers = ", ".join(
				n for n in (user_name(po.l1_approved_by), user_name(po.l2_approved_by)) if n
			)
			check, message = OK, None
			if cint(po.docstatus) == 0:
				check, message = WARN, _("Waiting for approval.")
			elif (
				po.po_category != "Service"  # service work comes back on Cut / Process Receives, not receipts
				and flt(po.per_received) < 100
				and po.schedule_date
				and getdate(po.schedule_date) < self.today
				and po.status not in ("Closed", "Completed")
			):
				check, message = (
					WARN,
					_("Required by {0}; {1}% received.").format(
						frappe.format(po.schedule_date, {"fieldtype": "Date"}), flt(po.per_received, 1)
					),
				)
			if any(
				i.material_request in self.mr_names and i.garment_order != go
				for i in items
				if i.material_request
			):
				check = FAIL
				message = _("PO rows from this order's Material Request do not carry the Garment Order.")
			docs.append(
				row("Purchase Order", po.name, po.transaction_date, doc_status(po), approvers or None, po.supplier,
					qty=qty, value=po.grand_total, currency=po.currency,
					details=_("{0} · work comes back on Cut / Process Receives, billed by Contractor Bill Runs").format(kind)
					if po.po_category == "Service"
					else _("{0} · received {1}% · billed {2}%").format(kind, flt(po.per_received, 1), flt(po.per_billed, 1)),
					check=check, message=message)
			)  # fmt: skip
		self.po_names = [d["name"] for d in docs]
		self.add("purchase_order", _("Purchase Orders"), docs)

	def cut_and_issue_names(self, doctype: str) -> list[str]:
		child = {"Cut Receive": "Cut Receive Piece", "Process Issue": "Process Issue Bundle"}[doctype]
		return parents(child, {"garment_order": self.go.name}, doctype) or [""]

	def gate_inwards(self) -> None:
		docs = []
		pos = self.po_names or [""]
		names = frappe.get_all(
			"Gate Inward",
			or_filters=[["purchase_order", "in", pos], ["reference_name", "in", pos]],
			pluck="name",
		)
		for gi in live("Gate Inward", [["name", "in", names or [""]]],
					   ["name", "entry_date", "gate_pass_type", "docstatus", "party", "purchase_order",
						"reference_name", "total_qty", "per_received", "delivery_challan_no"]):  # fmt: skip
			check, message = draft_note(gi)
			purchase = gi.gate_pass_type == "Purchase" and gi.purchase_order
			if check == OK and purchase and flt(gi.per_received) < 100 - EPS:
				check, message = WARN, _("Not all of it is on a Purchase Receipt yet.")
			docs.append(
				row("Gate Inward", gi.name, gi.entry_date, doc_status(gi), party=gi.party, qty=gi.total_qty,
					details=" · ".join(x for x in (
						_("{0} against {1}").format(_(gi.gate_pass_type), gi.purchase_order or gi.reference_name),
						_("Challan {0}").format(gi.delivery_challan_no) if gi.delivery_challan_no else None,
						_("received {0}% on Purchase Receipts").format(flt(gi.per_received, 1)) if purchase else None)
						if x),
					check=check, message=message)
			)  # fmt: skip
		self.add("gate_inward", _("Gate Inwards"), docs,
				 note=None if docs else _("No Gate Inward refers to this order's Purchase Orders."))  # fmt: skip

	def purchase_receipts(self) -> None:
		names = set(parents("Purchase Receipt Item", {"garment_order": self.go.name}, "Purchase Receipt"))
		if self.po_names:
			names |= set(
				parents(
					"Purchase Receipt Item", {"purchase_order": ["in", self.po_names]}, "Purchase Receipt"
				)
			)
		docs = []
		for pr in live("Purchase Receipt", [["name", "in", list(names) or [""]]],
					   ["name", "posting_date", "status", "docstatus", "supplier", "grand_total", "currency",
						"supplier_challan_no", "is_return", "gate_inward"]):  # fmt: skip
			items = frappe.get_all("Purchase Receipt Item", filters={"parent": pr.name},
								   fields=["qty", "rejected_qty", "supplier_lot_no", "shade", "item_code",
										   "purchase_order", "batch_no", "serial_and_batch_bundle"])  # fmt: skip
			lots = sorted(
				{
					f"{i.supplier_lot_no}" + (f" ({i.shade})" if i.shade else "")
					for i in items
					if i.supplier_lot_no
				}
			)
			rejected = sum(flt(i.rejected_qty) for i in items)
			check, message = draft_note(pr)
			if cint(pr.docstatus) == 1 and any(i.supplier_lot_no for i in items):
				batch_items = [
					i for i in items if frappe.get_cached_value("Item", i.item_code, "has_batch_no")
				]
				if any(not (i.batch_no or i.serial_and_batch_bundle) for i in batch_items):
					check, message = FAIL, _("A lot-tracked row has no batch.")
			if check == OK and not pr.is_return and not pr.gate_inward:
				check, message = WARN, _("Not linked to a Gate Inward.")
			docs.append(
				row("Purchase Receipt", pr.name, pr.posting_date, doc_status(pr), party=pr.supplier,
					qty=sum(flt(i.qty) for i in items), value=pr.grand_total, currency=pr.currency,
					details=" · ".join(x for x in (
						_("Return") if pr.is_return else None,
						_("Gate Inward {0}").format(pr.gate_inward) if pr.gate_inward else None,
						_("Challan {0}").format(pr.supplier_challan_no) if pr.supplier_challan_no else None,
						_("rejected {0}").format(qty_str(rejected)) if rejected else None,
						_("lots {0}").format(", ".join(lots)) if lots else None) if x),
					check=check, message=message)
			)  # fmt: skip
		self.pr_names = [d["name"] for d in docs]
		self.add("purchase_receipt", _("Purchase Receipts"), docs)

	def quality_inspections(self) -> None:
		docs = []
		for qi in live("Quality Inspection",
					   [["reference_type", "=", "Purchase Receipt"], ["reference_name", "in", self.pr_names or [""]]],
					   ["name", "report_date", "status", "docstatus", "item_code", "sample_size", "inspected_by",
						"reference_name", "rejected_qty"]):  # fmt: skip
			check, message = draft_note(qi)
			docs.append(
				row("Quality Inspection", qi.name, qi.report_date, _(qi.status) if qi.docstatus == 1 else doc_status(qi),
					user_name(qi.inspected_by), qty=qi.sample_size,
					details=_("{0} on {1}").format(qi.item_code, qi.reference_name)
					+ (" · " + _("rejected {0}").format(qty_str(qi.rejected_qty)) if flt(qi.get("rejected_qty")) else ""),
					check=check, message=message)
			)  # fmt: skip
		self.add("quality_inspection", _("Quality Inspections"), docs)

	def purchase_invoices(self) -> None:
		names = set(parents("Purchase Invoice Item", {"garment_order": self.go.name}, "Purchase Invoice"))
		if self.po_names:
			names |= set(
				parents(
					"Purchase Invoice Item", {"purchase_order": ["in", self.po_names]}, "Purchase Invoice"
				)
			)
		if self.pr_names:
			names |= set(
				parents(
					"Purchase Invoice Item", {"purchase_receipt": ["in", self.pr_names]}, "Purchase Invoice"
				)
			)
		docs = []
		for pi in live("Purchase Invoice", [["name", "in", list(names) or [""]]],
					   ["name", "posting_date", "status", "docstatus", "supplier", "grand_total", "currency", "bill_no",
						"contractor_bill_run", "is_return"]):  # fmt: skip
			check, message = draft_note(pi)
			docs.append(
				row("Purchase Invoice", pi.name, pi.posting_date, doc_status(pi), party=pi.supplier, value=pi.grand_total,
					currency=pi.currency,
					details=" · ".join(x for x in (
						_("Bill {0}").format(pi.bill_no) if pi.bill_no else None,
						_("from {0}").format(pi.contractor_bill_run) if pi.contractor_bill_run else None) if x),
					check=check, message=message)
			)  # fmt: skip
		self.add("purchase_invoice", _("Purchase Invoices"), docs)

	# ------------------------------------------------------------------ stores and cutting
	def accessories(self) -> None:
		docs = []
		for doctype in ("Accessory Allocation", "Accessory Issue"):
			fields = ["name", "posting_date", "docstatus", "total_qty", "status"] if doctype == "Accessory Allocation" \
				else ["name", "posting_date", "docstatus", "total_qty", "issue_type", "to_process"]  # fmt: skip
			for d in live(doctype, {"garment_order": self.go.name}, fields):
				check, message = draft_note(d)
				details = _(d.get("issue_type") or "") + (
					" " + _("to {0}").format(_(d.to_process)) if d.get("to_process") else ""
				)
				docs.append(row(doctype, d.name, d.posting_date, doc_status(d), qty=d.total_qty, details=details.strip() or None,
								check=check, message=message))  # fmt: skip
		self.add("accessories", _("Accessory Allocations and Issues"), docs)

	def cutting_orders(self) -> None:
		names = parents("Cutting Order Item", {"garment_order": self.go.name}, "Cutting Order")
		docs = []
		for co in live("Cutting Order", [["name", "in", names or [""]]],
					   ["name", "planned_date", "docstatus", "status", "cutting_type", "cutting_party", "job_map",
						"total_qty", "total_cut_qty", "per_cut", "service_order"]):  # fmt: skip
			lines = frappe.get_all("Cutting Order Item", filters={"parent": co.name, "garment_order": self.go.name},
								   fields=["qty", "cut_qty"])  # fmt: skip
			qty = sum(cint(r.qty) for r in lines)
			cut = sum(cint(r.cut_qty) for r in lines)
			check, message = draft_note(co)
			if check == OK and co.cutting_type == "Contractor" and not co.service_order:
				check, message = WARN, _("Contractor cutting without a service order.")
			docs.append(
				row("Cutting Order", co.name, co.planned_date, _(co.status), party=co.cutting_party or _("In-house"), qty=qty,
					details=_("This order {0} pcs · cut {1} · {2}% of the Cutting Order cut").format(
						qty_str(qty), qty_str(cut), flt(co.per_cut, 1)),
					check=check, message=message)
			)  # fmt: skip
		self.cutting_order_names = [d["name"] for d in docs]
		if not docs and self.has_cutting():
			# Orders cut before Cutting Orders existed: flagged, not a break.
			docs = [row(None, None, check=WARN, message=_("Cut without a Cutting Order."))]
		self.add("cutting_order", _("Cutting Orders"), docs)

	def cutting_requests(self) -> None:
		docs = []
		names = self.cutting_order_names or ["__none__"]  # "in ['']" would also match requests without one
		for mr in live("Material Request", [["cutting_order", "in", names]],
					   ["name", "transaction_date", "status", "workflow_state", "docstatus", "per_ordered",
						"cutting_order"]):  # fmt: skip
			items = frappe.get_all(
				"Material Request Item", filters={"parent": mr.name}, fields=["item_code", "qty"]
			)
			check, message = OK, None
			if cint(mr.docstatus) == 0:
				check, message = WARN, _("Waiting for approval by a Velocity Cutting Approver.")
			elif flt(mr.per_ordered) < 100 - EPS:
				check, message = WARN, _("Fabric not fully issued yet.")
			docs.append(
				row("Material Request", mr.name, mr.transaction_date, _(mr.workflow_state or mr.status),
					workflow_approver("Material Request", mr.name), qty=sum(flt(i.qty) for i in items),
					details=_("Cutting Order {0} · {1} · issued {2}%").format(
						mr.cutting_order, ", ".join(sorted({i.item_code for i in items})), flt(mr.per_ordered, 1)),
					check=check, message=message)
			)  # fmt: skip
		if not docs and self.cutting_order_names and self.has_cutting():
			from velocity_ctp.cutting.settings import get_settings

			if not cint(get_settings().allow_fabric_issue_without_request):
				docs = [row(None, None, check=FAIL, message=_("Fabric issued without a Cutting Request."))]
		self.add("cutting_request", _("Cutting Requests"), docs)

	def fabric_issues(self) -> None:
		docs = []
		for fi in live("Fabric Issue", [["job_map", "in", self.job_map_names or [""]]],
					   ["name", "posting_date", "docstatus", "issue_type", "total_qty", "cutting_party", "job_map",
						"material_request"]):  # fmt: skip
			items = frappe.get_all(
				"Fabric Issue Item", filters={"parent": fi.name}, fields=["batch_no", "fabric_item"]
			)
			check, message = draft_note(fi)
			if check == OK and fi.issue_type == "Issue" and not fi.material_request:
				check, message = WARN, _("Issued without a Cutting Request.")
			docs.append(
				row("Fabric Issue", fi.name, fi.posting_date, doc_status(fi), party=fi.cutting_party, qty=fi.total_qty,
					details=_("{0} · {1} m · lot {2}").format(_(fi.issue_type), qty_str(fi.total_qty),
						", ".join(sorted({i.batch_no for i in items if i.batch_no})) or "—")
					+ (" · " + _("Job Map {0}").format(fi.job_map) if len(self.job_map_names) > 1 else "")
					+ (" · " + _("request {0}").format(fi.material_request) if fi.material_request else ""),
					check=check, message=message)
			)  # fmt: skip
		self.add("fabric_issue", _("Fabric Issues"), docs, required=self.has_cutting(),
				 missing=_("Cut without a Fabric Issue on the Job Map."))  # fmt: skip

	def cutting(self) -> None:
		from velocity_ctp.cutting.shade import batch_shades

		markers = []
		marker_rows = live("Cutting Marker", {"garment_order": self.go.name},
						   ["name", "creation", "docstatus", "status", "colour", "batch_no", "no_of_plies", "marker_length",
							"total_planned_pieces", "fabric_required", "cutting_party", "cutting_order"])  # fmt: skip
		shades = batch_shades(mk.batch_no for mk in marker_rows)
		for mk in marker_rows:
			check, message = draft_note(mk)
			if check == OK and not mk.cutting_order:
				check, message = WARN, _("Not linked to a Cutting Order.")
			markers.append(
				row("Cutting Marker", mk.name, mk.creation, doc_status(mk), party=mk.cutting_party, qty=mk.total_planned_pieces,
					details=_("{0} · lot {1} · shade {2} · {3} plies x {4} m · fabric {5} m").format(
						mk.colour, mk.batch_no or "—", shades.get(mk.batch_no) or "—", cint(mk.no_of_plies),
						flt(mk.marker_length, 2), flt(mk.fabric_required, 1)),
					check=check, message=message)
			)  # fmt: skip
		self.add("cutting_marker", _("Cutting Markers"), markers)

		self.cut_good = 0.0
		self.cut_rejected = 0.0
		self.cut_by_party: dict[str, float] = defaultdict(float)
		docs = []
		for name in self.cut_and_issue_names("Cut Receive"):
			if not name:
				continue
			cr = frappe.db.get_value("Cut Receive", name, ["name", "posting_date", "docstatus", "cutting_party",
														   "service_order", "bundle_count", "stock_entry", "cutting_order"], as_dict=True)  # fmt: skip
			if not cr or cint(cr.docstatus) == 2:
				continue
			pieces = frappe.get_all("Cut Receive Piece", filters={"parent": name, "garment_order": self.go.name},
									fields=["cut_qty", "rejected_qty", "good_qty"])  # fmt: skip
			cut_shades = sorted(set(frappe.get_all("Bundle", filters={"cut_receive": name, "garment_order": self.go.name,
																	 "shade": ("is", "set")}, pluck="shade")))  # fmt: skip
			good = sum(flt(p.good_qty) for p in pieces)
			rejected = sum(flt(p.rejected_qty) for p in pieces)
			if cint(cr.docstatus) == 1:
				self.cut_good += good
				self.cut_rejected += rejected
				if cr.cutting_party:
					self.cut_by_party[cr.cutting_party] += good
			check, message = draft_note(cr)
			if check == OK and not cr.stock_entry:
				check, message = FAIL, _("Submitted without its stock entry.")
			if (
				check == OK
				and cr.cutting_party
				and frappe.db.get_value("Supplier", cr.cutting_party)
				and not cr.service_order
			):
				check, message = WARN, _("Contractor cutting without a service order.")
			if check == OK and not cr.cutting_order:
				check, message = WARN, _("Not linked to a Cutting Order.")
			docs.append(
				row("Cut Receive", cr.name, cr.posting_date, doc_status(cr), party=cr.cutting_party, qty=good,
					details=_("Cut {0} · rejected {1} · {2} bundles").format(qty_str(good + rejected), qty_str(rejected),
																			cint(cr.bundle_count))
					+ (" · " + _("shade {0}").format(", ".join(cut_shades)) if cut_shades else "")
					+ (" · " + _("service order {0}").format(cr.service_order) if cr.service_order else ""),
					check=check, message=message)
			)  # fmt: skip
		self.add("cut_receive", _("Cut Receives"), docs)

	def bundles(self) -> None:
		rows = frappe.get_all("Bundle", filters={"garment_order": self.go.name},
							  fields=["status", "current_process", "qty", "cut_qty", "pending_repair_qty", "packed_qty",
									  "order_colour", "colour", "shade"])  # fmt: skip
		colour_shades: dict[str, set] = defaultdict(set)
		for b in rows:
			if b.shade:
				colour_shades[b.order_colour or b.colour].add(b.shade)
		by_state = defaultdict(lambda: [0, 0.0])
		for b in rows:
			key = _(b.status) + (
				f" · {_(b.current_process)}" if b.current_process and b.status != "Packed" else ""
			)
			by_state[key][0] += 1
			by_state[key][1] += flt(b.qty)
		self.bundle_qty = sum(flt(b.qty) for b in rows)
		self.repair_by_process: dict[str, float] = defaultdict(float)
		for b in rows:
			if flt(b.pending_repair_qty) and b.current_process:
				self.repair_by_process[b.current_process] += flt(b.pending_repair_qty)
		self.bundle_packed = sum(flt(b.packed_qty) for b in rows)
		# Bundles shrink as later processes reject pieces; cut_qty keeps what each held at cutting.
		bundle_cut = sum(flt(b.cut_qty or b.qty) for b in rows)
		check, message = OK, None
		if rows and abs(bundle_cut - self.cut_good) > EPS:
			check, message = (
				FAIL,
				_("Bundles were made for {0} pcs; the Cut Receives give {1} good pcs.").format(
					qty_str(bundle_cut), qty_str(self.cut_good)
				),
			)
		mixed = {c: v for c, v in colour_shades.items() if len(v) > 1}
		if check == OK and mixed:
			check, message = (
				WARN,
				_("Mixed shades: {0}.").format(
					"; ".join(f"{c} ({', '.join(sorted(v))})" for c, v in sorted(mixed.items()))
				),
			)
		docs = []
		if rows:
			docs.append(
				row("Bundle", None, status=_("{0} bundles").format(len(rows)), qty=self.bundle_qty,
					details=_("made for {0} pcs at cutting").format(qty_str(bundle_cut)) + " · " + " · ".join(f"{k}: {v[0]} ({qty_str(v[1])} pcs)" for k, v in sorted(by_state.items()))
					+ ("".join(f" · {c}: " + _("shade {0}").format(", ".join(sorted(v))) for c, v in sorted(colour_shades.items()))),
					check=check, message=message)
			)  # fmt: skip
		self.add(
			"bundle", _("Bundles"), docs, required=self.has_cutting(), missing=_("Cut, but no bundles exist.")
		)

	# ------------------------------------------------------------------ production
	def processes(self) -> None:
		from velocity_ctp.production.flow import active_processes

		order = [p.name for p in active_processes()]
		issues = frappe.db.sql(
			"""select pi.name, pi.posting_date, pi.docstatus, pi.production_process, pi.party, pi.service_order,
				sum(pib.qty) qty, count(pib.name) bundles
			from `tabProcess Issue` pi join `tabProcess Issue Bundle` pib on pib.parent = pi.name
			where pib.garment_order = %s and pi.docstatus < 2
			group by pi.name order by pi.posting_date, pi.creation""",
			self.go.name,
			as_dict=True,
		)
		receives = frappe.db.sql(
			"""select pr.name, pr.posting_date, pr.docstatus, pr.production_process, pr.party,
				sum(prb.issued_qty) issued, sum(prb.fresh_qty) fresh, sum(prb.rejected_qty) rejected,
				sum(prb.repair_qty) repair, count(prb.name) bundles, max(prb.service_order) service_order
			from `tabProcess Receive` pr join `tabProcess Receive Bundle` prb on prb.parent = pr.name
			where prb.garment_order = %s and pr.docstatus < 2
			group by pr.name order by pr.posting_date, pr.creation""",
			self.go.name,
			as_dict=True,
		)
		self.process_totals: dict[str, dict] = {}
		self.issue_names = [i.name for i in issues]
		processes = sorted(
			{r.production_process for r in issues + receives},
			key=lambda p: order.index(p) if p in order else 99,
		)
		for process in processes:
			totals = {"issued": 0.0, "fresh": 0.0, "rejected": 0.0, "repair": 0.0, "party": set()}
			docs = []
			for i in (x for x in issues if x.production_process == process):
				check, message = draft_note(i)
				if cint(i.docstatus) == 1:
					totals["issued"] += flt(i.qty)
				if i.party:
					totals["party"].add(i.party)
				if check == OK and i.party and not i.service_order:
					check, message = WARN, _("Issued to a contractor without a service order.")
				docs.append(
					row("Process Issue", i.name, i.posting_date, doc_status(i), party=i.party or _("In-house"), qty=i.qty,
						details=_("Issued {0} bundles").format(cint(i.bundles))
						+ (" · " + _("service order {0}").format(i.service_order) if i.service_order else ""),
						check=check, message=message)
				)  # fmt: skip
			for r in (x for x in receives if x.production_process == process):
				check, message = draft_note(r)
				if cint(r.docstatus) == 1:
					for k in ("fresh", "rejected", "repair"):
						totals[k] += flt(r[k])
				docs.append(
					row("Process Receive", r.name, r.posting_date, doc_status(r), party=r.party or _("In-house"),
						qty=r.fresh,
						details=_("Fresh {0} · rejected {1} · repair {2} ({3} bundles)").format(
							qty_str(r.fresh), qty_str(r.rejected), qty_str(r.repair), cint(r.bundles)),
						check=check, message=message)
				)  # fmt: skip
			self.process_totals[process] = totals
			self.add(
				f"process_{frappe.scrub(process)}",
				_("{0}: Process Issues and Receives").format(_(process)),
				docs,
			)

	def contractor_bills(self) -> None:
		lines = frappe.db.sql(
			"""select cbr.name, cbr.posting_date, cbr.docstatus, cbr.supplier, cbr.purchase_invoice,
				i.production_process, sum(i.fresh_qty) qty, sum(i.amount) amount
			from `tabContractor Bill Run` cbr join `tabContractor Bill Run Item` i on i.parent = cbr.name
			where i.garment_order = %s and cbr.docstatus < 2
			group by cbr.name, i.production_process order by cbr.posting_date, cbr.name""",
			self.go.name,
			as_dict=True,
		)
		currency = frappe.get_cached_value("Company", self.go.company, "default_currency") if self.go.get("company") \
			else frappe.db.get_default("currency")  # fmt: skip
		self.billed = defaultdict(float)
		runs: dict[str, dict] = {}
		for b in lines:
			run = runs.setdefault(b.name, {**b, "qty": 0.0, "amount": 0.0, "processes": []})
			run["qty"] += flt(b.qty)
			run["amount"] += flt(b.amount)
			run["processes"].append(_(b.production_process))
			if cint(b.docstatus) == 1:
				self.billed[(b.supplier, b.production_process)] += flt(b.qty)
		docs = []
		for b in runs.values():
			check, message = draft_note(frappe._dict(b))
			if check == OK and not b["purchase_invoice"]:
				check, message = FAIL, _("Submitted without its Purchase Invoice.")
			docs.append(
				row("Contractor Bill Run", b["name"], b["posting_date"], doc_status(frappe._dict(b)), party=b["supplier"],
					qty=b["qty"], value=b["amount"], currency=currency,
					details=_("{0} · invoice {1}").format(", ".join(b["processes"]), b["purchase_invoice"] or "—"),
					check=check, message=message)
			)  # fmt: skip
		self.add("contractor_bill_run", _("Contractor Bill Runs"), docs)

	# ------------------------------------------------------------------ packing and shipment
	def packing_lists(self) -> None:
		docs = []
		self.packed = 0.0
		self.packed_to_dn = 0.0
		self.pl_names = []
		for pl in live("Packing List", {"garment_order": self.go.name},
					   ["name", "packing_date", "docstatus", "total_pcs", "total_cartons", "net_weight",
						"gross_weight", "delivery_note", "sales_order"]):  # fmt: skip
			check, message = draft_note(pl)
			if cint(pl.docstatus) == 1:
				self.packed += flt(pl.total_pcs)
				self.pl_names.append(pl.name)
				if pl.delivery_note:
					self.packed_to_dn += flt(pl.total_pcs)
			if check == OK and pl.sales_order and pl.sales_order not in self.sales_order_names:
				check, message = FAIL, _("Its Sales Order {0} is not this order's.").format(pl.sales_order)
			docs.append(
				row("Packing List", pl.name, pl.packing_date, doc_status(pl), qty=pl.total_pcs,
					details=_("{0} cartons · net {1} kg · gross {2} kg").format(cint(pl.total_cartons), flt(pl.net_weight, 2),
																				 flt(pl.gross_weight, 2))
					+ (" · " + _("shipped on {0}").format(pl.delivery_note) if pl.delivery_note else " · " + _("not shipped yet")),
					check=check, message=message)
			)  # fmt: skip
		self.add("packing_list", _("Packing Lists"), docs)

	def delivery_notes(self) -> None:
		names = set(frappe.get_all("Delivery Note", filters={"garment_order": self.go.name}, pluck="name"))
		if self.pl_names:
			names |= set(
				parents("Shipment Packing List", {"packing_list": ["in", self.pl_names]}, "Delivery Note")
			)
		docs = []
		self.shipped = 0.0
		self.dn_names = []
		self.dn_currency = set()
		for dn in live("Delivery Note", [["name", "in", list(names) or [""]]],
					   ["name", "posting_date", "docstatus", "status", "customer", "total_qty", "grand_total", "currency",
						"is_return", "per_billed"]):  # fmt: skip
			check, message = draft_note(dn)
			items = frappe.get_all(
				"Delivery Note Item", filters={"parent": dn.name}, fields=["against_sales_order", "qty"]
			)
			if cint(dn.docstatus) == 1:
				self.shipped += flt(dn.total_qty)
				self.dn_names.append(dn.name)
				self.dn_currency.add(dn.currency)
			if check == OK and any(
				i.against_sales_order and i.against_sales_order not in self.sales_order_names for i in items
			):
				check, message = FAIL, _("A row is against another order's Sales Order.")
			elif check == OK and any(not i.against_sales_order for i in items):
				check, message = FAIL, _("A row has no Sales Order link.")
			pls = frappe.get_all(
				"Shipment Packing List",
				filters={"parent": dn.name, "parenttype": "Delivery Note"},
				pluck="packing_list",
			)
			docs.append(
				row("Delivery Note", dn.name, dn.posting_date, doc_status(dn), party=dn.customer, qty=dn.total_qty,
					value=dn.grand_total, currency=dn.currency,
					details=(_("Return") + " · " if dn.is_return else "") + _("Packing Lists {0} · billed {1}%").format(
						", ".join(pls) or "—", flt(dn.per_billed, 1)),
					check=check, message=message)
			)  # fmt: skip
		self.add("delivery_note", _("Delivery Notes"), docs, required=self.packed_to_dn > 0,
				 missing=_("Packing Lists show a Delivery Note that was not found."))  # fmt: skip

	def gate_outwards(self) -> None:
		refs = []
		if self.dn_names:
			refs.append(("Delivery Note", self.dn_names))
		if self.issue_names:
			refs.append(("Process Issue", self.issue_names))
		docs = []
		seen = set()
		for ref_type, names in refs:
			for g in live("Gate Outward", [["reference_doctype", "=", ref_type], ["reference_name", "in", names]],
						  ["name", "entry_date", "docstatus", "gate_pass_type", "workflow_state", "party", "total_qty",
						   "reference_name"]):  # fmt: skip
				seen.add(g.reference_name)
				check, message = draft_note(g)
				docs.append(
					row("Gate Outward", g.name, g.entry_date, doc_status(g), workflow_approver("Gate Outward", g.name),
						g.party, qty=g.total_qty,
						details=_("{0} for {1}").format(_(g.gate_pass_type), g.reference_name), check=check, message=message)
				)  # fmt: skip
		# Every Delivery Note and every contractor issue should leave through the gate
		missing = [n for n in self.dn_names if n not in seen]
		missing += [n for n in self.issue_names
					if frappe.db.get_value("Process Issue", n, "party")
					and cint(frappe.db.get_value("Process Issue", n, "docstatus")) == 1 and n not in seen]  # fmt: skip
		for name in missing:
			doctype = "Delivery Note" if name in self.dn_names else "Process Issue"
			docs.append(row(doctype, name, check=WARN, status=_("No gate pass"),
							message=_("No submitted Gate Outward refers to it.")))  # fmt: skip
		self.add("gate_outward", _("Gate Outwards"), docs)

	def sales_invoices(self) -> None:
		names = set(frappe.get_all("Sales Invoice", filters={"garment_order": self.go.name}, pluck="name"))
		if self.dn_names:
			names |= set(
				parents("Sales Invoice Item", {"delivery_note": ["in", self.dn_names]}, "Sales Invoice")
			)
		if self.sales_order_names:
			names |= set(
				parents(
					"Sales Invoice Item", {"sales_order": ["in", self.sales_order_names]}, "Sales Invoice"
				)
			)
		docs = []
		self.invoiced = 0.0
		for si in live("Sales Invoice", [["name", "in", list(names) or [""]]],
					   ["name", "posting_date", "docstatus", "status", "customer", "total_qty", "grand_total", "currency",
						"conversion_rate", "base_grand_total", "invoice_category", "sales_partner", "total_commission",
						"commission_journal_entry", "is_return"]):  # fmt: skip
			check, message = draft_note(si)
			items = frappe.get_all(
				"Sales Invoice Item",
				filters={"parent": si.name},
				fields=["item_code", "rate", "delivery_note"],
			)
			if cint(si.docstatus) == 1:
				self.invoiced += flt(si.total_qty)
			wrong_rate = [
				i.item_code
				for i in items
				if i.item_code in self.so_rates and abs(flt(i.rate) - self.so_rates[i.item_code]) > EPS
			]
			if check == OK and si.currency != self.go.currency:
				check, message = (
					FAIL,
					_("Currency {0} differs from the order ({1}).").format(si.currency, self.go.currency),
				)
			elif check == OK and wrong_rate:
				check, message = FAIL, _("Rate differs from the Sales Order for {0}.").format(wrong_rate[0])
			elif check == OK and any(not i.delivery_note for i in items):
				check, message = WARN, _("A row is not against a Delivery Note.")
			elif (
				check == OK
				and si.sales_partner
				and flt(si.total_commission)
				and not si.commission_journal_entry
			):
				check, message = FAIL, _("Agent commission without its Journal Entry.")
			details = [_(si.invoice_category or "")]
			if si.currency != frappe.get_cached_value(
				"Company", frappe.defaults.get_global_default("company"), "default_currency"
			):
				details.append(
					_("rate {0} · base {1}").format(
						flt(si.conversion_rate, 4),
						frappe.format(si.base_grand_total, {"fieldtype": "Currency"}),
					)
				)
			if si.sales_partner:
				details.append(_("agent {0}: {1}").format(si.sales_partner, frappe.format(si.total_commission, {"fieldtype": "Currency"}))
							   + (f" ({si.commission_journal_entry})" if si.commission_journal_entry else ""))  # fmt: skip
			docs.append(
				row("Sales Invoice", si.name, si.posting_date, doc_status(si), party=si.customer, qty=si.total_qty,
					value=si.grand_total, currency=si.currency, details=" · ".join(d for d in details if d),
					check=check, message=message)
			)  # fmt: skip
		self.add("sales_invoice", _("Sales Invoices"), docs, required=self.shipped > 0,
				 missing=_("Shipped, but not invoiced."))  # fmt: skip

	# ------------------------------------------------------------------ quantity flow
	def quantity_flow(self) -> None:
		go = self.go
		ordered, planned = flt(go.total_order_qty), flt(go.total_cutting_qty)
		tolerance = flt(frappe.db.get_single_value("Velocity Settings", "cut_over_tolerance_percent"))
		flow = []

		def stage(label, qty, expected=None, check=OK, message=None, extra=None):
			flow.append(
				{
					"stage": label,
					"qty": qty,
					"expected": expected,
					"check": check,
					"message": message,
					"extra": extra,
				}
			)

		stage(_("Ordered"), ordered)
		stage(_("Planned to cut (with excess)"), planned, ordered)
		check, message = OK, None
		if self.cut_good > planned * (1 + tolerance / 100) + EPS:
			check, message = FAIL, _("Cut more than planned plus {0}% tolerance.").format(flt(tolerance))
		elif self.has_cutting() and self.cut_good + EPS < ordered and go.status == "Completed":
			check, message = WARN, _("Fewer good pieces than ordered.")
		stage(
			_("Cut (good)"),
			self.cut_good,
			planned,
			check,
			message,
			_("rejected {0}").format(qty_str(self.cut_rejected)),
		)

		previous_label, previous_good = _("Cutting"), self.cut_good
		for process, t in self.process_totals.items():
			# Repair pieces stay open on the issue and come back on a later receive as fresh or rejected,
			# so every piece issued ends as one of those two; the bundles show what is in repair now.
			received = t["fresh"] + t["rejected"]
			in_repair = self.repair_by_process.get(process, 0)
			check, message = OK, None
			if t["issued"] > previous_good + EPS:
				check, message = (
					FAIL,
					_("Issued {0}, but only {1} came out of {2}.").format(
						qty_str(t["issued"]), qty_str(previous_good), previous_label
					),
				)
			elif received > t["issued"] + EPS:
				check, message = FAIL, _("Received more than issued.")
			open_qty = t["issued"] - received
			stage(_("{0}: issued").format(_(process)), t["issued"], previous_good, check, message,
				  ", ".join(sorted(t["party"])) or _("In-house"))  # fmt: skip
			stage(_("{0}: received fresh").format(_(process)), t["fresh"], t["issued"], OK if open_qty <= EPS else WARN,
				  _("{0} pcs still at {1}.").format(qty_str(open_qty), _(process)) if open_qty > EPS else None,
				  _("rejected {0} · in repair {1}").format(qty_str(t["rejected"]), qty_str(in_repair)))  # fmt: skip
			previous_label, previous_good = _(process), t["fresh"]

		check, message = OK, None
		if self.packed > previous_good + EPS:
			check, message = FAIL, _("Packed more than came out of {0}.").format(previous_label)
		elif self.bundle_packed and abs(self.bundle_packed - self.packed) > EPS:
			check, message = FAIL, _("Bundles show {0} pcs packed.").format(qty_str(self.bundle_packed))
		stage(_("Packed"), self.packed, previous_good, check, message)

		check, message = OK, None
		if self.shipped > self.packed + EPS:
			check, message = FAIL, _("Shipped more than packed.")
		elif abs(self.shipped - self.packed_to_dn) > EPS:
			check, message = (
				FAIL,
				_("Delivery Notes hold {0} pcs; their Packing Lists {1}.").format(
					qty_str(self.shipped), qty_str(self.packed_to_dn)
				),
			)
		elif self.packed - self.shipped > EPS:
			check, message = (
				WARN,
				_("{0} pcs packed, not shipped yet.").format(qty_str(self.packed - self.shipped)),
			)
		stage(_("Shipped"), self.shipped, self.packed, check, message)

		check, message = OK, None
		if abs(self.invoiced - self.shipped) > EPS:
			check = FAIL if self.invoiced > self.shipped else WARN
			message = _("Invoiced {0}; shipped {1}.").format(qty_str(self.invoiced), qty_str(self.shipped))
		stage(_("Invoiced"), self.invoiced, self.shipped, check, message)

		# contractor work billed vs done
		for party, good in sorted(self.cut_by_party.items()):
			billed = self.billed.get((party, "Cutting"), 0.0)
			check = OK if abs(billed - good) <= EPS else WARN
			stage(_("Cutting: billed by {0}").format(party), billed, good, check,
				  None if check == OK else _("{0} pcs not billed yet.").format(qty_str(good - billed)))  # fmt: skip
		for process, t in self.process_totals.items():
			for party in sorted(t["party"]):
				billed = self.billed.get((party, process), 0.0)
				if billed or t["fresh"]:
					check = OK if abs(billed - t["fresh"]) <= EPS else WARN
					stage(_("{0}: billed by {1}").format(_(process), party), billed, t["fresh"], check,
						  None if check == OK else _("{0} pcs not billed yet.").format(qty_str(t["fresh"] - billed)))  # fmt: skip
		self.flow = flow
