"""Idempotent setup of Velocity CTP master data.

Run on an existing site with:
    bench --site <site> execute velocity_ctp.setup.install.setup_masters

Rule: setup only creates missing records and sets defaults on the records it creates in the
same run. It never changes values on records that already exist (processes, warehouses,
accounts, settings, ...), so changes made by users are kept. Where an existing value matters
(for example batch tracking in Stock Settings), setup prints a warning instead of changing it.
Test: bench --site <site> execute velocity_ctp.tests.test_setup_masters.run
"""

from __future__ import annotations

from itertools import pairwise

import frappe
from frappe import _

MERCHANDISER_ROLE = "Velocity Merchandiser"
CUTTING_ROLE = "Velocity Cutting"
PRODUCTION_ROLE = "Velocity Production"
COSTING_ROLE = "Velocity Costing"
COSTING_APPROVER_ROLE = "Velocity Costing Approver"
REQUISITION_APPROVER_ROLE = "Velocity Requisition Approver"
PO_APPROVER_L1_ROLE = "Velocity PO Approver L1"
PO_APPROVER_L2_ROLE = "Velocity PO Approver L2"
GATE_ROLE = "Velocity Gate"
GATE_APPROVER_ROLE = "Velocity Gate Approver"
VELOCITY_ROLES = (
	MERCHANDISER_ROLE,
	CUTTING_ROLE,
	PRODUCTION_ROLE,
	COSTING_ROLE,
	COSTING_APPROVER_ROLE,
	REQUISITION_APPROVER_ROLE,
	PO_APPROVER_L1_ROLE,
	PO_APPROVER_L2_ROLE,
	GATE_ROLE,
	GATE_APPROVER_ROLE,
)

CONSUMPTION_ACCOUNT_NAME = "Production Consumables"
CONTRACTOR_ACCRUAL_ACCOUNT_NAME = "Contractor Charges Accrued"
OVERHEADS_ABSORBED_ACCOUNT_NAME = "Production Overheads Absorbed"

# Service items (non-stock, Services group) used on Service Purchase Orders and contractor invoices.
SERVICE_ITEMS = (
	"Cutting Charges",
	"Stitching Charges (CMT)",
	"Washing Charges",
	"Finishing Charges",
	"Hangtag Cord Attachment",
	"Embroidery Charges",
	"Print Charges",
)

# (head, section, calculation) in sequence order
COST_HEADS = (
	("Fabric Cost", "Material", "Computed"),
	("Accessory Cost", "Material", "Computed"),
	("Pocketing Cost", "Material", "Amount per Piece"),
	("Dyeing Cost", "Processing", "Amount per Piece"),
	("Washing Cost", "Processing", "Amount per Piece"),
	("Accessory Import Cost", "Material", "Amount per Piece"),
	("Embroidery", "Processing", "Amount per Piece"),
	("Print", "Processing", "Amount per Piece"),
	("Laser", "Processing", "Amount per Piece"),
	("Piping", "Processing", "Amount per Piece"),
	("Embellishment", "Processing", "Amount per Piece"),
	("Manufacturing Cost", "Processing", "Amount per Piece"),
	("Courier Charges", "Overheads", "Amount per Piece"),
	("Testing / Inspection Cost", "Overheads", "Amount per Piece"),
	("Clearing / Handling Charges", "Overheads", "Amount per Piece"),
	("Transport / Forwarding Charges", "Overheads", "Amount per Piece"),
	("Sample Cost", "Overheads", "Percent of Quoted FOB"),
	("Bank Charges", "Commercial", "Percent of Quoted FOB"),
	("Financial Cost", "Commercial", "Percent of Quoted FOB"),
	("Insurance Charges", "Commercial", "Percent of Quoted FOB"),
	("Commission", "Commercial", "Percent of Quoted FOB"),
	("Service Charges / Fashion Support", "Commercial", "Percent of Quoted FOB"),
	("Freight Charges", "Freight", "Amount per Piece"),
)

ITEM_ATTRIBUTES = ("Size", "Colour", "Inseam")

ITEM_GROUPS = ("Fabric", "Accessories & Trims", "Non-Product", "Finished Goods", "Services")

# (name, must_be_whole_number)
UOMS = (("Meter", 0), ("Pcs", 1), ("Cone", 1), ("Kg", 0), ("Set", 1))
METER_ALIASES = ("Meter", "Metre")

WAREHOUSES = (
	"Fabric Store",
	"Trim Store",
	"Chemical Store",
	"Cutting WIP",
	"Stitching WIP",
	"Washing WIP",
	"Finishing WIP",
	"Packing WIP",
	"Finished Goods Store",
	"Rejection Store",
)

