"""Temporary user for the screenshot check (development only; never imported by the app).

Run through bench by tests/screenshots/run.js:
    bench --site <site> execute velocity_ctp.tests.screenshots.user.create
    bench --site <site> execute velocity_ctp.tests.screenshots.user.delete
"""

from __future__ import annotations

import os
import secrets

import frappe
from frappe.utils.password import update_password

EMAIL = "vt.screenshots@example.com"
ROLES = (
	"Velocity Merchandiser",
	"Sales User",
	"Velocity Cutting",
	"Velocity Production",
	"Velocity Costing",
	"Velocity Costing Approver",
	"Stock User",
	"Purchase User",
	"Quality Manager",
	"Accounts User",
	"Velocity Gate",
)


def create() -> dict:
	"""Create (or recreate) the screenshot user and return login details and sample records."""
	frappe.set_user("Administrator")
	delete()
	frappe.get_doc(
		{
			"doctype": "User",
			"email": EMAIL,
			"first_name": "Screenshot",
			"last_name": "Check",
			"send_welcome_email": 0,
			"roles": [{"role": role} for role in ROLES],
		}
	).insert(ignore_permissions=True)
	password = f"Vt-{secrets.token_urlsafe(18)}-9a"
	update_password(EMAIL, password)
	frappe.db.commit()
	info = {
		"email": EMAIL,
		"password": password,
		"garment_order": _latest("Garment Order", {"docstatus": 1}) or _latest("Garment Order", {}),
		"draft_garment_order": _latest("Garment Order", {"docstatus": 0}),
		# Order Trace: a finished order shows the whole flow
		"trace_order": _latest("Garment Order", {"docstatus": 1, "status": "Completed"})
		or _latest("Garment Order", {"docstatus": 1}),
		"job_map": _latest("Job Map", {}),
		"fabric_issue": _latest("Fabric Issue", {"docstatus": 1, "issue_type": "Issue"}),
		"cutting_marker": _latest("Cutting Marker", {"docstatus": 1}),
		"cut_receive": _latest("Cut Receive", {"docstatus": 1, "bundle_count": (">", 0)}),
		"bundle": _latest("Bundle", {}),
		"process_issue": _latest("Process Issue", {"docstatus": 1, "party": ("is", "set")})
		or _latest("Process Issue", {"docstatus": 1}),
		"process_receive": _latest("Process Receive", {"docstatus": 1, "total_repair": (">", 0)})
		or _latest("Process Receive", {"docstatus": 1}),
		"packing_list": _latest("Packing List", {"docstatus": 1}),
		"cost_sheet": _latest("Cost Sheet", {"status": "Approved", "revision_no": (">", 0)})
		or _latest("Cost Sheet", {"status": "Approved"}),
		"material_plan": _latest("Material Plan", {"docstatus": 1}),
		# Procurement (Phase 6)
		"material_request": _latest("Material Request", {"docstatus": 1, "request_category": ("is", "set")}),
		"purchase_order": _latest("Purchase Order", {"docstatus": 1, "l2_approved_by": ("is", "set")})
		or _latest("Purchase Order", {"docstatus": 1, "po_category": ("is", "set")}),
		"pending_purchase_order": _latest(
			"Purchase Order", {"docstatus": 0, "workflow_state": ("like", "Pending%")}
		),
		"purchase_receipt": _latest_receipt_with_lots(),
		"quality_inspection": _latest("Quality Inspection", {"docstatus": 1, "status": "Rejected"})
		or _latest("Quality Inspection", {"docstatus": 1}),
		"purchase_invoice": _latest("Purchase Invoice", {"docstatus": 1}),
		"accessory_allocation": _latest("Accessory Allocation", {"docstatus": 1}),
		"accessory_issue": _latest("Accessory Issue", {"docstatus": 1, "issue_type": "Issue"}),
		"department_issue": _latest("Department Issue", {"docstatus": 1, "issue_type": "Issue"}),
		# Services and costing (Phase 7)
		"contractor_bill_run": _latest("Contractor Bill Run", {"docstatus": 1}),
		"service_order": _latest("Purchase Order", {"docstatus": 1, "po_category": "Service"}),
		# Shipment and gate (Phase 8)
		"delivery_note": _latest("Delivery Note", {"docstatus": 1, "garment_order": ("is", "set")}),
		"sales_invoice": _latest("Sales Invoice", {"docstatus": 1, "invoice_category": "Export"}),
		"sales_order": _latest("Sales Order", {"docstatus": 1}),
		"gate_outward": _latest("Gate Outward", {"docstatus": 1, "open_returnable_qty": (">", 0)})
		or _latest("Gate Outward", {"docstatus": 1}),
		"gate_inward": _latest("Gate Inward", {"docstatus": 1}),
		"purchase_gate_inward": _latest("Gate Inward", {"docstatus": 1, "gate_pass_type": "Purchase"}),
		# Client workflow
		"sample_program": _latest("Sample Program", {"docstatus": 1}),
		"cutting_order": _latest("Cutting Order", {"docstatus": 1}),
		"cutting_request": _latest("Material Request", {"cutting_order": ("is", "set")}),
		"packing_issue": _latest("Process Issue", {"docstatus": 1, "production_process": "Packing"}),
		"import_bill": _latest("Import Bill", {"docstatus": 1}),
		"bank_advice": _latest("Bank Advice", {}),
	}
	if os.environ.get("E2E"):
		info.update(_e2e_records())
	return info


