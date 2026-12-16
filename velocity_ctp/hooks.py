app_name = "velocity_ctp"
app_title = "Velocity CTP"
app_publisher = "Muhammad Huzaifa"
app_description = "Cut-to-Pack garment manufacturing app for Velocity Textiles"
app_email = "cma.mhuzaifa786@gmail.com"
app_license = "mit"

# Apps
# ------------------

required_apps = ["erpnext"]

# Branding (see velocity_ctp/setup/branding.py): the app icon is the logo on a white tile, so it shows in
# light and dark themes; the favicon is the same tile.
app_logo_url = "/assets/velocity_ctp/images/velocity_logo_tile.png"
website_context = {
	"favicon": "/assets/velocity_ctp/images/velocity_favicon.png",
	"splash_image": "/assets/velocity_ctp/images/velocity_logo.png",
}

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "velocity_ctp",
# 		"logo": "/assets/velocity_ctp/logo.png",
# 		"title": "Velocity CTP",
# 		"route": "/velocity_ctp",
# 		"has_permission": "velocity_ctp.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/velocity_ctp/css/velocity_ctp.css"
# The logo on a white tile in dark mode (bump ?v= when the file changes)
app_include_css = ["/assets/velocity_ctp/css/branding.css?v=1"]
# app_include_js = "/assets/velocity_ctp/js/velocity_ctp.js"

