"""Import Bill masters (input tax account, "Import Charges" item) on companies already set up for Velocity."""

import frappe

from velocity_ctp.setup.install import ensure_import_setup


def execute() -> None:
	for company in frappe.get_all("Company", pluck="name"):
		if not frappe.db.exists("Warehouse", {"warehouse_name": "Finishing WIP", "company": company}):
			continue
		ensure_import_setup(company, [], [])