def _e2e_records() -> dict:
	"""E2E=1: the documents of the end-to-end test order (velocity_ctp.demo.e2e) instead of the latest ones."""
	from velocity_ctp.demo.e2e import get

	def d(key: str) -> dict:
		return (get(key) or {}).get("docs") or {}

	pos = d("purchase_orders").get("purchase_orders") or {}
	fabric_po = next((n for n, v in pos.items() if v["category"] == "Fabric"), None)
	cut_receive = d("cutting").get("cut_receive")
	values = {
		"garment_order": d("garment_order").get("garment_order"),
		"trace_order": d("garment_order").get("garment_order"),
		"cost_sheet": d("cost_sheet").get("cost_sheet"),
		"sales_order": d("sales_order").get("sales_order"),
		"job_map": d("job_map").get("job_map"),
		"material_plan": d("material_plan").get("material_plan"),
		"material_request": (d("material_plan").get("material_requests") or [None])[0],
		"purchase_order": fabric_po,
		"purchase_gate_inward": d("receive_fabric").get("gate_inward"),
		"gate_inward": d("shortfall_po").get("gate_inward"),
		"purchase_receipt": d("receive_fabric").get("purchase_receipt"),
		"quality_inspection": (d("shortfall_po").get("inspections") or [None])[0],
		"purchase_invoice": (d("purchase_invoices") or {}).get(d("receive_fabric").get("purchase_receipt")),
		"service_order": d("service_orders").get("Stitching"),
		"accessory_allocation": d("accessory_allocation").get("accessory_allocation"),
		"accessory_issue": (d("accessory_issues").get("accessory_issues") or [None])[0],
		"fabric_issue": (d("cutting").get("fabric_issues") or [None])[0],
		"cutting_marker": (d("cutting").get("markers") or [None])[0],
		"cut_receive": cut_receive,
		"bundle": _latest("Bundle", {"cut_receive": cut_receive}) if cut_receive else None,
		"process_issue": d("stitching").get("issue"),
		"process_receive": d("stitching").get("receive"),
		"packing_list": d("packing").get("packing_list"),
		"delivery_note": d("shipment").get("delivery_note"),
		"gate_outward": d("shipment").get("gate_outward"),
		"sales_invoice": d("shipment").get("sales_invoice"),
		"contractor_bill_run": (d("contractor_bills").get("Stitching") or {}).get("bill_run"),
		"sample_program": d("sample_program").get("sample_program"),
		"cutting_order": d("cutting").get("cutting_order"),
		"cutting_request": d("cutting").get("cutting_request"),
		"packing_issue": d("packing").get("packing_issue"),
		"import_bill": d("import_bill").get("import_bill"),
	}
	not_in_flow = {"draft_garment_order": None, "pending_purchase_order": None, "department_issue": None}
	return {**not_in_flow, **{k: v for k, v in values.items() if v}}


def delete() -> dict:
	"""Remove the screenshot user and its sessions. Safe to run when the user does not exist."""
	frappe.set_user("Administrator")
	existed = bool(frappe.db.exists("User", EMAIL))
	if existed:
		frappe.db.delete("Sessions", {"user": EMAIL})
		frappe.delete_doc("User", EMAIL, ignore_permissions=True, force=True)
	frappe.db.commit()
	return {"deleted": existed}


def _latest(doctype: str, filters: dict) -> str | None:
	names = frappe.get_all(doctype, filters=filters, pluck="name", order_by="creation desc", limit=1)
	return names[0] if names else None


def _latest_receipt_with_lots() -> str | None:
	"""The latest submitted Purchase Receipt with a fabric lot on a row (else the latest one)."""
	names = frappe.get_all(
		"Purchase Receipt Item",
		filters={"parenttype": "Purchase Receipt", "supplier_lot_no": ("is", "set"), "docstatus": 1},
		pluck="parent",
		order_by="creation desc",
		limit=1,
	)
	return names[0] if names else _latest("Purchase Receipt", {"docstatus": 1})
