// Copyright (c) 2026, Muhammad Huzaifa and contributors
// For license information, please see license.txt

const SP_METHOD = "velocity_ctp.velocity_ctp.doctype.sample_program.sample_program.";

frappe.ui.form.on("Sample Program", {
	setup(frm) {
		frm.set_query("style", () => ({ filters: frm.doc.customer ? { customer: frm.doc.customer } : {} }));
		frm.set_query("garment_order", () => ({ filters: { style: frm.doc.style || "", docstatus: 1 } }));
		frm.set_query("job_map", () => ({ filters: { job_closed: 0 } }));
	},

	refresh(frm) {
		load_options(frm);
		if (frm.doc.docstatus !== 1) return;
		const update = (values, message) =>
			frm.set_value(values).then(() => frm.save("Update")).then(() => message && frappe.show_alert({ message, indicator: "green" }));
		if (frm.doc.status === "Requested") {
			frm.add_custom_button(__("In Progress"), () => update({ status: "In Progress" }), __("Status"));
		}
		if (["Requested", "In Progress", "Re-submit"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Sent to Buyer"), () => sent_dialog(frm, update), __("Status"));
		}
		if (["Sent", "Approved", "Rejected", "Re-submit"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Buyer Decision"), () => decision_dialog(frm, update), __("Status"));
		}
		if (frm.doc.status === "Re-submit" && !frm.doc.resubmitted_as) {
			frm.add_custom_button(
				__("Re-submit"),
				() =>
					frappe
						.call({ method: SP_METHOD + "make_resubmit", args: { sample_program: frm.doc.name }, freeze: true })
						.then((r) => frappe.set_route("Form", "Sample Program", r.message)),
				__("Create")
			);
		}
		if (["Requested", "In Progress", "Re-submit"].includes(frm.doc.status)) {
			frm.add_custom_button(
				__("Department Issue"),
				() =>
					frappe.new_doc("Department Issue", {
						issue_type: "Issue",
						sample_program: frm.doc.name,
						job_map: frm.doc.job_map,
						purpose: __("{0} sample for {1} ({2})", [frm.doc.sample_type, frm.doc.style, frm.doc.customer]),
					}),
				__("Create")
			);
		}
		const overdue =
			["Requested", "In Progress", "Re-submit"].includes(frm.doc.status) &&
			frm.doc.required_date &&
			frappe.datetime.get_diff(frappe.datetime.get_today(), frm.doc.required_date) > 0;
		if (overdue) {
			frm.dashboard.set_headline_alert(
				__("Overdue: required by {0}.", [frappe.datetime.str_to_user(frm.doc.required_date)]),
				"red"
			);
		}
	},

	style(frm) {
		load_options(frm);
	},

	garment_order(frm) {
		if (!frm.doc.garment_order) return;
		frappe.db.get_value("Garment Order", frm.doc.garment_order, ["customer", "style"]).then((r) => {
			const v = r.message || {};
			if (!frm.doc.customer) frm.set_value("customer", v.customer);
			if (!frm.doc.style) frm.set_value("style", v.style);
		});
	},
});

frappe.ui.form.on("Sample Program Item", {
	qty: (frm) => frm.set_value("total_qty", (frm.doc.items || []).reduce((t, r) => t + cint(r.qty), 0)),
});

function load_options(frm) {
	if (!frm.doc.style) return;
	frappe.call(SP_METHOD + "get_style_options", { style: frm.doc.style }).then((r) => {
		const o = r.message || {};
		const grid = frm.fields_dict.items.grid;
		grid.update_docfield_property("colour", "options", o.colours || []);
		grid.update_docfield_property("size", "options", o.sizes || []);
		grid.update_docfield_property("inseam", "options", o.inseams || []);
		if (!frm.doc.customer && o.customer && frm.doc.docstatus === 0) frm.set_value("customer", o.customer);
	});
}

function sent_dialog(frm, update) {
	const dialog = new frappe.ui.Dialog({
		title: __("Sample Sent to Buyer"),
		fields: [
			{ fieldname: "sent_date", fieldtype: "Date", label: __("Sent Date"), reqd: 1, default: frappe.datetime.get_today() },
			{ fieldname: "courier", fieldtype: "Data", label: __("Courier"), default: frm.doc.courier },
			{ fieldname: "awb_no", fieldtype: "Data", label: __("AWB No."), default: frm.doc.awb_no },
		],
		primary_action_label: __("Save"),
		primary_action(values) {
			dialog.hide();
			update({ status: "Sent", ...values }, __("Marked as sent"));
		},
	});
	dialog.show();
}

function decision_dialog(frm, update) {
	const dialog = new frappe.ui.Dialog({
		title: __("Buyer Decision"),
		fields: [
			{ fieldname: "status", fieldtype: "Select", label: __("Decision"), options: "Approved\nRejected", reqd: 1 },
			{
				fieldname: "buyer_comments",
				fieldtype: "Small Text",
				label: __("Buyer Comments"),
				default: frm.doc.buyer_comments,
				description: __("A rejection with comments asks for a re-submit."),
			},
		],
		primary_action_label: __("Save"),
		primary_action(values) {
			dialog.hide();
			update(values, __("Decision recorded"));
		},
	});
	dialog.show();
}
