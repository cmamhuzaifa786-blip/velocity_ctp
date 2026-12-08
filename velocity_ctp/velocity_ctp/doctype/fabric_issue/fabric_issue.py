# Copyright (c) 2026, Muhammad Huzaifa and contributors
# For license information, please see license.txt

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from velocity_ctp.cutting import ledger, stock
from velocity_ctp.cutting.settings import get_settings
from velocity_ctp.setup.install import get_default_company


class FabricIssue(Document):
	def validate(self) -> None:
		if not self.company:
			self.company = get_default_company()
		self.validate_job_map()
		self.validate_items()
		self.validate_request()
		self.total_qty = flt(sum(flt(r.qty) for r in self.items), self.precision("total_qty"))

	def on_submit(self) -> None:
		self.db_set("stock_entry", stock.make_fabric_transfer(self))

	def on_cancel(self) -> None:
		if self.issue_type == "Issue":
			self.validate_cancel_issue()
		stock.cancel_stock_entry(self.stock_entry)

	# ------------------------------------------------------------------

	def validate_job_map(self) -> None:
		status = frappe.db.get_value("Job Map", self.job_map, "status")
		if self.issue_type == "Issue" and status != "Ready to Cut":
			frappe.throw(
				_("Fabric can only be issued to a Job Map that is Ready to Cut. Job Map {0} is {1}.").format(
					frappe.bold(self.job_map), frappe.bold(_(status or ""))
				)
			)

	def validate_request(self) -> None:
		"""An issue is made against an approved Cutting Request and cannot exceed it (ERPNext also checks
		the transferred quantity when the Stock Entry is submitted). Without a request only when Velocity
		Settings allow it."""
		if self.issue_type != "Issue":
			self.material_request = None
			self.cutting_order = None
			for row in self.items:
				row.material_request_item = None
			return
		if not self.material_request:
			if not cint(get_settings().allow_fabric_issue_without_request):
				frappe.throw(
					_(
						"Fabric is issued against an approved Cutting Request. Use Get from Cutting Request "
						"(Velocity Settings do not allow an issue without one)."
					),
					title=_("Cutting Request Needed"),
				)
			for row in self.items:
				row.material_request_item = None
			return
		mr = frappe.db.get_value(
			"Material Request",
			self.material_request,
			["docstatus", "status", "cutting_order", "job_map", "material_request_type"],
			as_dict=True,
		)
		if not mr or not mr.cutting_order:
			frappe.throw(_("{0} is not a Cutting Request.").format(frappe.bold(self.material_request)))
		if mr.docstatus != 1 or mr.status in ("Stopped", "Cancelled"):
			frappe.throw(
				_("Cutting Request {0} is not approved yet ({1}).").format(
					frappe.bold(self.material_request), _(mr.status)
				),
				title=_("Not Approved"),
			)
		if mr.job_map != self.job_map:
			frappe.throw(
				_("Cutting Request {0} is for Job Map {1}, not {2}.").format(
					frappe.bold(self.material_request), mr.job_map, self.job_map
				)
			)
		self.cutting_order = mr.cutting_order
		lines = {
			r.name: r
			for r in frappe.get_all(
				"Material Request Item",
				filters={"parent": self.material_request, "parenttype": "Material Request"},
				fields=["name", "item_code", "stock_qty", "ordered_qty"],
			)
		}
		by_item = {r.item_code: r.name for r in lines.values()}
		issued: dict[str, float] = defaultdict(float)
		for row in self.items:
			if not row.material_request_item or row.material_request_item not in lines:
				row.material_request_item = by_item.get(row.fabric_item)
			line = lines.get(row.material_request_item)
			if not line or line.item_code != row.fabric_item:
				frappe.throw(
					_("Row {0}: {1} is not on Cutting Request {2}.").format(
						row.idx, frappe.bold(row.fabric_item), self.material_request
					),
					title=_("Not Requested"),
				)
			issued[line.name] += flt(row.qty)
		for name, qty in issued.items():
			line = lines[name]
			open_qty = flt(flt(line.stock_qty) - flt(line.ordered_qty), 3)
			if qty > open_qty + 1e-6:
				frappe.throw(
					_(
						"{0}: Cutting Request {1} approves {2}, {3} is already issued, so at most {4} can be issued; "
						"{5} is entered."
					).format(
						frappe.bold(line.item_code), self.material_request, flt(line.stock_qty, 3),
						flt(line.ordered_qty, 3), max(open_qty, 0), flt(qty, 3),
					),
					title=_("More Than the Cutting Request"),
				)  # fmt: skip

	def source_warehouse(self) -> str:
		if self.issue_type == "Issue":
			return stock.get_fabric_store(self.company)
		return stock.get_cutting_wip(self.company)

	def validate_items(self) -> None:
		if not self.items:
			frappe.throw(_("Please add at least one fabric row."))

		source = self.source_warehouse()
		requested: dict[tuple[str, str], float] = defaultdict(float)
		for row in self.items:
			label = _("Row {0}").format(row.idx)
			stock.validate_fabric_batch(label, row.fabric_item, row.batch_no)
			if flt(row.qty) <= 0:
				frappe.throw(_("{0}: Qty must be greater than zero.").format(label))
			requested[(row.fabric_item, row.batch_no)] += flt(row.qty)

		if self.issue_type == "Return":
			balances = ledger.job_fabric([self.job_map], exclude_fabric_issue=self.name)[self.job_map]
			for (item, batch), qty in requested.items():
				values = balances.get((item, batch), {"issued": 0, "returned": 0, "used": 0})
				returnable = ledger.fabric_balance(values)
				if qty > returnable + 1e-9:
					frappe.throw(
						_(
							"Batch {0} of {1}: only {2} can be returned for Job Map {3} "
							"(issued {4}, used {5}, already returned {6}); {7} is entered."
						).format(
							frappe.bold(batch),
							frappe.bold(item),
							max(returnable, 0),
							frappe.bold(self.job_map),
							values["issued"],
							values["used"],
							values["returned"],
							qty,
						),
						title=_("Return Exceeds Balance"),
					)

		available = {key: stock.batch_qty(key[1], source) for key in requested}
		for row in self.items:
			row.available_qty = available[(row.fabric_item, row.batch_no)]

		for (item, batch), qty in requested.items():
			if qty > available[(item, batch)] + 1e-9:
				frappe.throw(
					_("Batch {0} of {1} has only {2} available in {3}; {4} is requested.").format(
						frappe.bold(batch),
						frappe.bold(item),
						available[(item, batch)],
						frappe.bold(source),
						qty,
					),
					title=_("Not Enough Fabric"),
				)

	def validate_cancel_issue(self) -> None:
		"""An issue cannot be cancelled if the fabric left for the Job Map would become negative."""
		balances = ledger.job_fabric([self.job_map], exclude_fabric_issue=self.name)[self.job_map]
		for row in self.items:
			values = balances.get((row.fabric_item, row.batch_no), {"issued": 0, "returned": 0, "used": 0})
			if ledger.fabric_balance(values) < -1e-9:
				frappe.throw(
					_(
						"Fabric Issue {0} cannot be cancelled: batch {1} has already been used or returned "
						"for Job Map {2}. Cancel those documents first."
					).format(frappe.bold(self.name), frappe.bold(row.batch_no), frappe.bold(self.job_map))
				)


