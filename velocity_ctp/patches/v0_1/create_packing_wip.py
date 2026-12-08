"""Packing WIP warehouse for "Packing as Process" (bundles issued to Packing work there until packed).

Only creates the missing warehouse on companies already set up for Velocity; nothing existing changes.
"""

import frappe

from velocity_ctp.setup.install import ensure_warehouses, ensure_wip_account


def execute() -> None:
	for company in frappe.get_all("Company", pluck="name"):
		if not frappe.db.exists("Warehouse", {"warehouse_name": "Finishing WIP", "company": company}):
			continue
		log, warnings = [], []
		ensure_warehouses(company, ensure_wip_account(company, log, warnings), log)
