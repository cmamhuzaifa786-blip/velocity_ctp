# Copyright (c) 2026, Muhammad Huzaifa and contributors
# For license information, please see license.txt

"""Cutting Order: what to cut from a Ready to Cut Job Map (orders, colours, sizes, inseams, quantities),
when and by whom. Cutting Markers and Cut Receives reference it and cannot exceed it; its fabric is
asked for with a Cutting Request (a standard Material Request, Material Transfer, Fabric Store -> Cutting
WIP) that goes through approval before the Fabric Issue.
"""

from __future__ import annotations

import math
from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate, nowdate

from velocity_ctp.cutting import ledger, stock
from velocity_ctp.cutting.settings import get_settings
from velocity_ctp.setup.install import get_default_company
from velocity_ctp.velocity_ctp.doctype.style.style import size_label

OPEN_STATUSES = ("Open", "Partly Cut")


def allowed_qty(qty: int) -> int:
	"""A quantity with the cut-over tolerance of Velocity Settings."""
	tolerance = flt(get_settings().cut_over_tolerance_percent)
	return math.floor(cint(qty) * (1 + tolerance / 100) + 1e-9)


def line_key(row) -> ledger.PieceKey:
	return ledger.piece_key(row.garment_order, row.colour, row.size, row.get("inseam"))


def committed_quantities(garment_orders: list[str], exclude: str | None = None) -> dict[ledger.PieceKey, int]:
	"""Pieces planned on submitted Cutting Orders (a closed order counts only what it cut)."""
	co = frappe.qb.DocType("Cutting Order")
	coi = frappe.qb.DocType("Cutting Order Item")
	query = (
		frappe.qb.from_(coi)
		.inner_join(co)
		.on(co.name == coi.parent)
		.select(co.status, coi.garment_order, coi.colour, coi.size, coi.inseam, coi.qty, coi.cut_qty)
		.where(
			(co.docstatus == 1)
			& coi.garment_order.isin(garment_orders or [""])
			& (coi.parenttype == "Cutting Order")
		)
	)
	if exclude:
		query = query.where(co.name != exclude)
	result: dict[ledger.PieceKey, int] = defaultdict(int)
	for status, order, colour, size, inseam, qty, cut in query.run():
		planned = cint(cut) if status == "Closed" else max(cint(qty), cint(cut))
		result[ledger.piece_key(order, colour, size, inseam)] += planned
	return result


def cut_without_order(garment_orders: list[str]) -> dict[ledger.PieceKey, int]:
	"""Pieces cut by Cut Receives made before Cutting Orders existed (no Cutting Order on them)."""
	cr = frappe.qb.DocType("Cut Receive")
	crp = frappe.qb.DocType("Cut Receive Piece")
	result: dict[ledger.PieceKey, int] = defaultdict(int)
	for order, colour, size, inseam, qty in (
		frappe.qb.from_(crp)
		.inner_join(cr)
		.on(cr.name == crp.parent)
		.select(crp.garment_order, crp.colour, crp.size, crp.inseam, crp.cut_qty)
		.where(
			(cr.docstatus == 1)
			& (cr.cutting_order.isnull() | (cr.cutting_order == ""))
			& crp.garment_order.isin(garment_orders or [""])
			& (crp.parenttype == "Cut Receive")
		)
		.run()
	):
		result[ledger.piece_key(order, colour, size, inseam)] += cint(qty)
	return result


def order_lines(garment_orders: list[str]) -> dict[ledger.PieceKey, frappe._dict]:
	rows = frappe.get_all(
		"Garment Order Item",
		filters={"parent": ("in", garment_orders or [""]), "parenttype": "Garment Order"},
		fields=["parent", "colour", "size", "inseam", "cutting_qty", "idx"],
		order_by="parent asc, idx asc",
	)
	return {ledger.piece_key(r.parent, r.colour, r.size, r.inseam): r for r in rows}


