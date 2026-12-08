"""Cutting Request: a standard Material Request (Material Transfer, Fabric Store -> Cutting WIP) with the
custom fields cutting_order and job_map. It is made from a Cutting Order ("Create > Cutting Request") and
approved through the Material Request workflow by a Velocity Cutting Approver (not the person who made it).
The Fabric Issue is made against the approved request; ERPNext keeps its transferred quantity and %.
"""

from __future__ import annotations

import frappe
from frappe import _


def validate_cutting_request(doc, method=None) -> None:
	"""Material Request validate hook."""
	if not doc.get("cutting_order"):
		return
	if doc.material_request_type != "Material Transfer":
		frappe.throw(_("A Cutting Request is a Material Transfer request."))
	co = frappe.db.get_value(
		"Cutting Order", doc.cutting_order, ["docstatus", "status", "job_map"], as_dict=True
	)
	if not co or co.docstatus != 1:
		frappe.throw(_("Cutting Order {0} must be submitted.").format(frappe.bold(doc.cutting_order)))
	if doc.docstatus == 0 and co.status not in ("Open", "Partly Cut"):
		frappe.throw(
			_("Cutting Order {0} is {1}; fabric can only be requested for an open one.").format(
				frappe.bold(doc.cutting_order), _(co.status)
			)
		)
	doc.job_map = co.job_map
