// Velocity CTP additions to the standard Material Request form (loaded through doctype_js).
// - asks for a reason when the requisition approver rejects the request
// - Cutting Request: Planned fabric next to Requested; above the plan + alert % the approver must give a reason

frappe.ui.form.on("Material Request", {
	refresh(frm) {
		if (frm.doc.docstatus === 0 && frm.doc.workflow_state === "Rejected" && frm.doc.rejection_reason) {
			frm.set_intro(
				__("Rejected: {0}. Use Revise to change it and send it again.", [frappe.utils.escape_html(frm.doc.rejection_reason)]),
				"red"
			);
		} else if (frm.doc.docstatus === 0 && frm.doc.workflow_state === "Pending Approval") {
			frm.set_intro(__("Waiting for approval by a Velocity Requisition Approver."), "yellow");
		} else if (frm.doc.docstatus === 0 && frm.doc.workflow_state === "Pending Cutting Approval") {
			frm.set_intro(__("Cutting Request: waiting for approval by a Velocity Cutting Approver."), "yellow");
			velocity_show_over_plan(frm);
		}
		velocity_planned_column(frm);
		if (frm.doc.cutting_order && frm.doc.docstatus === 1 && flt(frm.doc.per_ordered) < 100) {
			frm.set_intro(__("Cutting Request: {0}% of the fabric is issued.", [flt(frm.doc.per_ordered, 1)]), "blue");
			frm.add_custom_button(__("Fabric Issue"), () =>
				frappe.new_doc("Fabric Issue", { issue_type: "Issue", job_map: frm.doc.job_map, material_request: frm.doc.name })
			, __("Create"));
		}
	},

	before_workflow_action(frm) {
		if (frm.selected_workflow_action === "Approve" && (frm.__over_plan || []).length) {
			return velocity_over_plan_reason(frm);
		}
		if (frm.selected_workflow_action !== "Reject") return Promise.resolve();
		frappe.dom.unfreeze();
		return new Promise((resolve, reject) => {
			let done = false;
			const dialog = new frappe.ui.Dialog({
				title: __("Reject {0}", [frm.doc.name]),
				fields: [{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }],
				primary_action_label: __("Reject"),
				primary_action(values) {
					frappe
						.call("velocity_ctp.procurement.buying.set_rejection_reason", {
							doctype: frm.doctype,
							name: frm.doc.name,
							reason: values.reason,
						})
						.then(() => {
							done = true;
							dialog.hide();
							frappe.dom.freeze();
							resolve();
						});
				},
			});
			dialog.onhide = () => {
				if (!done) reject();
			};
			dialog.show();
		});
	},
});

// Cutting Request: show "Planned" (Material Plan / Cost Sheet allowance) next to "Requested" in the grid;
// the warehouse column is narrowed to keep 10 columns. Short headers here; the fields keep their labels.
function velocity_planned_column(frm) {
	const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
	if (!grid) return;
	const on = frm.doc.cutting_order ? 1 : 0;
	if (cint(grid.get_docfield("planned_qty")?.in_list_view) === on) return;
	const qty = frappe.meta.get_docfield("Material Request Item", "qty");
	const planned = frappe.meta.get_docfield("Material Request Item", "planned_qty");
	grid.update_docfield_property("planned_qty", "in_list_view", on);
	grid.update_docfield_property("planned_qty", "columns", on ? 1 : 0);
	grid.update_docfield_property("planned_qty", "label", on ? __("Planned") : planned.label);
	grid.update_docfield_property("qty", "label", on ? __("Requested") : qty.label);
	grid.update_docfield_property("warehouse", "columns", on ? 2 : 3);
	grid.reset_grid();
}

function velocity_show_over_plan(frm) {
	frm.__over_plan = [];
	if (!frm.doc.cutting_order) return;
	frappe
		.call("velocity_ctp.cutting.requests.get_over_plan", { material_request: frm.doc.name })
		.then((r) => {
			const lines = (r.message && r.message.lines) || [];
			frm.__over_plan = lines;
			if (!lines.length) return;
			frm.set_intro(
				__("More fabric than planned (above the {0}% alert):", [r.message.alert]) +
					"<br>" +
					lines.map((l) => frappe.utils.escape_html(l)).join("<br>") +
					"<br>" +
					__("The approver must give a reason; it is recorded in the timeline."),
				"red"
			);
		});
}

function velocity_over_plan_reason(frm) {
	frappe.dom.unfreeze();
	return new Promise((resolve, reject) => {
		let done = false;
		const dialog = new frappe.ui.Dialog({
			title: __("Approve {0} above the plan", [frm.doc.name]),
			fields: [
				{
					fieldtype: "HTML",
					options: `<div class="text-danger small mb-2">${frm.__over_plan
						.map((l) => frappe.utils.escape_html(l))
						.join("<br>")}</div>`,
				},
				{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
			],
			primary_action_label: __("Approve"),
			primary_action(values) {
				frappe
					.call("velocity_ctp.cutting.requests.set_over_request_reason", {
						material_request: frm.doc.name,
						reason: values.reason,
					})
					.then(() => {
						done = true;
						dialog.hide();
						frappe.dom.freeze();
						resolve();
					});
			},
		});
		dialog.onhide = () => {
			if (!done) reject();
		};
		dialog.show();
	});
}