class CuttingOrder(Document):
	def validate(self) -> None:
		if not self.company:
			self.company = get_default_company()
		if self.docstatus == 0:
			self.validate_job_map()
		self.validate_party()
		self.validate_lines()
		self.total_qty = sum(cint(r.qty) for r in self.items)
		if self.docstatus == 0:
			self.status = "Draft"

	def validate_job_map(self) -> None:
		status = frappe.db.get_value("Job Map", self.job_map, "status")
		if status != "Ready to Cut":
			frappe.throw(
				_("A Cutting Order needs a Job Map that is Ready to Cut. Job Map {0} is {1}.").format(
					frappe.bold(self.job_map), frappe.bold(_(status or ""))
				)
			)

	def validate_party(self) -> None:
		if self.cutting_type != "Contractor":
			self.cutting_party = None
			self.service_order = None
			return
		if not self.cutting_party:
			frappe.throw(_("Please select the cutting contractor."))
		if self.service_order:
			from velocity_ctp.procurement.services import find_row

			for order in sorted({r.garment_order for r in self.items}):
				find_row(self.service_order, self.cutting_party, stock.CUTTING_PROCESS, order)

	def validate_lines(self) -> None:
		if not self.items:
			frappe.throw(_("Please add what to cut (Get Lines fills them from the Job Map)."))
		on_job = set(
			frappe.get_all(
				"Job Map Order",
				filters={"parent": self.job_map, "parenttype": "Job Map"},
				pluck="garment_order",
			)
		)
		orders = sorted({r.garment_order for r in self.items})
		lines = order_lines(orders)
		committed = committed_quantities(orders, exclude=self.name)
		for key, qty in cut_without_order(orders).items():
			committed[key] += qty
		styles = dict(
			frappe.get_all(
				"Garment Order", filters={"name": ("in", orders)}, fields=["name", "style"], as_list=True
			)
		)
		seen = set()
		for row in self.items:
			label = _("Row {0}").format(row.idx)
			if row.garment_order not in on_job:
				frappe.throw(
					_("{0}: Garment Order {1} is not on Job Map {2}.").format(
						label, frappe.bold(row.garment_order), frappe.bold(self.job_map)
					)
				)
			key = line_key(row)
			line = lines.get(key)
			if not line:
				frappe.throw(
					_("{0}: {1} / {2} is not a line of Garment Order {3}.").format(
						label, row.colour, size_label(row.size, row.inseam), row.garment_order
					)
				)
			if key in seen:
				frappe.throw(_("{0}: this order line is entered more than once.").format(label))
			seen.add(key)
			row.colour, row.size, row.inseam = line.colour, line.size, line.inseam or None
			row.style = styles.get(row.garment_order)
			row.cutting_qty = cint(line.cutting_qty)
			if cint(row.qty) <= 0:
				frappe.throw(_("{0}: Qty to Cut must be greater than zero.").format(label))
			allowed = allowed_qty(row.cutting_qty)
			if committed.get(key, 0) + cint(row.qty) > allowed:
				frappe.throw(
					_(
						"{0}: {1} / {2} of {3}: cutting quantity is {4} (with tolerance {5}). Other Cutting Orders and "
						"earlier cuts already take {6}, so at most {7} can be added here."
					).format(
						label, row.colour, size_label(row.size, row.inseam), row.garment_order, row.cutting_qty,
						allowed, committed.get(key, 0), max(allowed - committed.get(key, 0), 0),
					),
					title=_("More Than the Order"),
				)  # fmt: skip

	def on_submit(self) -> None:
		self.db_set("status", "Open")

	def on_cancel(self) -> None:
		self.db_set("status", "Cancelled")

	def update_progress(self) -> None:
		"""Cut quantities from the submitted Cut Receives of this Cutting Order."""
		cut: dict[ledger.PieceKey, int] = defaultdict(int)
		cr = frappe.qb.DocType("Cut Receive")
		crp = frappe.qb.DocType("Cut Receive Piece")
		for order, colour, size, inseam, qty in (
			frappe.qb.from_(crp)
			.inner_join(cr)
			.on(cr.name == crp.parent)
			.select(crp.garment_order, crp.colour, crp.size, crp.inseam, crp.cut_qty)
			.where((cr.docstatus == 1) & (cr.cutting_order == self.name) & (crp.parenttype == "Cut Receive"))
			.run()
		):
			cut[ledger.piece_key(order, colour, size, inseam)] += cint(qty)
		for row in self.items:
			row.db_set("cut_qty", cut.get(line_key(row), 0), update_modified=False)
		total_cut = sum(cut.values())
		per_cut = min(flt(total_cut / cint(self.total_qty) * 100, 2), 100) if cint(self.total_qty) else 0
		status = self.status
		if self.docstatus == 1 and status != "Closed":
			status = "Cut" if per_cut >= 100 else ("Partly Cut" if total_cut else "Open")
		self.db_set({"total_cut_qty": total_cut, "per_cut": per_cut, "status": status}, update_modified=False)

	def check_open(self) -> None:
		if self.docstatus != 1 or self.status not in OPEN_STATUSES:
			frappe.throw(
				_("Cutting Order {0} is {1}; only an open Cutting Order can be used.").format(
					frappe.bold(self.name), _(self.status)
				)
			)

	def quantities(self) -> dict[ledger.PieceKey, int]:
		return {line_key(r): cint(r.qty) for r in self.items}

	# ------------------------------------------------------------------
	# Fabric for the Cutting Request
	# ------------------------------------------------------------------

	def fabric_requirement(self) -> tuple[dict[str, float], str]:
		"""{fabric item: qty} from this order's Cutting Markers (submitted or draft), else from the
		Material Plans (consumption per piece with wastage x pieces to cut)."""
		need: dict[str, float] = defaultdict(float)
		for m in frappe.get_all(
			"Cutting Marker",
			filters={"cutting_order": self.name, "docstatus": ("<", 2)},
			fields=["fabric_item", "fabric_required"],
		):
			need[m.fabric_item] += flt(m.fabric_required)
		if need:
			return need, _("Cutting Markers")

		pieces: dict[tuple[str, str], int] = defaultdict(int)
		for row in self.items:
			pieces[(row.garment_order, (row.colour or "").lower())] += cint(row.qty)
		for order in sorted({r.garment_order for r in self.items}):
			plan = frappe.db.get_value("Material Plan", {"garment_order": order, "docstatus": 1}, "name")
			if not plan:
				frappe.throw(
					_(
						"Garment Order {0} has no submitted Material Plan and this Cutting Order has no markers, "
						"so the fabric cannot be worked out. Make the markers first."
					).format(frappe.bold(order))
				)
			for f in frappe.get_all(
				"Material Plan Fabric",
				filters={"parent": plan, "parenttype": "Material Plan"},
				fields=["fabric_item", "colour", "consumption_per_pc", "wastage_percent"],
			):
				qty = sum(
					q
					for (o, colour), q in pieces.items()
					if o == order and (not f.colour or colour == f.colour.lower())
				)
				need[f.fabric_item] += qty * flt(f.consumption_per_pc) * (1 + flt(f.wastage_percent) / 100)
		return need, _("Material Plan")


