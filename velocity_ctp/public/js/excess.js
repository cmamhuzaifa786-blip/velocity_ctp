// Excess against the Cost Sheet: banner and "Approve Excess" on Garment Order, Material Plan and Cut Receive.
// The status comes from the server (__onload.excess, velocity_ctp.costing.excess.set_onload).
frappe.provide("velocity.excess");

velocity.excess.refresh = function (frm) {
	const status = (frm.doc.__onload || {}).excess;
	if (!status || !(status.exceeded || status.warning)) return;
	const lines = (status.lines || []).join("<br>");
	if (status.exceeded && status.approved) {
		frm.set_intro(
			`${lines}<br>${__("Approved by {0} up to {1}%.", [
				frappe.utils.escape_html(frappe.user.full_name(frm.doc.over_excess_approved_by)),
				status.approved_percent,
			])}`,
			"green"
		);
	} else if (status.exceeded) {
		frm.set_intro(
			`${lines}<br>${__(
				"A {0} must approve this with a reason before it can be submitted.",
				[__(status.approver_role)]
			)}`,
			"red"
		);
	} else {
		frm.set_intro(
			`${lines}<br>${__("Within the {0}: it will be recorded as a warning.", [
				status.note || "",
			])}`,
			"orange"
		);
	}
	if (status.can_approve && !frm.is_dirty()) {
		frm.add_custom_button(__("Approve Excess"), () => {
			frappe.prompt(
				{
					fieldname: "reason",
					fieldtype: "Small Text",
					label: __("Reason for the excess"),
					reqd: 1,
					default: frm.doc.over_excess_reason || "",
				},
				(v) =>
					frappe
						.xcall("velocity_ctp.costing.excess.approve_excess", {
							doctype: frm.doctype,
							name: frm.doc.name,
							reason: v.reason,
						})
						.then(() => {
							frappe.show_alert({
								message: __("Excess approved"),
								indicator: "green",
							});
							frm.reload_doc();
						}),
				__("Approve Excess"),
				__("Approve")
			);
		}).addClass("btn-primary");
	}
};

// Garment Order "Budget": excess allowed vs planned vs actual cut, fabric allowed vs used.
velocity.excess.render_budget = function (frm) {
	const field = frm.get_field("budget_html");
	if (!field || frm.is_new()) return;
	const esc = frappe.utils.escape_html;
	const pct = (v) => (v === null || v === undefined ? "—" : `${flt(v, 2)}%`);
	const m = (v) => `${format_number(v, null, 2)} m`;
	frappe
		.xcall("velocity_ctp.costing.excess.get_budget", { garment_order: frm.doc.name })
		.then((b) => {
			if (!b.cost_sheet) {
				field.$wrapper.html(
					`<p class="text-muted">${__(
						"No Cost Sheet on this order: excess and fabric are not checked."
					)}</p>`
				);
				return;
			}
			const excess = b.excess
				.map((r) => {
					const tag = r.over
						? r.approved
							? `<span class="indicator-pill green">${__("Approved")}</span>`
							: `<span class="indicator-pill red">${__("Above allowance")}</span>`
						: "";
					return `<tr><td>${esc(r.label)}</td><td class="text-right">${pct(
						r.value
					)}</td><td>${tag}</td></tr>`;
				})
				.join("");
			const fabric = b.fabric.length
				? b.fabric
						.map(
							(r) => `<tr>
								<td>${esc(r.fabric_item)}</td>
								<td class="text-right">${r.pieces}</td>
								<td class="text-right">${m(r.allowed)}</td>
								<td class="text-right">${m(r.used)}</td>
								<td class="text-right"><span class="indicator-pill ${r.level}">${pct(r.over_percent)}</span></td>
							</tr>`
						)
						.join("")
				: `<tr><td colspan="5" class="text-muted">${__("Nothing cut yet.")}</td></tr>`;
			field.$wrapper.html(`
				<div class="row">
					<div class="col-md-6">
						<h6>${__("Excess")}</h6>
						<table class="table table-sm table-bordered">
							<thead><tr><th>${__("Stage")}</th><th class="text-right">${__(
				"Excess %"
			)}</th><th></th></tr></thead>
							<tbody>${excess}</tbody>
						</table>
					</div>
					<div class="col-md-6">
						<h6>${__("Fabric (Cost Sheet consumption x (1 + excess) x pieces cut)")}</h6>
						<table class="table table-sm table-bordered">
							<thead><tr><th>${__("Fabric")}</th><th class="text-right">${__("Pcs Cut")}</th>
							<th class="text-right">${__("Allowed")}</th><th class="text-right">${__("Used")}</th>
							<th class="text-right">${__("Over")}</th></tr></thead>
							<tbody>${fabric}</tbody>
						</table>
					</div>
				</div>`);
		});
};
