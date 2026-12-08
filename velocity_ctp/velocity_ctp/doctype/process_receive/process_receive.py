# Copyright (c) 2026, Muhammad Huzaifa and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from velocity_ctp.production import flow, stock
from velocity_ctp.setup.install import get_default_company
from velocity_ctp.velocity_ctp.doctype.style.style import size_label, variant_key


class ProcessReceive(Document):
	def validate(self) -> None:
		if not self.company:
			self.company = get_default_company()
		self._process_info = flow.validate_process_party(self.production_process, self.party)
		flow.posting_date_check(self.posting_date, _("Posting Date"))
		self.validate_bundles()
		self.calculate_totals()

	def validate_bundles(self) -> None:
		if not self.bundles:
			frappe.throw(_("Please add at least one bundle."))
		names = [r.bundle for r in self.bundles]
		duplicates = sorted({n for n in names if names.count(n) > 1})
		if duplicates:
			frappe.throw(_("Bundle {0} is added more than once.").format(", ".join(duplicates)))

		for row in self.bundles:
			bundle = frappe.get_doc("Bundle", row.bundle)
			if self.docstatus == 0:
				reason = flow.receive_block(bundle, self.production_process, self.party)
				if reason:
					frappe.throw(reason, title=_("Bundle Cannot Be Received"))
				row.process_issue = bundle.open_issue
				row.issued_qty = flow.outstanding_qty(bundle)
				row.from_warehouse = (
					bundle.repair_warehouse if cint(bundle.pending_repair_qty) else bundle.current_warehouse
				)
				row.item_code = bundle.item_code
				issue = frappe.db.get_value(
					"Process Issue",
					bundle.open_issue,
					["piece_rate", "service_order", "service_order_item"],
					as_dict=True,
				)
				row.piece_rate = flt(issue.piece_rate)
				row.service_order, row.service_order_item = issue.service_order, issue.service_order_item
			row.garment_order, row.colour, row.size = bundle.garment_order, bundle.colour, bundle.size
			row.inseam = bundle.inseam
			self.validate_quantities(row)
			self.validate_colour(row, bundle)

	def validate_quantities(self, row) -> None:
		label = _("Bundle {0}").format(row.bundle)
		fresh, rejected, repair = cint(row.fresh_qty), cint(row.rejected_qty), cint(row.repair_qty)
		if min(fresh, rejected, repair) < 0:
			frappe.throw(_("{0}: quantities cannot be negative.").format(label))
		if fresh + rejected + repair != cint(row.issued_qty):
			frappe.throw(
				_("{0}: fresh {1} + rejected {2} + repair {3} = {4}, but {5} pieces are open on {6}.").format(
					label,
					fresh,
					rejected,
					repair,
					fresh + rejected + repair,
					row.issued_qty,
					row.process_issue,
				),
				title=_("Quantities Do Not Add Up"),
			)
		if rejected and not self._process_info.allow_rejection:
			frappe.throw(
				_("{0}: {1} does not allow rejection. Set the rejected quantity to zero.").format(
					label, self.production_process
				)
			)

	def validate_colour(self, row, bundle) -> None:
		"""At a colour-change process (washing) a bundle cut in a base colour turns into its order colour
		automatically. Another colour is allowed only when it is another order colour of the same order."""
		from velocity_ctp.cutting.colours import order_colours

		row.new_item_code = None
		label = _("Bundle {0}").format(row.bundle)
		target = bundle.get("order_colour") or bundle.colour
		current = (bundle.colour or "").lower()
		if (
			self._process_info.allow_colour_change
			and not row.to_colour
			and current != (target or "").lower()
			and not cint(row.repair_qty)
		):
			row.to_colour = target  # automatic conversion to the order colour
		if not row.to_colour or row.to_colour.lower() == current:
			row.to_colour = None
			return
		if not self._process_info.allow_colour_change:
			frappe.throw(_("{0}: {1} does not allow a colour change.").format(label, self.production_process))
		if cint(row.repair_qty):
			frappe.throw(
				_(
					"{0}: the colour can only change when no pieces are left for repair (all good pieces change colour together)."
				).format(label)
			)
		ordered = order_colours(bundle.garment_order)
		if row.to_colour.lower() not in ordered:
			frappe.throw(
				_(
					"{0}: {1} is not a colour of Garment Order {2}. A bundle can change only to an order colour: {3}."
				).format(
					label,
					frappe.bold(row.to_colour),
					bundle.garment_order,
					", ".join(sorted(ordered.values())),
				),
				title=_("Not an Order Colour"),
			)
		row.to_colour = ordered[row.to_colour.lower()]
		style = frappe.get_doc("Style", bundle.style)
		variant = style.get_variant_map().get(variant_key(row.to_colour, bundle.size, bundle.inseam))
		if not variant:
			frappe.throw(
				_(
					"{0}: no item variant exists for {1} / {2} of Style {3}. Run Create Item Variants on the Style."
				).format(label, row.to_colour, size_label(bundle.size, bundle.inseam), bundle.style)
			)
		row.new_item_code = variant

	def calculate_totals(self) -> None:
		self.total_issued = sum(cint(r.issued_qty) for r in self.bundles)
		self.total_fresh = sum(cint(r.fresh_qty) for r in self.bundles)
		self.total_rejected = sum(cint(r.rejected_qty) for r in self.bundles)
		self.total_repair = sum(cint(r.repair_qty) for r in self.bundles)
		received = self.total_fresh + self.total_rejected
		self.rejection_percent = flt(self.total_rejected / received * 100, 2) if received else 0
		self.contractor_amount = flt(
			sum(cint(r.fresh_qty) * flt(r.piece_rate) for r in self.bundles),
			self.precision("contractor_amount"),
		)

	def before_submit(self) -> None:
		for row in self.bundles:
			bundle = frappe.get_doc("Bundle", row.bundle)
			reason = flow.receive_block(bundle, self.production_process, self.party)
			if (
				reason
				or row.process_issue != bundle.open_issue
				or cint(row.issued_qty) != flow.outstanding_qty(bundle)
			):
				frappe.throw(
					reason
					or _("Bundle {0} changed since this document was saved. Please save it again.").format(
						row.bundle
					),
					title=_("Bundle Cannot Be Received"),
				)

	def on_submit(self) -> None:
		wip = frappe.db.get_value("Process", self.production_process, "wip_warehouse")
		rejection = stock.get_rejection_store(self.company) if self.total_rejected else None
		transfers, changes = [], []
		for row in self.bundles:
			bundle = frappe.get_doc("Bundle", row.bundle)
			flow.snapshot(row, bundle)
			row.db_update()
			transfers.append(
				{
					"item_code": row.item_code,
					"qty": row.fresh_qty,
					"s_warehouse": row.from_warehouse,
					"t_warehouse": wip,
				}
			)
			if cint(row.rejected_qty):
				transfers.append(
					{
						"item_code": row.item_code,
						"qty": row.rejected_qty,
						"s_warehouse": row.from_warehouse,
						"t_warehouse": rejection,
					}
				)
			if row.new_item_code:
				# Every good piece of the bundle is in the process WIP after this receive.
				good = cint(bundle.qty) - cint(row.rejected_qty)
				changes.append(
					{"from_item": row.item_code, "to_item": row.new_item_code, "qty": good, "warehouse": wip}
				)
			flow.apply_receive(bundle, self, row, wip)

		remarks = _("Process Receive {0}: {1}{2}").format(
			self.name, self.production_process, f" ({self.party})" if self.party else ""
		)
		self.db_set("stock_entry", stock.make_transfer(self.company, self.posting_date, remarks, transfers))
		self.store_rejected_value(rejection)
		self.absorb(wip, remarks)
		self.db_set(
			"repack_entry",
			stock.make_colour_repack(
				self.company, self.posting_date, _("Colour change on {0}").format(self.name), changes
			),
		)

	def store_rejected_value(self, rejection: str | None) -> None:
		"""Value of each bundle's rejected pieces, at the rate they moved to the Rejection Store."""
		if not rejection or not self.stock_entry:
			return
		rates = {
			r.item_code: flt(r.valuation_rate)
			for r in frappe.get_all(
				"Stock Entry Detail",
				filters={"parent": self.stock_entry, "t_warehouse": rejection},
				fields=["item_code", "valuation_rate"],
			)
		}
		for row in self.bundles:
			if cint(row.rejected_qty):
				row.db_set(
					"rejected_value",
					flt(cint(row.rejected_qty) * rates.get(row.item_code, 0), 2),
					update_modified=False,
				)

	def absorb(self, wip: str, remarks: str) -> None:
		"""Add fresh pieces x rate to the received pieces: contractor charges (outsourced, rate from the
		issue / Service Order) or in-house conversion (the process's absorption rate)."""
		from velocity_ctp.production.absorption import (
			CONTRACTOR_ACCRUAL,
			OVERHEADS_ABSORBED,
			make_absorption_repack,
		)

		outsourced = flow.is_outsourced(self._process_info.process_type, self.party)
		rate_in_house = flt(self._process_info.absorption_rate_per_pc)
		field = "contractor_cost_amount" if outsourced else "conversion_cost_amount"
		lines, total = [], 0.0
		for row in self.bundles:
			rate = flt(row.piece_rate) if outsourced else rate_in_house
			amount = flt(cint(row.fresh_qty) * rate, 2)
			row.db_set(field, amount, update_modified=False)
			total += amount
			if amount:
				lines.append(
					{"item_code": row.item_code, "warehouse": wip, "qty": row.fresh_qty, "amount": amount}
				)
		account = CONTRACTOR_ACCRUAL if outsourced else OVERHEADS_ABSORBED
		entry, _posted = make_absorption_repack(
			self.company, self.posting_date, _("{0} (cost absorbed)").format(remarks), lines, {account: total}
		)
		self.db_set({"absorbed_amount": flt(total, 2), "absorption_entry": entry})

	def before_cancel(self) -> None:
		used = flow.later_use([r.bundle for r in self.bundles], self.doctype, self.name, self.creation)
		if used:
			frappe.throw(
				_("Process Receive {0} cannot be cancelled: {1}. Cancel that first.").format(
					frappe.bold(self.name), used
				),
				title=_("Cannot Cancel"),
			)

	def on_cancel(self) -> None:
		from velocity_ctp.cutting.stock import cancel_stock_entry

		cancel_stock_entry(self.repack_entry)
		cancel_stock_entry(self.absorption_entry)
		cancel_stock_entry(self.stock_entry)
		for row in self.bundles:
			flow.restore(frappe.get_doc("Bundle", row.bundle), row, self.doctype, self.name)


@frappe.whitelist()
def get_colour_options(bundles: list | str) -> dict:
	"""{bundle: [order colours of its Garment Order]} for the To Colour picker."""
	from velocity_ctp.cutting.colours import order_colours

	frappe.has_permission("Process Receive", "read", throw=True)
	bundles = frappe.parse_json(bundles) if isinstance(bundles, str) else bundles
	orders = dict(
		frappe.get_all(
			"Bundle",
			filters={"name": ("in", bundles or [""])},
			fields=["name", "garment_order"],
			as_list=True,
		)
	)
	colours = {order: sorted(order_colours(order).values()) for order in set(orders.values())}
	return {b: colours.get(o, []) for b, o in orders.items()}