@frappe.whitelist()
def get_available_qty(fabric_item: str, batch_no: str, issue_type: str, company: str | None = None) -> float:
	"""Batch quantity in the source warehouse of an Issue (Fabric Store) or Return (Cutting WIP)."""
	frappe.has_permission("Fabric Issue", "read", throw=True)
	company = company or get_default_company()
	warehouse = stock.get_fabric_store(company) if issue_type == "Issue" else stock.get_cutting_wip(company)
	return stock.batch_qty(batch_no, warehouse)


@frappe.whitelist()
def get_source_warehouse(issue_type: str, company: str | None = None) -> str:
	frappe.has_permission("Fabric Issue", "read", throw=True)
	company = company or get_default_company()
	return stock.get_fabric_store(company) if issue_type == "Issue" else stock.get_cutting_wip(company)


@frappe.whitelist()
def get_request_items(material_request: str, company: str | None = None) -> dict:
	"""Rows for "Get from Cutting Request": the fabric still to issue on the request, split over the
	batches in the Fabric Store (oldest batch first)."""
	frappe.has_permission("Fabric Issue", "create", throw=True)
	mr = frappe.get_doc("Material Request", material_request)
	if not mr.get("cutting_order"):
		frappe.throw(_("{0} is not a Cutting Request.").format(frappe.bold(material_request)))
	if mr.docstatus != 1:
		frappe.throw(_("Cutting Request {0} is not approved yet.").format(frappe.bold(material_request)))
	company = company or mr.company or get_default_company()
	store = stock.get_fabric_store(company)
	rows, short = [], []
	for line in mr.items:
		need = flt(flt(line.stock_qty) - flt(line.ordered_qty), 3)
		if need <= 0:
			continue
		batches = [
			frappe._dict(batch_no=name, qty=stock.batch_qty(name, store))
			for name in frappe.get_all(
				"Batch",
				filters={"item": line.item_code, "disabled": 0},
				pluck="name",
				order_by="creation asc, name asc",
			)
		]
		for b in [b for b in batches if flt(b.qty) > 0]:
			if need <= 0:
				break
			take = flt(min(need, flt(b.qty)), 3)
			rows.append(
				{
					"fabric_item": line.item_code,
					"batch_no": b.batch_no,
					"qty": take,
					"uom": line.stock_uom,
					"available_qty": flt(b.qty, 3),
					"material_request_item": line.name,
				}
			)
			need = flt(need - take, 3)
		if need > 0:
			short.append(f"{line.item_code}: {need}")
	return {
		"job_map": mr.get("job_map"),
		"cutting_order": mr.get("cutting_order"),
		"items": rows,
		"short": short,
	}
