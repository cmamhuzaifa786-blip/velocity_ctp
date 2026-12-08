# Copyright (c) 2026, Muhammad Huzaifa and contributors
# For license information, please see license.txt

"""Sample Status: open samples (not yet approved or rejected) by buyer, type and due date; overdue flagged.
"Include closed" also lists approved and rejected samples."""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import date_diff, getdate, nowdate

OPEN = ("Requested", "In Progress", "Sent", "Re-submit")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return columns(), data(filters)


def columns() -> list[dict]:
	return [
		{"fieldname": "customer", "label": _("Buyer"), "fieldtype": "Link", "options": "Customer", "width": 150},
		{"fieldname": "sample_type", "label": _("Type"), "fieldtype": "Data", "width": 90},
		{"fieldname": "required_date", "label": _("Required By"), "fieldtype": "Date", "width": 105},
		{"fieldname": "days", "label": _("Days Left"), "fieldtype": "Int", "width": 85},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		{"fieldname": "name", "label": _("Sample Program"), "fieldtype": "Link", "options": "Sample Program", "width": 140},
		{"fieldname": "style", "label": _("Style"), "fieldtype": "Link", "options": "Style", "width": 130},
		{"fieldname": "garment_order", "label": _("Garment Order"), "fieldtype": "Link", "options": "Garment Order", "width": 120},
		{"fieldname": "total_qty", "label": _("Pcs"), "fieldtype": "Int", "width": 60},
		{"fieldname": "made_by", "label": _("Made By"), "fieldtype": "Data", "width": 140},
		{"fieldname": "sent_date", "label": _("Sent"), "fieldtype": "Date", "width": 95},
		{"fieldname": "awb", "label": _("Courier / AWB"), "fieldtype": "Data", "width": 150},
		{"fieldname": "sample_cost", "label": _("Cost"), "fieldtype": "Currency", "width": 95},
		{"fieldname": "buyer_comments", "label": _("Buyer Comments"), "fieldtype": "Data", "width": 220},
	]  # fmt: skip


def data(filters: frappe._dict) -> list[dict]:
	conditions = {"docstatus": 1}
	if not filters.include_closed:
		conditions["status"] = ("in", OPEN)
	for field in ("customer", "sample_type", "style", "garment_order"):
		if filters.get(field):
			conditions[field] = filters.get(field)
	rows = frappe.get_list(
		"Sample Program",
		filters=conditions,
		fields=["name", "customer", "sample_type", "required_date", "status", "style", "garment_order", "total_qty",
		        "made_by", "contractor", "sent_date", "courier", "awb_no", "sample_cost", "buyer_comments"],
		order_by="customer asc, required_date asc",
		limit_page_length=0,
	)  # fmt: skip
	today = getdate(nowdate())
	result = []
	for r in rows:
		days = date_diff(r.required_date, today) if r.required_date else None
		overdue = r.status in ("Requested", "In Progress", "Re-submit") and days is not None and days < 0
		if filters.overdue_only and not overdue:
			continue
		result.append(
			{
				**r,
				"days": days,
				"overdue": overdue,
				"made_by": r.contractor or _(r.made_by or ""),
				"awb": " / ".join(v for v in (r.courier, r.awb_no) if v),
			}
		)
	return result
