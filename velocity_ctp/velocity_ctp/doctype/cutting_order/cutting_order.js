// Copyright (c) 2026, Muhammad Huzaifa and contributors
// For license information, please see license.txt

const CO_METHOD = "velocity_ctp.velocity_ctp.doctype.cutting_order.cutting_order.";

frappe.ui.form.on("Cutting Order", {
	setup(frm) {
		frm.set_query("job_map", () => ({ filters: { status: "Ready to Cut", job_closed: 0 } }));
		frm.set_query("cutting_party", () => ({ filters: { disabled: 0 } }));
		frm.set_query("service_order", () => ({
			filters: { supplier: frm.doc.cutting_party || "", docstatus: 1, po_category: "Service" },
		}));
		frm.set_query("garment_order", "items", () => ({
			query: "velocity_ctp.velocity_ctp.doctype.cutting_order.cutting_order.job_map_orders",
			filters: { job_map: frm.doc.job_map || "" },
		}));
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Get Lines"), () => get_lines(frm));
		}
		if (frm.doc.docstatus === 1 && ["Open", "Partly Cut"].includes(frm.doc.status)) {
			frm.add_custom_button(
				__("Cutting Request"),
				() =>
					frappe
						.call({ method: CO_METHOD + "make_cutting_request", args: { cutting_order: frm.doc.name }, freeze: true })
						.then((r) => frappe.set_route("Form", "Material Request", r.message)),
				__("Create")
			);
			frm.add_custom_button(
				__("Cutting Marker"),
				() =>
					frappe.new_doc("Cutting Marker", {
						job_map: frm.doc.job_map,
						cutting_order: frm.doc.name,
						cutting_party: frm.doc.cutting_party,
						garment_order: (frm.doc.items || [])[0] && frm.doc.items[0].garment_order,
					}),
				__("Create")
			);
			frm.add_custom_button(
				__("Cut Receive"),
				() =>
					frappe.new_doc("Cut Receive", {
						job_map: frm.doc.job_map,
						cutting_order: frm.doc.name,
						cutting_party: frm.doc.cutting_party,
						service_order: frm.doc.service_order,
					}),
				__("Create")
			);
			frm.add_custom_button(__("Close"), () =>
				frappe.confirm(__("Close this Cutting Order? Pieces not cut are released for other Cutting Orders."), () =>
					frappe.call({ method: CO_METHOD + "close_cutting_order", args: { cutting_order: frm.doc.name } }).then(() => frm.reload_doc())
				)
			);
		}
	},

	job_map(frm) {
		if (frm.doc.job_map && !(frm.doc.items || []).length) get_lines(frm);
	},

	cutting_type(frm) {
		if (frm.doc.cutting_type !== "Contractor") frm.set_value({ cutting_party: null, service_order: null });
	},
});

frappe.ui.form.on("Cutting Order Item", {
	qty: (frm) => calculate(frm),
	items_remove: (frm) => calculate(frm),
});

function calculate(frm) {
	frm.set_value("total_qty", (frm.doc.items || []).reduce((t, r) => t + cint(r.qty), 0));
}

function get_lines(frm) {
	if (!frm.doc.job_map) {
		frappe.msgprint(__("Select the Job Map first."));
		return;
	}
	frappe
		.call(CO_METHOD + "get_lines", { job_map: frm.doc.job_map, cutting_order: frm.is_new() ? null : frm.doc.name })
		.then((r) => {
			const lines = r.message || [];
			if (!lines.length) {
				frappe.msgprint(__("Everything on Job Map {0} is already cut or on another Cutting Order.", [frm.doc.job_map]));
				return;
			}
			frm.clear_table("items");
			lines.forEach((line) => frm.add_child("items", line));
			frm.refresh_field("items");
			calculate(frm);
			frappe.show_alert({ message: __("{0} lines added.", [lines.length]), indicator: "green" });
		});
}