# Process WIP warehouses carry their stock on the "Work In Progress" account; stores stay on
# the company's default inventory account (Stock In Hand).
WIP_ACCOUNT_NAME = "Work In Progress"
WIP_WAREHOUSES = ("Cutting WIP", "Stitching WIP", "Washing WIP", "Finishing WIP", "Packing WIP")

# (process_name, sequence, wip warehouse, requires_barcode, allow_rejection, allow_colour_change)
PROCESSES = (
	("Cutting", 1, "Cutting WIP", 0, 0, 0),
	("Stitching", 2, "Stitching WIP", 1, 1, 0),
	("Washing", 3, "Washing WIP", 1, 1, 1),
	("Finishing", 4, "Finishing WIP", 1, 1, 0),
	("Packing", 5, "Packing WIP", 1, 0, 0),
)

WASH_TYPES = ("Rinse Wash", "Enzyme Wash", "Stone Wash", "Softener Wash")

PRODUCT_CATEGORIES = ("5 Pocket Pant", "Cargo Pant", "Chino Pant", "Short", "Skirt", "Jacket")


def after_install() -> None:
	"""Hook for new sites. Skips quietly when the setup wizard has not created a company yet."""
	from velocity_ctp.setup.navigation import ensure_navigation

	ensure_navigation()  # the grouped Velocity sidebar and desktop icon, whatever the company state
	if not get_default_company(throw=False):
		print(
			"Velocity CTP: no default company yet. Run velocity_ctp.setup.install.setup_masters after the setup wizard."
		)
		ensure_role()
		return
	setup_masters()


def setup_masters(commit: bool = True) -> list[str]:
	"""Create missing masters. Returns the list of created records (also printed).

	`commit=False` leaves the transaction open (used by the test, which rolls back).
	"""
	company = get_default_company()
	log: list[str] = []
	warnings: list[str] = []

	ensure_role(log)
	ensure_item_attributes(log, warnings)
	release_default_sizes_if_unused(log)
	check_batch_tracking(warnings)
	ensure_velocity_settings(log)
	ensure_item_groups(log)
	ensure_uoms(log)
	wip_account = ensure_wip_account(company, log, warnings)
	warehouses = ensure_warehouses(company, wip_account, log)
	ensure_processes(warehouses, log)
	ensure_simple_records("Wash Type", "wash_type", WASH_TYPES, {"washing_category": "Denim"}, log)
	ensure_simple_records("Product Category", "category_name", PRODUCT_CATEGORIES, {}, log)
	ensure_sales_order_field(log)
	ensure_cost_heads(log)
	ensure_material_request_field(log)
	ensure_consumption_account(company, log, warnings)
	accrual = ensure_account(
		company, CONTRACTOR_ACCRUAL_ACCOUNT_NAME, "Current Liabilities", "Liability", log, warnings
	)
	ensure_account(company, OVERHEADS_ABSORBED_ACCOUNT_NAME, "Direct Expenses", "Expense", log, warnings)
	ensure_service_items(company, accrual, log)
	ensure_stock_entry_types(log)
	ensure_account(company, "Commission on Sales", "Indirect Expenses", "Expense", log, warnings)
	ensure_import_setup(company, log, warnings)

	if commit:
		frappe.db.commit()

	print(f"Velocity CTP setup complete for company: {company}")
	print(
		"\n".join(f"  created: {line}" for line in log)
		if log
		else "  Nothing to create; all masters already exist."
	)
	for warning in warnings:
		print(f"  warning: {warning}")
	return log


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def get_default_company(throw: bool = True) -> str | None:
	company = frappe.defaults.get_global_default("company") or frappe.db.get_single_value(
		"Global Defaults", "default_company"
	)
	if company and frappe.db.exists("Company", company):
		return company
	if throw:
		frappe.throw(
			_(
				"No default company is set. Please complete the setup wizard or set a Default Company in Global Defaults, then run the setup again."
			)
		)
	return None


def ensure_role(log: list[str] | None = None) -> None:
	for role in VELOCITY_ROLES:
		if frappe.db.exists("Role", role):
			continue
		frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
			ignore_permissions=True
		)
		if log is not None:
			log.append(f"Role {role}")


def ensure_item_attributes(log: list[str], warnings: list[str]) -> None:
	for name in ITEM_ATTRIBUTES:
		if frappe.db.exists("Item Attribute", name):
			if frappe.db.get_value("Item Attribute", name, "numeric_values"):
				warnings.append(
					f"Item Attribute {name} uses numeric values; Velocity CTP expects text values."
				)
			continue
		frappe.get_doc({"doctype": "Item Attribute", "attribute_name": name, "numeric_values": 0}).insert(
			ignore_permissions=True
		)
		log.append(f"Item Attribute {name}")


