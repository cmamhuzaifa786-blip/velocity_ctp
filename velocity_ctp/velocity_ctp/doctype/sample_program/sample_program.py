# Copyright (c) 2026, Muhammad Huzaifa and contributors
# For license information, please see license.txt

"""Sample Program: one sample request from a buyer (Proto, Fit, Size Set, Photo, PP, Salesman, Shipment).

After submit the status moves Requested -> In Progress -> Sent -> Approved / Rejected / Re-submit.
Approving a Fit, Size Set, Photo or PP sample ticks the same approval on the Job Map; undoing it is blocked
once cutting has started. A rejection with buyer comments asks for a re-submit (status Re-submit and
"Create > Re-submit" makes the next sample). Stock used for the sample is issued with a Department Issue
against the Sample Program, so its cost is recorded here.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate, nowdate

from velocity_ctp.setup.install import get_default_company

# Sample type -> Job Map approval field.
JOB_MAP_APPROVAL = {
	"Fit": "fit_sample_approved",
	"Size Set": "size_set_sample_approved",
	"Photo": "photo_sample_approved",
	"PP": "pp_sample_approved",
}
OPEN_STATUSES = ("Requested", "In Progress", "Sent", "Re-submit")
NEEDS_SENT = ("Sent", "Approved", "Rejected", "Re-submit")


class SampleProgram(Document):
	def validate(self) -> None:
		if not self.company:
			self.company = get_default_company()
		self.validate_style()
		self.validate_items()
		if self.made_by != "Contractor":
			self.contractor = None
		if self.docstatus == 0:
			self.status = "Requested"

	def validate_style(self) -> None:
		style = frappe.db.get_value("Style", self.style, ["customer"], as_dict=True)
		if style and style.customer and style.customer != self.customer:
			frappe.throw(
				_("Style {0} belongs to customer {1}, not {2}.").format(
					frappe.bold(self.style), style.customer, self.customer
				)
			)
		if self.garment_order:
			go = frappe.db.get_value(
				"Garment Order", self.garment_order, ["style", "docstatus"], as_dict=True
			)
			if not go or go.docstatus == 2 or go.style != self.style:
				frappe.throw(
					_("Garment Order {0} is not an order of Style {1}.").format(
						frappe.bold(self.garment_order), self.style
					)
				)
			if not self.job_map:
				from velocity_ctp.velocity_ctp.doctype.job_map.job_map import get_active_job_maps

				self.job_map = get_active_job_maps([self.garment_order]).get(self.garment_order)
		if self.job_map and self.garment_order:
			on_job = frappe.db.exists(
				"Job Map Order",
				{"parent": self.job_map, "parenttype": "Job Map", "garment_order": self.garment_order},
			)
			if not on_job:
				frappe.throw(
					_("Garment Order {0} is not on Job Map {1}.").format(self.garment_order, self.job_map)
				)

	def validate_items(self) -> None:
		if not self.items:
			frappe.throw(_("Please add the colours, sizes and quantities of the sample."))
		style = frappe.get_doc("Style", self.style)
		colours = {c.colour.lower(): c.colour for c in style.colours}
		sizes = {s.lower(): s for s in style.get_sizes()} if style.size_set else {}
		inseams = {s.lower(): s for s in style.get_inseams()}
		for row in self.items:
			label = _("Row {0}").format(row.idx)
			colour = (row.colour or "").strip()
			if colour.lower() not in colours:
				frappe.throw(_("{0}: {1} is not a colour of Style {2}.").format(label, colour, self.style))
			row.colour = colours[colour.lower()]
			if row.size:
				if row.size.strip().lower() not in sizes:
					frappe.throw(_("{0}: size {1} is not in the style's size set.").format(label, row.size))
				row.size = sizes[row.size.strip().lower()]
			if row.inseam:
				if row.inseam.strip().lower() not in inseams:
					frappe.throw(
						_("{0}: inseam {1} is not an inseam of the style.").format(label, row.inseam)
					)
				row.inseam = inseams[row.inseam.strip().lower()]
			if cint(row.qty) <= 0:
				frappe.throw(_("{0}: Qty must be greater than zero.").format(label))
		self.total_qty = sum(cint(r.qty) for r in self.items)

	def on_submit(self) -> None:
		self.db_set("status", "Requested")

	def before_update_after_submit(self) -> None:
		before = self.get_doc_before_save()
		old = before.status if before else self.status
		if (
			self.status == "Rejected"
			and (self.buyer_comments or "").strip()
			and (old != "Rejected" or not (before.buyer_comments or "").strip())
		):
			# A rejection with comments asks for a re-submit.
			self.status = "Re-submit"
		if self.status in NEEDS_SENT and not self.sent_date:
			frappe.throw(_("Please enter the date the sample was sent."), title=_("Sent Date Needed"))
		if self.sent_date and getdate(self.sent_date) > getdate(nowdate()):
			frappe.throw(_("The sent date cannot be in the future."))
		if self.status == "Re-submit" and not (self.buyer_comments or "").strip():
			frappe.throw(
				_("Please enter the buyer's comments for the re-submit."), title=_("Comments Needed")
			)
		if self.status != old:
			if self.status in ("Approved", "Rejected", "Re-submit"):
				self.decision_date = nowdate()
				self.decided_by = frappe.session.user
			elif old in ("Approved", "Rejected", "Re-submit"):
				self.decision_date = None
				self.decided_by = None
			if old == "Approved":
				self.sync_job_map(approved=False)
			if self.status == "Approved":
				self.sync_job_map(approved=True)

	def before_cancel(self) -> None:
		if self.status == "Approved":
			self.sync_job_map(approved=False)

	def sync_job_map(self, approved: bool) -> None:
		"""Tick (or untick) the Job Map approval for this sample type. Unticking is refused once cutting has
		started; another approved sample of the same type keeps it ticked."""
		field = JOB_MAP_APPROVAL.get(self.sample_type)
		if not field or not self.job_map:
			if field and approved:
				frappe.msgprint(
					_("No Job Map is linked, so no Job Map approval was ticked."),
					indicator="orange",
					alert=True,
				)
			return
		jm = frappe.get_doc("Job Map", self.job_map)
		if approved:
			if not jm.get(field):
				jm.set(field, 1)
				self._save_job_map(jm)
			return
		if not jm.get(field):
			return
		from velocity_ctp.cutting.ledger import submitted_cutting_documents

		documents = submitted_cutting_documents(self.job_map)
		if documents:
			doctype, name = documents[0]
			frappe.throw(
				_(
					"The {0} sample approval on Job Map {1} cannot be undone: cutting has started ({2} {3})."
				).format(_(self.sample_type), frappe.bold(self.job_map), _(doctype), name),
				title=_("Cutting Has Started"),
			)
		other = frappe.db.exists(
			"Sample Program",
			{
				"job_map": self.job_map,
				"sample_type": self.sample_type,
				"status": "Approved",
				"docstatus": 1,
				"name": ("!=", self.name),
			},
		)
		if not other:
			jm.set(field, 0)
			if field == "pp_sample_approved":
				jm.ok_to_cut = 0  # OK to Cut needs the PP approval
			self._save_job_map(jm)

	def _save_job_map(self, jm) -> None:
		# The user's right comes from the Sample Program (write); the Job Map is updated on their behalf.
		jm.flags.ignore_permissions = True
		jm.save()
		jm.add_comment(
			"Info",
			_("{0} sample {1} on Sample Program {2}.").format(
				_(self.sample_type),
				_("approved") if self.status == "Approved" else _("approval undone"),
				self.name,
			),
		)

	def update_sample_cost(self) -> None:
		total = frappe.db.sql(
			"""select ifnull(sum(case when issue_type = 'Issue' then total_amount else -total_amount end), 0)
			from `tabDepartment Issue` where docstatus = 1 and (sample_program = %(s)s
				or against_issue in (select name from `tabDepartment Issue` where sample_program = %(s)s))""",
			{"s": self.name},
		)[0][0]
		self.db_set("sample_cost", flt(total, 2), update_modified=False)


def is_overdue(row) -> bool:
	return row.status in ("Requested", "In Progress", "Re-submit") and getdate(row.required_date) < getdate(
		nowdate()
	)


def update_sample_cost(doc, method=None) -> None:
	"""Department Issue hook (submit / cancel)."""
	name = doc.get("sample_program") or (
		frappe.db.get_value("Department Issue", doc.against_issue, "sample_program")
		if doc.get("against_issue")
		else None
	)
	if name:
		frappe.get_doc("Sample Program", name).update_sample_cost()


@frappe.whitelist(methods=["POST"])
def make_resubmit(sample_program: str) -> str:
	"""Draft of the next sample after a re-submit request (same buyer, style, type and pieces)."""
	doc = frappe.get_doc("Sample Program", sample_program)
	doc.check_permission("write")
	if doc.status != "Re-submit":
		frappe.throw(_("Only a sample the buyer asked to re-submit can be re-submitted."))
	if doc.resubmitted_as and frappe.db.get_value("Sample Program", doc.resubmitted_as, "docstatus") != 2:
		frappe.throw(_("Re-submit {0} already exists.").format(frappe.bold(doc.resubmitted_as)))
	new = frappe.copy_doc(doc)
	new.update(
		{
			"status": "Requested",
			"resubmit_of": doc.name,
			"required_date": max(getdate(doc.required_date), getdate(nowdate())),
			"amended_from": None,
		}
	)
	new.insert()
	doc.db_set("resubmitted_as", new.name)
	return new.name


@frappe.whitelist()
def get_style_options(style: str) -> dict:
	frappe.has_permission("Sample Program", "read", throw=True)
	doc = frappe.get_doc("Style", style)
	return {
		"colours": [c.colour for c in doc.colours],
		"sizes": doc.get_sizes() if doc.size_set else [],
		"inseams": doc.get_inseams(),
		"customer": doc.customer,
	}