# include js, css files in header of web template
# web_include_css = "/assets/velocity_ctp/css/velocity_ctp.css"
web_include_css = ["/assets/velocity_ctp/css/branding.css?v=1"]
# web_include_js = "/assets/velocity_ctp/js/velocity_ctp.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "velocity_ctp/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
doctype_js = {
	"Material Request": "public/js/material_request.js",
	"Purchase Order": "public/js/purchase_order.js",
	"Purchase Receipt": "public/js/purchase_receipt.js",
	"Delivery Note": "public/js/delivery_note.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "velocity_ctp/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "velocity_ctp.utils.jinja_methods",
# 	"filters": "velocity_ctp.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "velocity_ctp.install.before_install"
after_install = "velocity_ctp.setup.install.after_install"

# The Velocity Workspace Sidebar and Desktop Icon are re-imported from their JSON files when missing or
# outdated (Frappe skips a file when the database copy is newer). See velocity_ctp/setup/navigation.py.
after_migrate = "velocity_ctp.setup.navigation.after_migrate"

# Uninstallation
# ------------

# before_uninstall = "velocity_ctp.uninstall.before_uninstall"
# after_uninstall = "velocity_ctp.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "velocity_ctp.utils.before_app_install"
# after_app_install = "velocity_ctp.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "velocity_ctp.utils.before_app_uninstall"
# after_app_uninstall = "velocity_ctp.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "velocity_ctp.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "velocity_ctp.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["velocity_ctp.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
BUYING = "velocity_ctp.procurement.buying."
GATE_PURCHASE = "velocity_ctp.shipping.gate_purchase."
SHIPPING = "velocity_ctp.shipping."

doc_events = {
	# Approvals: Administrator may approve their own documents (and only they approve them); see approvals.py.
	"*": {
		"validate": "velocity_ctp.approvals.validate_workflow_approval",
		"on_change": "velocity_ctp.approvals.note_workflow_approval",
	},
	"Workflow Action": {
		"before_insert": "velocity_ctp.approvals.workflow_action_before_insert",
	},
	"Item": {
		"validate": "velocity_ctp.cutting.item_hooks.validate_fabric_batch",
	},
	"Sales Order": {
		"on_cancel": "velocity_ctp.velocity_ctp.doctype.garment_order.garment_order.clear_sales_order_link",
		"on_trash": "velocity_ctp.velocity_ctp.doctype.garment_order.garment_order.clear_sales_order_link",
	},
	"Material Request": {
		"validate": [
			BUYING + "material_request_validate",
			"velocity_ctp.cutting.requests.validate_cutting_request",
			"velocity_ctp.cutting.requests.set_planned",
		],
	},
	"Purchase Order": {
		"before_validate": BUYING + "purchase_order_before_validate",
		"validate": BUYING + "purchase_order_validate",
	},
	"Quality Inspection": {
		"validate": BUYING + "quality_inspection_validate",
	},
	"Delivery Note": {
		"validate": SHIPPING + "delivery.delivery_note_validate",
		"on_submit": SHIPPING + "delivery.delivery_note_on_submit",
		"on_cancel": SHIPPING + "delivery.delivery_note_on_cancel",
	},
	"Sales Invoice": {
		"before_validate": SHIPPING + "invoice.sales_invoice_before_validate",
		"validate": SHIPPING + "invoice.sales_invoice_validate",
		"before_submit": SHIPPING + "invoice.sales_invoice_before_submit",
		"on_submit": SHIPPING + "commission.sales_invoice_on_submit",
		"on_cancel": SHIPPING + "commission.sales_invoice_on_cancel",
	},
	"Department Issue": {
		"on_submit": "velocity_ctp.velocity_ctp.doctype.sample_program.sample_program.update_sample_cost",
		"on_cancel": "velocity_ctp.velocity_ctp.doctype.sample_program.sample_program.update_sample_cost",
	},
	"Purchase Invoice": {
		"validate": BUYING + "purchase_invoice_validate",
		"on_cancel": BUYING + "purchase_invoice_on_cancel",
	},
	"Purchase Receipt": {
		"before_validate": BUYING + "purchase_receipt_before_validate",
		"validate": [BUYING + "purchase_receipt_validate", GATE_PURCHASE + "validate_receipt"],
		"before_submit": BUYING + "purchase_receipt_before_submit",
		"on_submit": [BUYING + "purchase_receipt_on_submit", GATE_PURCHASE + "update_gate_on_receipt"],
		"on_cancel": GATE_PURCHASE + "update_gate_on_receipt",
	},
}

# "Update Items" on a Purchase Order: only Velocity PO Approver L1 may change items, rates or quantities.
override_whitelisted_methods = {
	"erpnext.controllers.accounts_controller.update_child_qty_rate": BUYING + "update_child_qty_rate",
	# Workflow buttons: no approval actions on Administrator's documents for other users.
	"frappe.model.workflow.get_transitions": "velocity_ctp.approvals.get_transitions",
}

# Custom fields on core DocTypes (fields only; no custom permissions on core DocTypes).
VELOCITY_CUSTOM_FIELDS = [
	"Sales Order-garment_order",
	"Material Request-material_plan",
	"Material Request-request_category",
	"Material Request-department",
	"Material Request-purpose",
	"Material Request-rejection_reason",
	"Material Request-cutting_order",
	"Material Request-job_map",
	"Material Request-over_request_reason",
	"Material Request Item-planned_qty",
	"Purchase Order-section_velocity",
	"Purchase Order-po_category",
	"Purchase Order-po_type",
	"Purchase Order-shortfall_reason",
	"Purchase Order-column_break_velocity",
	"Purchase Order-supplier_pi_no",
	"Purchase Order-rejection_reason",
	"Purchase Order-section_velocity_approvals",
	"Purchase Order-l1_approved_by",
	"Purchase Order-l1_approved_on",
	"Purchase Order-column_break_velocity_approvals",
	"Purchase Order-l2_approved_by",
	"Purchase Order-l2_approved_on",
	"Purchase Order Item-garment_order",
	"Purchase Order Item-job_map",
	"Purchase Receipt-supplier_challan_no",
	"Purchase Receipt-gate_inward",
	"Purchase Receipt Item-garment_order",
	"Purchase Receipt Item-job_map",
	"Purchase Receipt Item-supplier_lot_no",
	"Purchase Receipt Item-shade",
	"Batch-supplier_lot_no",
	"Batch-shade",
	"Quality Inspection-rejected_qty",
	"Quality Inspection-rejection_reason",
	"Purchase Order Item-production_process",
	"Purchase Order Item-colour",
	"Purchase Order Item-size",
	"Purchase Invoice-contractor_bill_run",
	"Purchase Invoice Item-velocity_source_doctype",
	"Purchase Invoice Item-velocity_source_name",
	"Purchase Invoice Item-garment_order",
	"Purchase Invoice Item-production_process",
	"Delivery Note-garment_order",
	"Delivery Note-packing_lists",
	"Sales Invoice-section_velocity_export",
	"Sales Invoice-invoice_category",
	"Sales Invoice-shipment_type",
	"Sales Invoice-payment_mode",
	"Sales Invoice-lc_contract_no",
	"Sales Invoice-lc_date",
	"Sales Invoice-draft_at",
	"Sales Invoice-column_break_velocity_export",
	"Sales Invoice-form_e_no",
	"Sales Invoice-form_e_date",
	"Sales Invoice-garment_order",
	"Sales Invoice-notify_party",
	"Sales Invoice-section_velocity_shipment",
	"Sales Invoice-port_of_loading",
	"Sales Invoice-destination",
	"Sales Invoice-vessel_flight",
	"Sales Invoice-vessel_date",
	"Sales Invoice-column_break_velocity_shipment",
	"Sales Invoice-bl_awb_no",
	"Sales Invoice-bl_awb_date",
	"Sales Invoice-container_no",
	"Sales Invoice-courier_tracking_no",
	"Sales Invoice-column_break_velocity_weights",
	"Sales Invoice-total_cartons",
	"Sales Invoice-net_weight",
	"Sales Invoice-gross_weight",
	"Sales Invoice-packing_lists",
	"Sales Invoice-commission_journal_entry",
	"Sales Partner-commission_supplier",
]

VELOCITY_WORKFLOWS = [
	"Velocity Material Request Approval",
	"Velocity Purchase Order Approval",
	"Velocity Gate Outward Approval",
	"Velocity Bank Advice Approval",
]
VELOCITY_WORKFLOW_STATES = [
	"Draft",
	"Pending Approval",
	"Pending 1st Approval",
	"Pending 2nd Approval",
	"Pending Cutting Approval",
	"Approved",
	"Rejected",
	"Cancelled",
	"Issued",
]
VELOCITY_WORKFLOW_ACTIONS = ["Submit for Approval", "Approve", "Reject", "Revise", "Submit", "Cancel"]

fixtures = [
	{
		"dt": "Role",
		"filters": [
			[
				"name",
				"in",
				[
					"Velocity Merchandiser",
					"Velocity Cutting",
					"Velocity Production",
					"Velocity Costing",
					"Velocity Costing Approver",
					"Velocity Requisition Approver",
					"Velocity Cutting Approver",
					"Velocity PO Approver L1",
					"Velocity PO Approver L2",
					"Velocity Gate",
					"Velocity Gate Approver",
					"Velocity Accounts Approver",
				],
			]
		],
	},
	{"dt": "Custom Field", "filters": [["name", "in", VELOCITY_CUSTOM_FIELDS]]},
	{"dt": "Workflow State", "filters": [["name", "in", VELOCITY_WORKFLOW_STATES]]},
	{"dt": "Workflow Action Master", "filters": [["name", "in", VELOCITY_WORKFLOW_ACTIONS]]},
	{"dt": "Workflow", "filters": [["name", "in", VELOCITY_WORKFLOWS]]},
	{"dt": "Property Setter", "filters": [["name", "in", ["Purchase Order-main-default_print_format"]]]},
]

# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"velocity_ctp.tasks.all"
# 	],
# 	"daily": [
# 		"velocity_ctp.tasks.daily"
# 	],
# 	"hourly": [
# 		"velocity_ctp.tasks.hourly"
# 	],
# 	"weekly": [
# 		"velocity_ctp.tasks.weekly"
# 	],
# 	"monthly": [
# 		"velocity_ctp.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "velocity_ctp.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "velocity_ctp.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "velocity_ctp.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
override_doctype_dashboards = {
	"Purchase Order": "velocity_ctp.shipping.gate_purchase.purchase_order_dashboard",
}
# override_doctype_dashboards = {
# 	"Task": "velocity_ctp.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["velocity_ctp.utils.before_request"]
# after_request = ["velocity_ctp.utils.after_request"]

# Job Events
# ----------
# before_job = ["velocity_ctp.utils.before_job"]
# after_job = ["velocity_ctp.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"velocity_ctp.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

# Jinja helpers for print formats (Bundle Ticket)
jinja = {
	"methods": [
		"velocity_ctp.setup.branding.velocity_logo_src",
		"velocity_ctp.api.trace.get_order_trace_data",
		"velocity_ctp.cutting.bundles.get_bundle_tickets",
		"velocity_ctp.production.printing.get_challan_lines",
		"velocity_ctp.production.printing.get_packing_summary",
		"velocity_ctp.procurement.printing.get_po_approval",
		"velocity_ctp.shipping.invoice.get_invoice_lines",
		"velocity_ctp.shipping.invoice.amount_in_words",
		"velocity_ctp.velocity_ctp.doctype.contractor_bill_run.contractor_bill_run.get_statement",
	],
}