def release_default_sizes_if_unused(log: list[str]) -> None:
	"""ERPNext's default Size values (Small = S, ...) take the abbreviations the Velocity sizes need; remove
	them while no item uses them (they are never used once a site has Velocity sizes in production)."""
	from velocity_ctp.item_attributes import release_default_sizes

	removed = release_default_sizes()
	if removed:
		log.append(f"Item Attribute Size: removed unused ERPNext default values {', '.join(removed)}")


def ensure_item_groups(log: list[str]) -> None:
	root = "All Item Groups"
	if not frappe.db.exists("Item Group", root):
		root = frappe.db.get_value(
			"Item Group", {"is_group": 1, "parent_item_group": ("in", ("", None))}, "name"
		)
	for name in ITEM_GROUPS:
		if frappe.db.exists("Item Group", name):
			continue
		frappe.get_doc(
			{"doctype": "Item Group", "item_group_name": name, "parent_item_group": root, "is_group": 0}
		).insert(ignore_permissions=True)
		log.append(f"Item Group {name}")


def ensure_uoms(log: list[str]) -> None:
	for name, whole in UOMS:
		if name == "Meter" and any(frappe.db.exists("UOM", alias) for alias in METER_ALIASES):
			continue
		if frappe.db.exists("UOM", name):
			continue
		frappe.get_doc({"doctype": "UOM", "uom_name": name, "must_be_whole_number": whole}).insert(
			ignore_permissions=True
		)
		log.append(f"UOM {name}")


def ensure_warehouses(company: str, wip_account: str | None, log: list[str]) -> dict[str, str]:
	"""Create the production warehouses and return {warehouse_name: warehouse docname}.

	New process WIP warehouses get the Work In Progress account; existing warehouses keep
	whatever account they have.
	"""
	parent = frappe.db.get_value("Warehouse", {"company": company, "is_group": 1}, "name", order_by="lft asc")
	result: dict[str, str] = {}
	for name in WAREHOUSES:
		existing = frappe.db.get_value("Warehouse", {"warehouse_name": name, "company": company}, "name")
		if existing:
			result[name] = existing
			continue
		values = {
			"doctype": "Warehouse",
			"warehouse_name": name,
			"company": company,
			"parent_warehouse": parent,
			"is_group": 0,
		}
		if name in WIP_WAREHOUSES and wip_account:
			values["account"] = wip_account
		doc = frappe.get_doc(values).insert(ignore_permissions=True)
		result[name] = doc.name
		log.append(f"Warehouse {doc.name}" + (f" (account {wip_account})" if values.get("account") else ""))
	return result


def ensure_processes(warehouses: dict[str, str], log: list[str]) -> None:
	"""Create missing processes with their defaults (Washing allows a colour change).

	The next process is chained only on processes created in this run; existing processes keep
	their own settings.
	"""
	created: list[str] = []
	for process_name, sequence, warehouse, barcode, rejection, colour_change in PROCESSES:
		if frappe.db.exists("Process", process_name):
			continue
		frappe.get_doc(
			{
				"doctype": "Process",
				"process_name": process_name,
				"sequence": sequence,
				"process_type": "In-house",
				"wip_warehouse": warehouses[warehouse],
				"requires_barcode": barcode,
				"allow_rejection": rejection,
				"allow_colour_change": colour_change,
				"is_active": 1,
			}
		).insert(ignore_permissions=True)
		created.append(process_name)
		log.append(f"Process {process_name}")

	for current, following in pairwise(PROCESSES):
		name, next_name = current[0], following[0]
		if name in created and frappe.db.exists("Process", next_name):
			doc = frappe.get_doc("Process", name)
			doc.next_process = next_name
			doc.save(ignore_permissions=True)
			log.append(f"Process {name} -> next process {next_name}")


def ensure_simple_records(
	doctype: str, fieldname: str, names: tuple[str, ...], extra: dict, log: list[str]
) -> None:
	for name in names:
		if frappe.db.exists(doctype, name):
			continue
		frappe.get_doc({"doctype": doctype, fieldname: name, "is_active": 1, **extra}).insert(
			ignore_permissions=True
		)
		log.append(f"{doctype} {name}")


