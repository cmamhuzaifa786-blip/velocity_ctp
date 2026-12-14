"""Planned fabric (Material Plan / Cost Sheet allowance) on the rows of existing Cutting Requests."""

import frappe
from frappe.utils.fixtures import sync_fixtures

from velocity_ctp.cutting.requests import backfill_planned


def execute():
	if not frappe.db.has_column("Material Request Item", "planned_qty"):
		sync_fixtures("velocity_ctp")  # patches run before the fixtures are synced
	backfill_planned()