def requested_fabric(cutting_order: str, exclude: str | None = None) -> dict[str, float]:
	"""Fabric already asked for on Cutting Requests of this order that are not cancelled (other than
	`exclude`)."""
	result: dict[str, float] = defaultdict(float)
	for item, qty in frappe.db.sql(
		"""select mri.item_code, sum(mri.stock_qty) from `tabMaterial Request Item` mri
		join `tabMaterial Request` mr on mr.name = mri.parent
		where mr.cutting_order = %s and mr.docstatus < 2 and mr.status != 'Stopped' and mr.name != %s
		group by mri.item_code""",
		(cutting_order, exclude or ""),
	):
		result[item] = flt(qty)
	return result


def update_progress(cutting_order: str | None) -> None:
	if cutting_order:
		frappe.get_doc("Cutting Order", cutting_order).update_progress()


@frappe.whitelist()
def get_lines(job_map: str, cutting_order: str | None = None) -> list[dict]:
	"""Order lines of the Job Map with the cutting quantity not yet cut or planned on other Cutting Orders."""
	frappe.has_permission("Cutting Order", "read", throw=True)
	orders = frappe.get_all(
		"Job Map Order",
		filters={"parent": job_map, "parenttype": "Job Map"},
		pluck="garment_order",
		order_by="idx asc",
	)
	lines = order_lines(orders)
	committed = committed_quantities(orders, exclude=cutting_order)
	for key, qty in cut_without_order(orders).items():
		committed[key] += qty
	styles = dict(
		frappe.get_all(
			"Garment Order", filters={"name": ("in", orders or [""])}, fields=["name", "style"], as_list=True
		)
	)
	result = []
	for key, line in lines.items():
		remaining = cint(line.cutting_qty) - committed.get(key, 0)
		if remaining > 0:
			result.append(
				{
					"garment_order": line.parent,
					"style": styles.get(line.parent),
					"colour": line.colour,
					"size": line.size,
					"inseam": line.inseam,
					"cutting_qty": cint(line.cutting_qty),
					"qty": remaining,
				}
			)
	return result