def ensure_sales_order_field(log: list[str]) -> None:
	if frappe.db.exists("Custom Field", "Sales Order-garment_order"):
		return
	from frappe.custom.doctype.custom_field.custom_field import create_custom_field

	create_custom_field(
		"Sales Order",
		{
			"fieldname": "garment_order",
			"label": "Garment Order",
			"fieldtype": "Link",
			"options": "Garment Order",
			"insert_after": "po_date",
			"read_only": 1,
			"no_copy": 1,
			"in_standard_filter": 1,
			"allow_on_submit": 0,
		},
	)
	log.append("Custom Field Sales Order-garment_order")


def check_batch_tracking(warnings: list[str]) -> None:
	"""Fabric is tracked by batch (lot / shade). Stock Settings is an existing record: warn, never change it."""
	if not frappe.db.get_single_value("Stock Settings", "enable_serial_and_batch_no_for_item"):
		warnings.append(
			"Batch tracking is off. Fabric items need batches: tick 'Activate Serial / Batch No for Item' "
			"in Stock Settings."
		)


def ensure_velocity_settings(log: list[str]) -> None:
	from velocity_ctp.cutting.settings import ensure_saved

	stored = ensure_saved()
	if stored:
		log.append(f"Velocity Settings defaults: {', '.join(stored)}")


def ensure_wip_account(company: str, log: list[str], warnings: list[str]) -> str | None:
	"""Create the "Work In Progress" stock account under Current Assets if it is missing.

	Returns the account to use for newly created WIP warehouses (None if it is not a Stock account).
	"""
	account = frappe.db.get_value(
		"Account", {"company": company, "account_name": WIP_ACCOUNT_NAME, "is_group": 0}, "name"
	)
	if not account:
		parent = frappe.db.get_value(
			"Account", {"company": company, "account_name": "Current Assets", "is_group": 1}, "name"
		)
		if not parent:
			frappe.throw(
				_("Account group {0} was not found for company {1}.").format(
					frappe.bold("Current Assets"), company
				)
			)
		doc = frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": WIP_ACCOUNT_NAME,
				"parent_account": parent,
				"company": company,
				"is_group": 0,
				"account_type": "Stock",
			}
		)
		doc.flags.ignore_permissions = True
		doc.insert()
		account = doc.name
		log.append(f"Account {account}")
	elif frappe.db.get_value("Account", account, "account_type") != "Stock":
		warnings.append(
			f"Account {account} exists but its Account Type is not Stock; it is not used for new WIP warehouses."
		)
		return None
	return account


def ensure_cost_heads(log: list[str]) -> None:
	for sequence, (name, section, calculation) in enumerate(COST_HEADS, start=1):
		if frappe.db.exists("Cost Head", name):
			continue
		frappe.get_doc(
			{
				"doctype": "Cost Head",
				"head_name": name,
				"section": section,
				"calculation": calculation,
				"sequence": sequence * 10,
				"default_value": 0,
				"is_active": 1,
			}
		).insert(ignore_permissions=True)
		log.append(f"Cost Head {name}")


def ensure_material_request_field(log: list[str]) -> None:
	if frappe.db.exists("Custom Field", "Material Request-material_plan"):
		return
	from frappe.custom.doctype.custom_field.custom_field import create_custom_field

	create_custom_field(
		"Material Request",
		{
			"fieldname": "material_plan",
			"label": "Material Plan",
			"fieldtype": "Link",
			"options": "Material Plan",
			"insert_after": "material_request_type",
			"read_only": 1,
			"no_copy": 1,
			"in_standard_filter": 1,
		},
	)
	log.append("Custom Field Material Request-material_plan")


def ensure_consumption_account(company: str, log: list[str], warnings: list[str]) -> None:
	"""Create "Production Consumables" under Direct Expenses if missing, and use it in Velocity Settings
	only when no Department Consumption Account is set yet."""
	account = frappe.db.get_value(
		"Account", {"company": company, "account_name": CONSUMPTION_ACCOUNT_NAME, "is_group": 0}, "name"
	)
	if not account:
		parent = frappe.db.get_value(
			"Account", {"company": company, "account_name": "Direct Expenses", "is_group": 1}, "name"
		)
		if not parent:
			warnings.append(
				f"Account group Direct Expenses was not found for {company}; "
				f"create the {CONSUMPTION_ACCOUNT_NAME} account and set it in Velocity Settings."
			)
			return
		doc = frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": CONSUMPTION_ACCOUNT_NAME,
				"parent_account": parent,
				"company": company,
				"is_group": 0,
				"root_type": "Expense",
				"report_type": "Profit and Loss",
			}
		)
		doc.flags.ignore_permissions = True
		doc.insert()
		account = doc.name
		log.append(f"Account {account}")
	if not frappe.db.get_single_value("Velocity Settings", "department_consumption_account"):
		frappe.db.set_single_value("Velocity Settings", "department_consumption_account", account)
		frappe.clear_document_cache("Velocity Settings", "Velocity Settings")
		log.append(f"Velocity Settings Department Consumption Account: {account}")


def ensure_account(
	company: str, name: str, parent_name: str, root_type: str, log: list[str], warnings: list[str]
) -> str | None:
	"""Create a ledger account under the given group if it is missing. Returns its name."""
	account = frappe.db.get_value(
		"Account", {"company": company, "account_name": name, "is_group": 0}, "name"
	)
	if account:
		return account
	parent = frappe.db.get_value(
		"Account", {"company": company, "account_name": parent_name, "is_group": 1}, "name"
	)
	if not parent:
		warnings.append(
			f"Account group {parent_name} was not found for {company}; create the {name} account."
		)
		return None
	doc = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": name,
			"parent_account": parent,
			"company": company,
			"is_group": 0,
			"root_type": root_type,
			"report_type": "Balance Sheet"
			if root_type in ("Asset", "Liability", "Equity")
			else "Profit and Loss",
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	log.append(f"Account {doc.name}")
	return doc.name


def ensure_service_items(company: str, accrual_account: str | None, log: list[str]) -> None:
	"""Non-stock service items in the Services group; new items default to the contractor accrual account."""
	group = "Services" if frappe.db.exists("Item Group", "Services") else None
	uom = "Nos" if frappe.db.exists("UOM", "Nos") else "Pcs"
	for name in SERVICE_ITEMS:
		if frappe.db.exists("Item", name):
			continue
		values = {
			"doctype": "Item",
			"item_code": name,
			"item_name": name,
			"item_group": group,
			"stock_uom": uom,
			"is_stock_item": 0,
			"include_item_in_manufacturing": 0,
			"is_purchase_item": 1,
			"is_sales_item": 0,
		}
		if accrual_account:
			values["item_defaults"] = [{"company": company, "expense_account": accrual_account}]
		frappe.get_doc(values).insert(ignore_permissions=True)
		log.append(f"Item {name}")


IMPORT_INPUT_TAX_ACCOUNT_NAME = "Input Sales Tax - Imports"
IMPORT_SERVICE_ITEM = "Import Charges"


def ensure_import_setup(company: str, log: list[str], warnings: list[str]) -> None:
	"""Import Bill masters: the input tax account (under Tax Assets, else Current Assets) and the
	non-stock "Import Charges" item used on the service providers' Purchase Invoices."""
	parent = (
		"Tax Assets"
		if frappe.db.exists("Account", {"company": company, "account_name": "Tax Assets", "is_group": 1})
		else "Current Assets"
	)
	account = ensure_account(company, IMPORT_INPUT_TAX_ACCOUNT_NAME, parent, "Asset", log, warnings)
	if account and not frappe.db.get_single_value("Velocity Settings", "import_input_tax_account"):
		frappe.db.set_single_value("Velocity Settings", "import_input_tax_account", account)
		frappe.clear_document_cache("Velocity Settings", "Velocity Settings")
		log.append(f"Velocity Settings Input Tax Account (Imports): {account}")
	if not frappe.db.exists("Item", IMPORT_SERVICE_ITEM):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": IMPORT_SERVICE_ITEM,
				"item_name": IMPORT_SERVICE_ITEM,
				"item_group": "Services" if frappe.db.exists("Item Group", "Services") else None,
				"stock_uom": "Nos" if frappe.db.exists("UOM", "Nos") else "Pcs",
				"is_stock_item": 0,
				"include_item_in_manufacturing": 0,
				"is_purchase_item": 1,
				"is_sales_item": 0,
			}
		).insert(ignore_permissions=True)
		log.append(f"Item {IMPORT_SERVICE_ITEM}")


# (name, purpose): custom Stock Entry Types used by the app
STOCK_ENTRY_TYPES = (("Velocity Absorption", "Repack"),)


def ensure_stock_entry_types(log: list[str]) -> None:
	"""Custom Stock Entry Types (for example "Velocity Absorption", purpose Repack, for the value-only
	absorption entries) if missing."""
	for name, purpose in STOCK_ENTRY_TYPES:
		if frappe.db.exists("Stock Entry Type", name):
			continue
		frappe.get_doc(
			{"doctype": "Stock Entry Type", "name": name, "__newname": name, "purpose": purpose}
		).insert(ignore_permissions=True)
		log.append(f"Stock Entry Type {name}")