@frappe.whitelist(methods=["POST"])
def make_cutting_request(cutting_order: str) -> str:
	"""Draft Cutting Request (Material Request, Material Transfer, Fabric Store -> Cutting WIP) for the fabric
	of this Cutting Order not yet requested. It is sent for approval by a Velocity Cutting Approver."""
	doc = frappe.get_doc("Cutting Order", cutting_order)
	doc.check_permission("write")
	doc.check_open()
	need, source = doc.fabric_requirement()
	already = requested_fabric(doc.name)
	items = []
	for item, qty in sorted(need.items()):
		uom = frappe.db.get_value("Item", item, "stock_uom")
		open_qty = flt(qty - already.get(item, 0), 3)
		if open_qty > 0.0005:
			items.append({"item_code": item, "qty": open_qty, "uom": uom, "stock_uom": uom})
	if not items:
		frappe.throw(
			_("All fabric for Cutting Order {0} has already been requested.").format(frappe.bold(doc.name))
		)
	store, wip = stock.get_fabric_store(doc.company), stock.get_cutting_wip(doc.company)
	schedule = doc.planned_date if getdate(doc.planned_date) >= getdate(nowdate()) else nowdate()
	mr = frappe.get_doc(
		{
			"doctype": "Material Request",
			"material_request_type": "Material Transfer",
			"company": doc.company,
			"transaction_date": nowdate(),
			"schedule_date": schedule,
			"set_from_warehouse": store,
			"set_warehouse": wip,
			"cutting_order": doc.name,
			"job_map": doc.job_map,
			"items": [
				{
					**i,
					"schedule_date": schedule,
					"from_warehouse": store,
					"warehouse": wip,
					"conversion_factor": 1,
				}
				for i in items
			],
		}
	)
	# Permission is Cutting Order write (checked above); the request itself is a standard Material Request.
	mr.flags.ignore_permissions = True
	mr.insert()
	mr.add_comment(
		"Info", _("Cutting Request for Cutting Order {0} (fabric from the {1}).").format(doc.name, source)
	)
	doc.db_set("cutting_request", mr.name)
	return mr.name


@frappe.whitelist(methods=["POST"])
def close_cutting_order(cutting_order: str) -> str:
	"""Close an open Cutting Order: what is not cut is released for other Cutting Orders."""
	doc = frappe.get_doc("Cutting Order", cutting_order)
	doc.check_permission("submit")
	doc.check_open()
	doc.db_set("status", "Closed")
	doc.add_comment("Info", _("Closed with {0} of {1} pieces cut.").format(doc.total_cut_qty, doc.total_qty))
	return doc.status


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def job_map_orders(doctype, txt, searchfield, start, page_len, filters):
	"""Garment Orders on the selected Job Map (for the lines' order picker)."""
	return frappe.get_all(
		"Job Map Order",
		filters={
			"parent": (filters or {}).get("job_map") or "",
			"parenttype": "Job Map",
			"garment_order": ("like", f"%{txt}%"),
		},
		fields=["garment_order", "style"],
		as_list=True,
		start=start,
		page_length=page_len,
	)
